"""Find products that are probably the same item listed twice.

The training data comes from the client's own history. The same SKU was often typed with
different names over two years, so those pairs are known matches. Known non-matches are the most
similar names that belong to different SKUs, for example pink and white versions of one item.
Some of those may be true duplicates the client never merged, so measured precision is a low estimate.
"""
import re

import numpy as np
import pandas as pd
from rapidfuzz import fuzz
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import average_precision_score, precision_score, recall_score
from sklearn.model_selection import GroupKFold
from sklearn.neighbors import NearestNeighbors

COLOURS = set("""RED BLUE GREEN PINK WHITE BLACK IVORY CREAM SILVER GOLD PURPLE YELLOW ORANGE BROWN GREY LILAC
TURQUOISE AMBER AMETHYST CRYSTAL NATURAL MINT ROSE CHOCOLATE""".split())
FEATURES = ["tfidf", "ratio", "sort", "set", "colour_differs", "number_differs", "odd_words", "len_diff"]


def norm(name):
    return re.sub(r"[^A-Z0-9]+", " ", str(name).upper()).strip()


def features(pairs: pd.DataFrame, vec) -> pd.DataFrame:
    a, b = pairs.a.map(norm), pairs.b.map(norm)
    tfidf = np.asarray(vec.transform(a).multiply(vec.transform(b)).sum(axis=1)).ravel()
    rows = []
    for x, y in zip(a, b):
        sx, sy = set(x.split()), set(y.split())
        num = lambda s: {t for t in s if any(c.isdigit() for c in t)}
        rows.append((fuzz.ratio(x, y), fuzz.token_sort_ratio(x, y), fuzz.token_set_ratio(x, y),
                     int((sx & COLOURS) != (sy & COLOURS)), int(num(sx) != num(sy)), len(sx ^ sy),
                     abs(len(x) - len(y))))
    return pd.DataFrame(np.column_stack([tfidf, np.array(rows, float)]), columns=FEATURES)


def neighbours(products, vec, k=6, floor=0.45):
    m = vec.transform(products.name.map(norm))
    dist, idx = NearestNeighbors(n_neighbors=k, metric="cosine").fit(m).kneighbors(m)
    i = np.repeat(np.arange(len(products)), k)
    keep = (idx.ravel() > i) & (1 - dist.ravel() >= floor)
    s, n = products.sku.to_numpy(), products.name.to_numpy()
    i, j = i[keep], idx.ravel()[keep]
    return pd.DataFrame({"sku_a": s[i], "sku_b": s[j], "a": n[i], "b": n[j]})


def find_duplicates(products: pd.DataFrame, name_counts: pd.DataFrame, threshold=0.8):
    prod = products[products.name.notna()].reset_index(drop=True)
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True).fit(prod.name.map(norm))

    main = prod.set_index("sku").name
    pos = name_counts[name_counts.sku.isin(main.index)].copy()
    pos["a"] = pos.sku.map(main)
    pos = pos.rename(columns={"name": "b"})
    pos = pos[(pos.a.map(norm) != pos.b.map(norm)) & pos.b.str.isupper()]
    pos = pos.assign(sku_a=pos.sku, y=1)[["sku_a", "a", "b", "y"]]
    cand = neighbours(prod, vec)
    neg = cand[cand.a.map(norm) != cand.b.map(norm)].assign(y=0)
    neg = neg.sample(min(len(neg), 4 * len(pos)), random_state=0)[["sku_a", "a", "b", "y"]]
    train = pd.concat([pos, neg], ignore_index=True)

    X, y, groups = features(train, vec), train.y.to_numpy(), train.sku_a
    new = lambda: HistGradientBoostingClassifier(max_iter=150, learning_rate=0.06, min_samples_leaf=20, random_state=0)
    prob = np.zeros(len(train))
    for tr, te in GroupKFold(5).split(X, y, groups):
        prob[te] = new().fit(X.iloc[tr], y[tr]).predict_proba(X.iloc[te])[:, 1]
    base = X.ratio / 100
    # Compare with plain text similarity at the same recall, so the comparison is like for like.
    rec = recall_score(y, prob >= threshold)
    base_cut = np.quantile(base[y == 1], 1 - rec)
    metrics = {
        "known_matches": int(y.sum()), "known_non_matches": int((1 - y).sum()), "threshold": threshold,
        "recall": round(rec, 3), "model_precision": round(precision_score(y, prob >= threshold), 3),
        "text_similarity_precision_at_same_recall": round(precision_score(y, base >= base_cut), 3),
        "model_average_precision": round(average_precision_score(y, prob), 3),
        "text_similarity_average_precision": round(average_precision_score(y, base), 3),
    }
    # Score each candidate with a model that never saw pairs for that SKU.
    cand_X, cand["score"] = features(cand, vec), 0.0
    skus = pd.Series(sorted(set(cand.sku_a) | set(groups)))
    fold = dict(zip(skus, np.random.default_rng(0).integers(0, 5, len(skus))))
    for f in range(5):
        tr, te = groups.map(fold).to_numpy() != f, cand.sku_a.map(fold).to_numpy() == f
        cand.loc[te, "score"] = new().fit(X[tr], y[tr]).predict_proba(cand_X[te])[:, 1].round(3)
    same = cand.a.map(norm) == cand.b.map(norm)
    cand.loc[same, "score"] = 1.0
    cand["reason"] = np.where(same, "identical name", "similar name")
    review = cand[cand.score >= threshold].sort_values(["score", "a"], ascending=[False, True])
    return review.rename(columns={"a": "name_a", "b": "name_b"}).reset_index(drop=True), metrics

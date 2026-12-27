# Go-live and rollback plan

T is the go-live day. Agree the dates and names with the client first.

| When | Task | Owner |
|---|---|---|
| T−10 days | Trial migration; send the issue list to the client | Implementation |
| T−7 days | Client answers the open questions | Client |
| T−5 days | Second trial with those answers; client acceptance tests | Both |
| T−2 days | **Go or no-go meeting** | Both |
| T−1 day, evening | Stop changes in the old system; take the final export and a backup | Client |
| T, early | Final migration, reconciliation and stock count | Implementation |
| T, morning | Connect one sales channel and place a test order | Both |
| T, midday | Connect the other channels | Implementation |
| T+1 to T+7 | Compare orders and stock every day | Implementation |

## Go only if

- Every reconciliation check passes.
- The client has signed the acceptance tests.
- The backup has been restored once as a test.
- Each open question has an answer or an agreed workaround.

## Roll back if

- Sales value does not match the source and the cause is not found within 2 hours.
- Orders from any channel do not arrive within 30 minutes, twice.
- Stock is wrong on more than 1% of the products checked.

## How to roll back

1. Disconnect the sales channels from the new system.
2. Reconnect them to the old system, which was left unchanged.
3. Export orders taken since go-live and enter them in the old system.
4. Tell the client what happened, what was affected, and when the next attempt is.
5. Restore the database backup before trying again.

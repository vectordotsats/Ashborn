# Pipeline v1

| Piece | Choice | Why |
|---|---|---|
| Node provider | Alchemy free tier (archive data included) | Historical eth_call for the 30-day backfill |
| Language | Python + web3.py | Fits SQL-style analysis; easy to read |
| Storage | DuckDB file (v1) -> Supabase Postgres (when the site ships) | Start simple |
| Schedule | GitHub Actions, once a day after 00:00 UTC | Free, no server |
| Cross-check | Reservoir Dune (with team permission) + pigi | Validation gate |

## Daily job
1. Find the first block of today (UTC) by binary search on block timestamps.
2. Discovery (weekly): scan Deposit/Withdraw logs, keep USDC vaults >= $1M -> data/vaults.csv.
3. For each candidate at that block: asset(), decimals(), totalAssets(), convertToAssets(1 share).
4. Keep verified vaults with totalAssets >= $1M; write one row per vault per day.
5. Compute rate, 7D/30D ranges, TVL changes from the stored rows.

## Budget (Alchemy free = 30M compute units/month; eth_call = 26 CU)
~5 calls x 26 CU x 60 vaults x 30 days backfill ~= 234K CU. Daily run ~8K CU. Well inside the free tier.

## Secrets
RPC key lives in `.env` locally and in GitHub Actions secrets. Never committed.

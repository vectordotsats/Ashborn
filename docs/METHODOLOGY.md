# Methodology v0.2 (2026-11-28) - own RPC pipeline

## 1. Universe (v1)
- Underlying asset: USDC only (USDT added once the main USDC vaults are done). Token address read from Dune's price list
  (prices.tokens), never from a symbol alone (fake "USDC" tokens exist).
- Chain: Ethereum only.
- Size: a vault ENTERS the universe when its TVL is >= $1M (lowered from $5M on 2026-11-30).
  Once in, it is tracked for good, even below $1M, so declines are recorded (decided 2026-11-30).
  Status per vault: active (>= $1M today), below_min (tracked, under $1M), unreadable.
- Vault type in v1: standard ERC-4626 vaults only. Non-standard vaults (Agua, primeUSD)
  come in v1.1 through a small registry.
- Out: AMM pools, vaults whose underlying is not USDC (USDT, sUSDe, USDS etc. come later).

## 2. Discovery (no hand-made vault list, no third-party list)
1. Candidates: every contract that emitted the standard ERC-4626 `Deposit` or `Withdraw` event
   in the scan window (default 7 days), read from Ethereum logs.
2. Verification, per candidate: `asset()` returns Circle's USDC contract, and `totalAssets()` >= $1M.
3. Manual additions: registry/manual_vaults.csv holds addresses added by hand (with a note and source).
   They pass the same on-chain checks; a manual entry can never skip verification.
4. Memory between runs: confirmed vaults, ruled-out contracts and scan progress are all kept in
   registry/ and committed. A run never starts from zero, and a run that stops halfway keeps what it confirmed.
5. Known gap: a vault with no deposit or withdrawal in the window is missed. Widen the window (30 days)
   for the weekly run.
Why not DefiLlama: its pool list identifies pools by an internal ID, not the vault's contract address,
so it can't be read on-chain (checked 2026-11-30).

## 3. Share price (read directly, not estimated)
At the first block of each UTC day:
price_per_share = convertToAssets(10^share_decimals) / 10^asset_decimals.
Decimals are read from the contracts (`decimals()` on vault and asset), never assumed.

## 4. Rate (realized, not advertised)
- Current rate = 7-day realized APY = (P_today / P_7d_ago)^(365/7) - 1
- 7D range = min and max of the daily 1-day APY over the last 7 days
- 30D range = same over the last 30 days
- Negative values are shown, never clipped (a price drop is information).

## 5. TVL
TVL = totalAssets() at the same daily block, in USDC (= USD for v1).
Changes reported: 1D, 7D, 30D, in % and USD.

## 6. Known traps (check before trusting a number)
| Trap | What goes wrong | Guard |
|---|---|---|
| Day boundary | Wrong block for "00:00 UTC" shifts every number | Find the first block with timestamp >= midnight by binary search; store block number with each row |
| Non-standard vaults | convertToAssets reverts or ignores pending losses | Mark "not measurable", never guess; Agua/primeUSD handled in v1.1 |
| Decimals | 18 vs 6 decimals gives prices off by 1e12 | Read decimals from both contracts |
| Donation / inflation spikes | One-off price jump inflates APY | Flag any 1-day APY > 100% for review |
| Bad debt / loss | Price drops | Shown as negative APY, never removed |

## 7. Score weights (v0, published)
| Component | Weight | Direction |
|---|---|---|
| Exit liquidity | 25% | more instant liquidity = higher score |
| Leverage | 20% | less leverage = higher score |
| Rate stability | 20% | narrower 30D range = higher score |
| Admin powers | 20% | timelock + caps + multisig = higher score |
| Collateral concentration | 15% | more diversified = higher score |
Yield is never part of the score. Normalisation (how each becomes 0-100) is set in Phase 4.

## 8. Validation
Phase 1 passes when realized 7D APY and TVL for 5 reference vaults are within
0.5 percentage points / 2% of an outside source (pigi, vault app, Reservoir Dune), or the gap is explained.

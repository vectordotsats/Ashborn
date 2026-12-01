"""Fixed reference points. Each one is a fact about Ethereum, not data we track, and each has a source."""

# Circle's USDC contract on Ethereum. Source: https://developers.circle.com/stablecoins/usdc-contract-addresses
USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"

MIN_TVL_USD = 1_000_000          # v1 universe rule (docs/METHODOLOGY.md, section 1)
LOG_BLOCK_RANGE = 10             # Alchemy free tier: eth_getLogs covers at most 10 blocks per request
MANUAL_VAULTS = "registry/manual_vaults.csv"   # addresses added by hand; still verified on-chain
DISCOVERED_VAULTS = "registry/discovered_vaults.csv"   # every vault ever found; committed, never deleted
TABLES_DIR = "records/tables"                          # one Ashborn table per day; committed
CHECKED_CONTRACTS = "registry/checked_contracts.csv"  # contracts already ruled out, so they are not re-asked
SCAN_STATE = "registry/scan_state.json"               # block-scan progress + every candidate seen

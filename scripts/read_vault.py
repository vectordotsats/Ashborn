"""
Read one ERC-4626 vault as it was at the first block of a UTC day.

Usage:
    python scripts/read_vault.py <vault_address> [YYYY-MM-DD]

If no date is given, today (UTC) is used.
"""
import os
import sys
import time
from datetime import datetime, timezone

from requests.exceptions import RequestException

from dotenv import load_dotenv
from web3 import Web3

load_dotenv()
RPC_URL = os.environ.get("ETH_RPC_URL", "")
if not RPC_URL or "YOUR_ALCHEMY_KEY" in RPC_URL:
    sys.exit("ETH_RPC_URL is not set: put your Alchemy URL in .env (not .env.example) and save the file.")
w3 = Web3(Web3.HTTPProvider(RPC_URL))

# Only the functions we need. Every ERC-4626 vault is also an ERC-20 (its shares).
ERC20_ABI = [
    {"name": "decimals", "type": "function", "stateMutability": "view", "inputs": [], "outputs": [{"type": "uint8"}]},
    {"name": "symbol", "type": "function", "stateMutability": "view", "inputs": [], "outputs": [{"type": "string"}]},
    {"name": "name", "type": "function", "stateMutability": "view", "inputs": [], "outputs": [{"type": "string"}]},
]
ERC4626_ABI = ERC20_ABI + [
    {"name": "asset", "type": "function", "stateMutability": "view", "inputs": [], "outputs": [{"type": "address"}]},
    {"name": "totalAssets", "type": "function", "stateMutability": "view", "inputs": [], "outputs": [{"type": "uint256"}]},
    {"name": "convertToAssets", "type": "function", "stateMutability": "view",
     "inputs": [{"name": "shares", "type": "uint256"}], "outputs": [{"type": "uint256"}]},
]


def is_network_error(e):
    """True when the problem is the connection or Alchemy's rate limit, not the contract.
    These must be retried or stop the run. They must never be read as 'this is not a vault'."""
    if isinstance(e, (RequestException, TimeoutError, ConnectionError)):
        return True
    msg = str(e).lower()
    return any(k in msg for k in ("429", "rate limit", "too many requests", "exceeded", "capacity", "timeout"))


def with_retry(fn, tries=6):
    """Run fn(); on a network error wait 1, 2, 4, 8, 16 s and try again. After that, give up loudly."""
    for attempt in range(tries):
        try:
            return fn()
        except Exception as e:
            if not is_network_error(e):
                raise
            if attempt == tries - 1:
                raise RuntimeError(f"network kept failing after {tries} tries: {str(e)[:100]}") from e
            time.sleep(2 ** attempt)


def block_timestamp(number):
    return with_retry(lambda: w3.eth.get_block(number)["timestamp"])


def first_block_at_or_after(ts, lo=0, hi=None):
    """Binary search: the first block whose timestamp is >= ts.
    Halves the range each step, so ~25 lookups cover all of Ethereum's history.
    lo/hi narrow the search when we already know roughly where the answer is."""
    if hi is None:
        hi = with_retry(lambda: w3.eth.block_number)
    if block_timestamp(hi) < ts:
        raise ValueError("that day has not started yet on-chain")
    while lo < hi:
        mid = (lo + hi) // 2
        if block_timestamp(mid) < ts:
            lo = mid + 1   # mid is too early, answer is after it
        else:
            hi = mid       # mid is on/after the target, answer is mid or earlier
    return lo


def read_vault(address, block):
    vault = w3.eth.contract(address=Web3.to_checksum_address(address), abi=ERC4626_ABI)

    def call(fn, *args):
        return with_retry(lambda: getattr(vault.functions, fn)(*args).call(block_identifier=block))

    try:
        asset_address = call("asset")
        asset = w3.eth.contract(address=asset_address, abi=ERC20_ABI)
        vault_decimals = call("decimals")
        asset_decimals = with_retry(lambda: asset.functions.decimals().call(block_identifier=block))
        total_assets_raw = call("totalAssets")
        # Ask for the value of 1,000,000 shares, then divide back down. USDC has only 6 decimals,
        # so asking for 1 share would round the price to 6 decimal places and blur daily rates.
        PRECISION = 10 ** 6
        one_share_raw = call("convertToAssets", 10 ** vault_decimals * PRECISION) / PRECISION
        name, symbol = call("name"), call("symbol")
        asset_symbol = with_retry(lambda: asset.functions.symbol().call(block_identifier=block))
    except RuntimeError:
        raise                # network gave up: stop the run, never record it as "not a vault"
    except Exception as e:   # the contract itself refused: not a standard vault
        return {"vault": address, "measurable": False, "reason": str(e)[:120]}

    return {
        "vault": vault.address,
        "name": name,
        "symbol": symbol,
        "asset": asset_address,
        "asset_symbol": asset_symbol,
        "block": block,
        "tvl": total_assets_raw / 10 ** asset_decimals,
        "price_per_share": one_share_raw / 10 ** asset_decimals,  # 12 significant digits
        "measurable": True,
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    day = sys.argv[2] if len(sys.argv) > 2 else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    midnight = int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())

    block = first_block_at_or_after(midnight)
    result = read_vault(sys.argv[1], block)
    print(f"day {day} -> block {block} (timestamp {block_timestamp(block)}, midnight {midnight})")
    for k, v in result.items():
        print(f"  {k:<16} {v:,.6f}" if isinstance(v, float) else f"  {k:<16} {v}")

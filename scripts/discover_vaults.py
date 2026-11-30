"""
Find every USDC vault on Ethereum with >= $5M TVL, using only on-chain data.

How:
  1. Scan recent blocks for the two standard ERC-4626 events (Deposit, Withdraw).
     Any contract that emitted one is a candidate.
  2. Ask each candidate: what asset do you hold? Keep it only if the answer is USDC.
  3. Ask it: how much do you hold? Keep it only if that is >= $5M.

Usage:
    python scripts/discover_vaults.py [DAYS]      (default 7)

The scan saves progress to data/discovery_state.json after every chunk,
so if it stops you just run it again and it carries on where it left off.
Result: data/vaults.csv
"""
import csv
import json
import os
import sys
import time

from web3 import Web3

from config import LOG_BLOCK_RANGE, MIN_TVL_USD, USDC
from read_vault import read_vault, w3

# An event's ID (topic0) is the keccak hash of its signature. Computed, not copied.
DEPOSIT = Web3.keccak(text="Deposit(address,address,uint256,uint256)").hex()
WITHDRAW = Web3.keccak(text="Withdraw(address,address,address,uint256,uint256)").hex()
BLOCKS_PER_DAY = 7200
STATE = "data/discovery_state.json"


def get_logs_with_retry(frm, to, tries=5):
    for attempt in range(tries):
        try:
            return w3.eth.get_logs({"fromBlock": frm, "toBlock": to,
                                    "topics": [[DEPOSIT, WITHDRAW]]})
        except Exception as e:           # rate limit or a dropped connection: wait, then retry
            if attempt == tries - 1:
                raise
            time.sleep(2 ** attempt)
            print(f"    retrying {frm}-{to} after: {str(e)[:60]}")


def scan(days):
    """Step 1: every contract that emitted Deposit/Withdraw in the last `days` days."""
    os.makedirs("data", exist_ok=True)
    head = w3.eth.block_number
    start = head - days * BLOCKS_PER_DAY
    state = {"start": start, "next": start, "candidates": []}
    if os.path.exists(STATE):
        saved = json.load(open(STATE))
        if saved["start"] <= start:     # an earlier scan covering at least this window: resume it
            state = saved
    candidates = set(state["candidates"])

    total = head - state["start"]
    for frm in range(state["next"], head + 1, LOG_BLOCK_RANGE):
        to = min(frm + LOG_BLOCK_RANGE - 1, head)
        for log in get_logs_with_retry(frm, to):
            candidates.add(Web3.to_checksum_address(log["address"]))
        if (frm - state["start"]) // LOG_BLOCK_RANGE % 200 == 0:   # save + report every 2,000 blocks
            state.update(next=to + 1, candidates=sorted(candidates))
            json.dump(state, open(STATE, "w"))
            print(f"  scanned {100 * (to - state['start']) / total:5.1f}%  candidates so far: {len(candidates)}")
    state.update(next=head + 1, candidates=sorted(candidates))
    json.dump(state, open(STATE, "w"))
    return sorted(candidates), head


def verify(candidates, block):
    """Steps 2 and 3: keep only USDC vaults with enough TVL."""
    vaults = []
    for i, address in enumerate(candidates, 1):
        r = read_vault(address, block)
        if r["measurable"] and r["asset"].lower() == USDC.lower() and r["tvl"] >= MIN_TVL_USD:
            vaults.append(r)
            print(f"  [{i}/{len(candidates)}] KEEP  {r['name']:<40} ${r['tvl']:>16,.0f}")
    return sorted(vaults, key=lambda r: -r["tvl"])


def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    print(f"Step 1: scanning the last {days} days for vault events ({days * BLOCKS_PER_DAY // LOG_BLOCK_RANGE:,} requests)")
    candidates, head = scan(days)
    print(f"\nStep 2-3: checking {len(candidates)} candidates for USDC and >= ${MIN_TVL_USD:,}")
    vaults = verify(candidates, head)

    with open("data/vaults.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["vault", "name", "symbol", "tvl", "price_per_share", "block"])
        w.writeheader()
        for v in vaults:
            w.writerow({k: v[k] for k in ("vault", "name", "symbol", "tvl", "price_per_share", "block")})
    print(f"\n{len(vaults)} USDC vaults >= ${MIN_TVL_USD:,}, total ${sum(v['tvl'] for v in vaults):,.0f}")
    print("saved to data/vaults.csv")


if __name__ == "__main__":
    main()

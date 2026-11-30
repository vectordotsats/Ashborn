"""
Find every USDC vault on Ethereum with >= $1M TVL, using only on-chain data.

How:
  1. Candidates come from two places:
     a. the scan: any contract that emitted a standard ERC-4626 Deposit/Withdraw event recently
     b. registry/manual_vaults.csv: addresses you add by hand
  2. Ask each candidate: what asset do you hold? Keep it only if the answer is USDC.
  3. Ask it: how much do you hold? Keep it only if that is >= $1M.
  Manual addresses go through the same checks as scanned ones. Nothing skips verification.

Usage:
    python scripts/discover_vaults.py [DAYS]         scan + manual list (default 7 days)
    python scripts/discover_vaults.py --manual-only  manual list only (fast, no scan)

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

from config import LOG_BLOCK_RANGE, MANUAL_VAULTS, MIN_TVL_USD, USDC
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


def manual_candidates():
    """Addresses from registry/manual_vaults.csv (checksummed, duplicates removed)."""
    if not os.path.exists(MANUAL_VAULTS):
        return []
    with open(MANUAL_VAULTS) as f:
        return sorted({Web3.to_checksum_address(r["address"].strip()) for r in csv.DictReader(f) if r["address"].strip()})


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
    manual = manual_candidates()
    if "--manual-only" in sys.argv:
        os.makedirs("data", exist_ok=True)
        scanned, head = [], w3.eth.block_number
        print(f"Manual list only: {len(manual)} addresses")
    else:
        days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
        print(f"Step 1: scanning the last {days} days for vault events ({days * BLOCKS_PER_DAY // LOG_BLOCK_RANGE:,} requests)")
        scanned, head = scan(days)
        print(f"  scan found {len(scanned)}, manual list adds {len(set(manual) - set(scanned))} more")
    candidates = sorted(set(scanned) | set(manual))
    print(f"\nStep 2-3: checking {len(candidates)} candidates for USDC and >= ${MIN_TVL_USD:,}")
    vaults = verify(candidates, head)
    for m in manual:                      # say plainly why a hand-added vault was dropped
        if m not in {v["vault"] for v in vaults}:
            print(f"  manual address {m} dropped: not a USDC ERC-4626 vault, or under ${MIN_TVL_USD:,}")

    with open("data/vaults.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["vault", "name", "symbol", "tvl", "price_per_share", "block"])
        w.writeheader()
        for v in vaults:
            w.writerow({k: v[k] for k in ("vault", "name", "symbol", "tvl", "price_per_share", "block")})
    print(f"\n{len(vaults)} USDC vaults >= ${MIN_TVL_USD:,}, total ${sum(v['tvl'] for v in vaults):,.0f}")
    print("saved to data/vaults.csv")


if __name__ == "__main__":
    main()

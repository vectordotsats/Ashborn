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
Results:
  data/vaults.csv                   today's working list: every tracked vault that still reads (rebuilt each run)
  registry/discovered_vaults.csv    permanent record of every vault ever found (committed to GitHub)
Once a vault has passed $1M it is in the permanent record for good: it is re-read on every run,
even with no events in the scan window and even if its TVL falls below $1M, so declines stay visible.
"""
import csv
import json
import os
import sys
import time

from web3 import Web3

from config import DISCOVERED_VAULTS, LOG_BLOCK_RANGE, MANUAL_VAULTS, MIN_TVL_USD, USDC
from datetime import datetime, timezone
from read_vault import read_vault, w3, with_retry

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
    head = with_retry(lambda: w3.eth.block_number)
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


REGISTRY_FIELDS = ["address", "name", "symbol", "source", "first_seen", "last_seen", "last_tvl", "status"]


def load_registry():
    if not os.path.exists(DISCOVERED_VAULTS):
        return {}
    with open(DISCOVERED_VAULTS) as f:
        return {r["address"]: r for r in csv.DictReader(f)}


def update_registry(registry, vaults, manual, today):
    """Add new vaults, refresh known ones, never delete.
    status: active (>= $1M today) | below_min (tracked, under $1M today) | unreadable (stopped answering)"""
    found = {v["vault"]: v for v in vaults}
    known_before = set(registry)
    for addr, v in found.items():
        row = registry.get(addr) or {"address": addr, "first_seen": today,
                                     "source": "manual" if addr in manual else "scan"}
        row.update(name=v["name"], symbol=v["symbol"], last_seen=today, last_tvl=f"{v['tvl']:.2f}",
                   status="active" if v["tvl"] >= MIN_TVL_USD else "below_min")
        registry[addr] = row
    for addr, row in registry.items():
        if addr not in found:
            row["status"] = "unreadable"    # no longer answers as a USDC vault: kept, not removed
    os.makedirs(os.path.dirname(DISCOVERED_VAULTS) or ".", exist_ok=True)
    with open(DISCOVERED_VAULTS, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=REGISTRY_FIELDS)
        w.writeheader()
        w.writerows(sorted(registry.values(), key=lambda r: -float(r["last_tvl"] or 0)))
    return [a for a in found if a not in known_before]


def asset_of(address, block):
    """Cheap first check: one call. Returns the vault's asset address, or None if it isn't a vault."""
    try:
        c = w3.eth.contract(address=address, abi=[{"name": "asset", "type": "function", "stateMutability": "view",
                                                   "inputs": [], "outputs": [{"type": "address"}]}])
        return with_retry(lambda: c.functions.asset().call(block_identifier=block))
    except RuntimeError:
        raise                # network gave up: stop the whole run, write nothing
    except Exception:
        return None          # the contract has no asset(): not a vault


def verify(candidates, block, tracked=frozenset()):
    """Steps 2 and 3: keep USDC vaults with enough TVL.
    A vault already in the permanent record (`tracked`) is kept whatever its TVL:
    once a vault has passed $1M it is followed forever, so its decline stays visible.
    Kept vaults are also written to data/vaults_partial.csv as they are found,
    so progress is visible and survives if the run stops."""
    vaults = []
    with open("data/vaults_partial.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["vault", "name", "tvl"])
        for i, address in enumerate(candidates, 1):
            if i % 100 == 0:
                print(f"  ...checked {i}/{len(candidates)}, kept {len(vaults)}")
            asset = asset_of(address, block)
            if asset is None or asset.lower() != USDC.lower():
                continue                    # not a vault, or not USDC: skip the remaining reads
            r = read_vault(address, block)
            if r["measurable"] and (r["tvl"] >= MIN_TVL_USD or address in tracked):
                vaults.append(r)
                w.writerow([r["vault"], r["name"], f"{r['tvl']:.2f}"])
                f.flush()
                print(f"  [{i}/{len(candidates)}] KEEP  {r['name']:<40} ${r['tvl']:>16,.0f}")
    return sorted(vaults, key=lambda r: -r["tvl"])


def main():
    os.makedirs("data", exist_ok=True)
    manual = manual_candidates()
    if "--manual-only" in sys.argv:
        scanned, head = [], with_retry(lambda: w3.eth.block_number)
        print(f"Manual list only: {len(manual)} addresses")
    else:
        days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
        print(f"Step 1: scanning the last {days} days for vault events ({days * BLOCKS_PER_DAY // LOG_BLOCK_RANGE:,} requests)")
        scanned, head = scan(days)
        print(f"  scan found {len(scanned)}, manual list adds {len(set(manual) - set(scanned))} more")
    registry = load_registry()
    candidates = sorted(set(scanned) | set(manual) | set(registry))
    print(f"\nStep 2-3: checking {len(candidates)} candidates for USDC and >= ${MIN_TVL_USD:,}")
    vaults = verify(candidates, head, tracked=frozenset(registry))
    kept = {v["vault"] for v in vaults}
    for m in manual:                      # say plainly why a hand-added vault was dropped
        if m not in kept:
            print(f"  manual address {m} dropped: its contract does not answer as a USDC ERC-4626 vault "
                  f"with >= ${MIN_TVL_USD:,}")
    lost = [a for a, r in registry.items() if r.get("status") == "active" and a not in kept]
    if registry and len(lost) > max(3, len(registry) // 5):
        sys.exit(f"STOPPED: {len(lost)} of {len(registry)} tracked vaults failed to read in one run. "
                 "That looks like a connection problem, not real change. Nothing was written. Run again.")

    with open("data/vaults.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["vault", "name", "symbol", "tvl", "price_per_share", "block"])
        w.writeheader()
        for v in vaults:
            w.writerow({k: v[k] for k in ("vault", "name", "symbol", "tvl", "price_per_share", "block")})
    today = datetime.now(timezone.utc).date().isoformat()
    new = update_registry(registry, vaults, set(manual), today)
    active = [v for v in vaults if v["tvl"] >= MIN_TVL_USD]
    print(f"\n{len(active)} USDC vaults >= ${MIN_TVL_USD:,} (total ${sum(v['tvl'] for v in active):,.0f}), "
          f"{len(vaults) - len(active)} tracked below ${MIN_TVL_USD:,}")
    print(f"new today: {len(new)}  |  permanent record now holds {len(registry)} vaults")
    print(f"saved to data/vaults.csv and {DISCOVERED_VAULTS}")


if __name__ == "__main__":
    main()

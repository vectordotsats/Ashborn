"""
Find every USDC vault on Ethereum with >= $1M TVL, using only on-chain data,
and keep everything it learns so the next run never starts from zero.

Candidates come from three places:
  a. vaults already in the permanent record (checked first, always)
  b. registry/manual_vaults.csv: addresses you add by hand
  c. the scan: contracts that emitted a standard ERC-4626 Deposit/Withdraw event

Each candidate is asked: what asset do you hold? Is it USDC? Do you hold >= $1M?
Manual addresses go through the same checks. Nothing skips verification.

What is saved, and never thrown away (all in registry/, committed to GitHub):
  discovered_vaults.csv   every vault that ever passed $1M. Written the moment each one is
                          confirmed, so a run that stops halfway keeps what it found.
                          Once in, a vault stays in for good, even if it falls below $1M.
  checked_contracts.csv   every contract already ruled out (not a vault, or not USDC), so later
                          runs skip it instead of asking again.
  scan_state.json         how far the block scan has got and every candidate it has seen, so the
                          scan only ever reads new blocks.

Usage:
    python scripts/discover_vaults.py [DAYS]         scan + known vaults + manual list (default 7 days)
    python scripts/discover_vaults.py --manual-only  known vaults + manual list only (fast, no scan)
"""
import csv
import json
import os
import sys
import time

from web3 import Web3

from datetime import datetime, timezone

from config import CHECKED_CONTRACTS, DISCOVERED_VAULTS, LOG_BLOCK_RANGE, MANUAL_VAULTS, MIN_TVL_USD, SCAN_STATE, USDC
from read_vault import read_vault, w3, with_retry

# An event's ID (topic0) is the keccak hash of its signature. Computed, not copied.
DEPOSIT = Web3.keccak(text="Deposit(address,address,uint256,uint256)").hex()
WITHDRAW = Web3.keccak(text="Withdraw(address,address,address,uint256,uint256)").hex()
BLOCKS_PER_DAY = 7200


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
    """Step 1: every contract that emitted Deposit/Withdraw in the last `days` days.
    Blocks already scanned on earlier runs are never scanned again, and candidates are never dropped."""
    os.makedirs(os.path.dirname(SCAN_STATE), exist_ok=True)
    if not os.path.exists(SCAN_STATE) and os.path.exists("data/discovery_state.json"):
        os.replace("data/discovery_state.json", SCAN_STATE)       # carry over progress from the old location
    head = with_retry(lambda: w3.eth.block_number)
    start = head - days * BLOCKS_PER_DAY
    state = json.load(open(SCAN_STATE)) if os.path.exists(SCAN_STATE) else {"start": start, "next": start, "candidates": []}
    candidates = set(state["candidates"])

    # What still needs reading: older blocks if the window got wider, then everything since the last run.
    ranges = []
    if start < state["start"]:
        ranges.append((start, state["start"] - 1))
    ranges.append((max(state["next"], start), head))
    todo = sum(max(0, hi - lo + 1) for lo, hi in ranges)
    print(f"  {todo:,} blocks to read ({todo // LOG_BLOCK_RANGE + 1:,} requests); {len(candidates):,} candidates already saved")

    def save(next_block):
        state.update(start=min(state["start"], start), next=next_block, candidates=sorted(candidates))
        tmp = SCAN_STATE + ".tmp"
        json.dump(state, open(tmp, "w"))
        os.replace(tmp, SCAN_STATE)

    done = 0
    for lo, hi in ranges:
        for frm in range(lo, hi + 1, LOG_BLOCK_RANGE):
            to = min(frm + LOG_BLOCK_RANGE - 1, hi)
            for log in get_logs_with_retry(frm, to):
                candidates.add(Web3.to_checksum_address(log["address"]))
            done += to - frm + 1
            if done % 2000 < LOG_BLOCK_RANGE:                       # save + report every ~2,000 blocks
                save(state["next"] if hi < state["next"] else to + 1)
                print(f"  scanned {100 * done / max(todo, 1):5.1f}%  candidates: {len(candidates):,}")
    save(head + 1)
    return sorted(candidates), head


REGISTRY_FIELDS = ["address", "name", "symbol", "source", "first_seen", "last_seen", "last_tvl", "status"]
CHECKED_FIELDS = ["address", "verdict", "asset", "checked_on"]
SKIP_FOREVER = {"not_vault", "other_asset"}   # an ERC-4626 vault's asset never changes, so these are final


def read_csv(path, key="address"):
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return {r[key]: r for r in csv.DictReader(f)}


def write_csv(path, rows, fields, sort_key=None):
    """Write to a temp file then swap it in, so a crash mid-write can't leave a half-empty file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows = sorted(rows, key=sort_key) if sort_key else list(rows)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def manual_candidates():
    """Addresses from registry/manual_vaults.csv (checksummed, duplicates removed)."""
    if not os.path.exists(MANUAL_VAULTS):
        return []
    with open(MANUAL_VAULTS) as f:
        return sorted({Web3.to_checksum_address(r["address"].strip()) for r in csv.DictReader(f) if r["address"].strip()})


def asset_of(address, block):
    """Cheap first check: one call. Returns the vault's asset address, or None if it isn't a vault."""
    try:
        c = w3.eth.contract(address=address, abi=[{"name": "asset", "type": "function", "stateMutability": "view",
                                                   "inputs": [], "outputs": [{"type": "address"}]}])
        return with_retry(lambda: c.functions.asset().call(block_identifier=block))
    except RuntimeError:
        raise                # network gave up: stop the run (everything confirmed so far is already saved)
    except Exception:
        return None          # the contract has no asset(): not a vault


def main():
    today = datetime.now(timezone.utc).date().isoformat()
    os.makedirs("data", exist_ok=True)
    manual = manual_candidates()
    registry = read_csv(DISCOVERED_VAULTS)
    checked = read_csv(CHECKED_CONTRACTS)

    if "--manual-only" in sys.argv:
        scanned, head = [], with_retry(lambda: w3.eth.block_number)
    else:
        days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
        print(f"Step 1: scanning blocks for vault events (last {days} days, only blocks not scanned before)")
        scanned, head = scan(days)

    # Known vaults first, then manual, then new scan results. Contracts already ruled out are skipped.
    order = list(registry) + [m for m in manual if m not in registry] + \
            [a for a in scanned if a not in registry and a not in manual]
    skipped = [a for a in order if a not in registry and a not in manual
               and checked.get(a, {}).get("verdict") in SKIP_FOREVER]
    todo = [a for a in order if a not in skipped]
    print(f"\nStep 2-3: {len(registry)} known vaults, {len(manual)} manual, {len(scanned)} scanned contracts")
    print(f"          {len(skipped)} already ruled out on earlier runs (skipped), {len(todo)} to check now")

    confirmed = set()
    for i, address in enumerate(todo, 1):
        if i % 100 == 0:
            print(f"  ...checked {i}/{len(todo)}, confirmed {len(confirmed)}")
        asset = asset_of(address, head)
        if asset is None or asset.lower() != USDC.lower():
            checked[address] = {"address": address, "verdict": "not_vault" if asset is None else "other_asset",
                                "asset": asset or "", "checked_on": today}
            if i % 50 == 0:
                write_csv(CHECKED_CONTRACTS, checked.values(), CHECKED_FIELDS)
            continue
        r = read_vault(address, head)
        tracked = address in registry
        if not r["measurable"] or (r["tvl"] < MIN_TVL_USD and not tracked):
            checked[address] = {"address": address, "verdict": "usdc_nonstandard" if not r["measurable"]
                                else "usdc_under_min", "asset": asset, "checked_on": today}   # re-checked every run
            continue
        row = registry.get(address) or {"address": address, "first_seen": today,
                                        "source": "manual" if address in manual else "scan"}
        row.update(name=r["name"], symbol=r["symbol"], last_seen=today, last_tvl=f"{r['tvl']:.2f}",
                   status="active" if r["tvl"] >= MIN_TVL_USD else "below_min")
        registry[address] = row
        confirmed.add(address)
        write_csv(DISCOVERED_VAULTS, registry.values(), REGISTRY_FIELDS,
                  sort_key=lambda x: -float(x["last_tvl"] or 0))          # saved the moment it is confirmed
        tag = "NEW " if row["first_seen"] == today and not tracked else "    "
        print(f"  [{i}/{len(todo)}] {tag}{r['name'][:38]:<38} ${r['tvl']:>16,.0f}")
    write_csv(CHECKED_CONTRACTS, checked.values(), CHECKED_FIELDS)

    # A tracked vault that did not answer today is marked, never removed.
    missing = [a for a in registry if a not in confirmed]
    if registry and len(missing) > max(3, len(registry) // 5):
        sys.exit(f"STOPPED before marking anything: {len(missing)} of {len(registry)} tracked vaults did not "
                 "answer. That looks like a connection problem. Everything confirmed is saved. Run again.")
    for a in missing:
        registry[a]["status"] = "unreadable"
    write_csv(DISCOVERED_VAULTS, registry.values(), REGISTRY_FIELDS, sort_key=lambda x: -float(x["last_tvl"] or 0))
    for m in manual:
        if m not in confirmed:
            print(f"  manual address {m} did not pass: not a USDC ERC-4626 vault with >= ${MIN_TVL_USD:,}")

    active = [r for r in registry.values() if r["status"] == "active"]
    new = [r for r in registry.values() if r["first_seen"] == today]
    print(f"\nPermanent record: {len(registry)} vaults ({len(active)} at or above ${MIN_TVL_USD:,}, "
          f"{len(registry) - len(active)} below or unreadable). New today: {len(new)}.")
    print(f"Ruled-out contracts remembered: {sum(1 for c in checked.values() if c['verdict'] in SKIP_FOREVER)}")
    print(f"Saved: {DISCOVERED_VAULTS}, {CHECKED_CONTRACTS}")


if __name__ == "__main__":
    main()

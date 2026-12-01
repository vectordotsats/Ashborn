"""
Run the 30-day history for EVERY tracked vault in registry/discovered_vaults.csv
and build the Ashborn table.

Usage:
    python scripts/run_all.py [END_DATE YYYY-MM-DD]

Output:
    data/ashborn_table.csv          one row per vault (latest run)
    records/tables/<date>.csv       the same table, kept for every day (committed to GitHub)
    data/history/<vault>.csv        the daily rows behind each vault's numbers
"""
import csv
import os
import sys
from datetime import datetime, timezone

from config import DISCOVERED_VAULTS, MIN_TVL_USD, TABLES_DIR
from read_vault import read_vault
from vault_history import annualise, daily_blocks


def history(vault, blocks):
    rows = []
    for day, block in blocks:
        r = read_vault(vault, block)
        if r["measurable"]:          # days before the vault existed are simply skipped
            rows.append({"day": day.isoformat(), "block": block,
                         "tvl": r["tvl"], "price_per_share": r["price_per_share"]})
    return rows


def summarise(rows):
    """Same maths as vault_history.py, but copes with vaults younger than 30 days."""
    if len(rows) < 8:
        return {"note": f"only {len(rows)} days of history, need 8 for a 7D rate"}
    pps = [r["price_per_share"] for r in rows]
    tvl = [r["tvl"] for r in rows]
    daily = [annualise(pps[i] / pps[i - 1], 1) for i in range(1, len(pps))]
    for r, a in zip(rows[1:], daily):
        r["daily_apy"] = a
    out = {
        "rate_7d": annualise(pps[-1] / pps[-8], 7),
        "range_7d_low": min(daily[-7:]), "range_7d_high": max(daily[-7:]),
        "tvl": tvl[-1],
        "tvl_chg_1d": tvl[-1] / tvl[-2] - 1,
        "tvl_chg_7d": tvl[-1] / tvl[-8] - 1,
        "flags": "; ".join(f"{r['day']} {r['daily_apy']:.1%}" for r in rows[1:]
                           if r["daily_apy"] > 1 or r["daily_apy"] < 0),
        "note": "",
    }
    if len(rows) >= 31:
        out.update(range_30d_low=min(daily[-30:]), range_30d_high=max(daily[-30:]),
                   tvl_chg_30d=tvl[-1] / tvl[0] - 1)
    else:
        out["note"] = f"{len(rows)} days of history: no 30D figures yet"
    return out


def pct(x):
    return "" if x is None else f"{x:.2%}"


def main():
    end_day = (datetime.strptime(sys.argv[1], "%Y-%m-%d").date() if len(sys.argv) > 1
               else datetime.now(timezone.utc).date())
    if not os.path.exists(DISCOVERED_VAULTS):
        sys.exit(f"{DISCOVERED_VAULTS} not found. Run discovery first:\n"
                 "  python3 scripts/discover_vaults.py --manual-only")
    with open(DISCOVERED_VAULTS) as f:
        vaults = [{"vault": r["address"], "name": r["name"]} for r in csv.DictReader(f)
                  if r["status"] != "unreadable"]
    print(f"{len(vaults)} tracked vaults in {DISCOVERED_VAULTS}")

    blocks = daily_blocks(end_day)          # the 31 midnight blocks are the same for every vault
    print(f"midnight blocks {blocks[0][1]} ... {blocks[-1][1]}\n")

    os.makedirs("data/history", exist_ok=True)
    table = []
    for i, v in enumerate(vaults, 1):
        rows = history(v["vault"], blocks)
        s = summarise(rows)
        with open(f"data/history/{v['vault'].lower()}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["day", "block", "tvl", "price_per_share", "daily_apy"])
            w.writeheader()
            w.writerows(rows)
        status = "active" if s.get("tvl", 0) >= MIN_TVL_USD else "below_min"
        table.append({"vault": v["vault"], "name": v["name"], "status": status, **s})
        print(f"[{i}/{len(vaults)}] {v['name'][:34]:<34} rate {pct(s.get('rate_7d')):>7}  "
              f"tvl ${s.get('tvl', 0):>14,.0f}  {s['note']}")

    fields = ["vault", "name", "status", "rate_7d", "range_7d_low", "range_7d_high", "range_30d_low",
              "range_30d_high", "tvl", "tvl_chg_1d", "tvl_chg_7d", "tvl_chg_30d", "flags", "note"]
    table.sort(key=lambda r: -r.get("tvl", 0))
    with open("data/ashborn_table.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(table)
    os.makedirs(TABLES_DIR, exist_ok=True)
    dated = f"{TABLES_DIR}/{end_day.isoformat()}.csv"
    with open(dated, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(table)
    print(f"\nsaved data/ashborn_table.csv and {dated} ({len(table)} vaults)")


if __name__ == "__main__":
    main()

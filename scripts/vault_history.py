"""
Read one vault at midnight (UTC) for each of the last 31 days, then compute:
  - current rate  = 7-day realized APY
  - 7D and 30D ranges of the daily APY
  - TVL change over 1, 7 and 30 days

Usage:
    python scripts/vault_history.py <vault_address> [END_DATE YYYY-MM-DD]

Writes every daily row to data/<vault>_history.csv so you can check it by hand.
"""
import csv
import os
import sys
from datetime import datetime, timedelta, timezone

from read_vault import block_timestamp, first_block_at_or_after, read_vault, w3

DAYS = 30                  # we need 31 midnights to get 30 daily changes
BLOCKS_PER_DAY = 7200      # 86,400 seconds / 12-second blocks (a guide, not a rule)


def midnight_ts(day):
    return int(datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc).timestamp())


def daily_blocks(end_day):
    """Midnight block for each day, oldest first. The first day uses a full search;
    every later day only searches a small window just after the previous midnight."""
    days = [end_day - timedelta(days=i) for i in range(DAYS, -1, -1)]
    blocks, prev = [], None
    for day in days:
        ts = midnight_ts(day)
        if prev is None:
            b = first_block_at_or_after(ts)
        else:
            hi = prev + BLOCKS_PER_DAY + 500
            while block_timestamp(hi) < ts:      # slow day: widen the window
                hi += 500
            b = first_block_at_or_after(ts, lo=prev, hi=hi)
        blocks.append((day, b))
        prev = b
    return blocks


def annualise(growth, days):
    """Turn a share-price ratio over `days` into an APY (daily compounding, 365-day year)."""
    return growth ** (365 / days) - 1


def summarise(rows):
    pps = [r["price_per_share"] for r in rows]
    tvl = [r["tvl"] for r in rows]
    daily_apy = [annualise(pps[i] / pps[i - 1], 1) for i in range(1, len(pps))]
    for r, a in zip(rows[1:], daily_apy):
        r["daily_apy"] = a
    last7, last30 = daily_apy[-7:], daily_apy[-30:]
    flags = [f"{r['day']}: daily APY {r['daily_apy']:.1%}" for r in rows[1:]
             if r["daily_apy"] > 1 or r["daily_apy"] < 0]
    return {
        "current_rate_7d": annualise(pps[-1] / pps[-8], 7),
        "range_7d": (min(last7), max(last7)),
        "range_30d": (min(last30), max(last30)),
        "tvl_now": tvl[-1],
        "tvl_change_1d": (tvl[-1] - tvl[-2], tvl[-1] / tvl[-2] - 1),
        "tvl_change_7d": (tvl[-1] - tvl[-8], tvl[-1] / tvl[-8] - 1),
        "tvl_change_30d": (tvl[-1] - tvl[0], tvl[-1] / tvl[0] - 1),
        "flags": flags,
    }


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    vault = sys.argv[1]
    end_day = (datetime.strptime(sys.argv[2], "%Y-%m-%d").date() if len(sys.argv) > 2
               else datetime.now(timezone.utc).date())

    rows = []
    for day, block in daily_blocks(end_day):
        r = read_vault(vault, block)
        if not r["measurable"]:
            sys.exit(f"{day}: not measurable ({r['reason']})")
        rows.append({"day": day.isoformat(), "block": block,
                     "tvl": r["tvl"], "price_per_share": r["price_per_share"]})
        print(f"  {day}  block {block}  tvl {r['tvl']:>16,.2f}  pps {r['price_per_share']:.12f}")

    s = summarise(rows)
    print(f"\n{r['name']} ({r['symbol']}), {rows[0]['day']} to {rows[-1]['day']}")
    print(f"  current rate (7D APY)  {s['current_rate_7d']:.2%}")
    print(f"  7D range               {s['range_7d'][0]:.2%} to {s['range_7d'][1]:.2%}")
    print(f"  30D range              {s['range_30d'][0]:.2%} to {s['range_30d'][1]:.2%}")
    print(f"  TVL now                ${s['tvl_now']:,.2f}")
    for k in ("1d", "7d", "30d"):
        usd, pct = s[f"tvl_change_{k}"]
        print(f"  TVL change {k:<4}        {usd:+,.2f} ({pct:+.2%})")
    print("  flags                  " + ("; ".join(s["flags"]) if s["flags"] else "none"))

    os.makedirs("data", exist_ok=True)
    path = f"data/{vault.lower()}_history.csv"
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["day", "block", "tvl", "price_per_share", "daily_apy"])
        w.writeheader()
        w.writerows(rows)
    print(f"\n  daily rows saved to {path}")


if __name__ == "__main__":
    main()

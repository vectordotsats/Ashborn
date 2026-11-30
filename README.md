# Ashborn

Vault apps show you a rate. Ashborn reads the vault contract and shows you what it actually paid.

It tracks USDC vaults on Ethereum: the rate they really earn, how much money is in them, and how that
changes day to day. Every number comes from the chain and can be checked against a block number.

Built by [@vectorsats](https://x.com/vectorsats). Work in progress.

## What it measures (v1)

- **Realized rate.** How fast the share price grew over the last 7 days, as a yearly %. Not the advertised number.
- **7D and 30D range.** Lowest and highest daily rate, so you can see how steady a vault is.
- **TVL**, and how it moved over 1, 7 and 30 days.

Coming later: gross vs net exposure, leverage, collateral mix, exit liquidity, admin powers, and a risk
score with published weights. See [the plan](docs/PLAN.md).

## Which vaults

- USDC vaults on Ethereum that follow the ERC-4626 standard.
- A vault gets in once it holds $1M or more. After that it is tracked for good, even if it shrinks,
  so you can see vaults decline and not just appear.
- Vaults are found by scanning Ethereum for deposit and withdraw events, plus a short list added by hand
  in `registry/manual_vaults.csv`. Every vault, hand-added or not, has to pass the same on-chain checks.

How each number is worked out: [methodology](docs/METHODOLOGY.md).

## How it works

1. `discover_vaults.py` scans recent blocks for vault events, checks each contract holds USDC,
   and keeps a permanent record of every vault it finds.
2. `run_all.py` reads every tracked vault at midnight UTC for the last 31 days and builds the table.
3. Data comes from an Ethereum node (Alchemy). No third-party yield feeds.

Status: data pipeline working and checked against pigi.finance on Gauntlet USDC Prime
(TVL matched to the cent, daily rates matched over 7 days). Next: database (Supabase),
daily runs (GitHub Actions), then the website.

## Files

| Path | What's in it |
|---|---|
| `scripts/` | The pipeline |
| `registry/manual_vaults.csv` | Vaults added by hand (address, note, where it came from) |
| `registry/discovered_vaults.csv` | Every vault ever found, with first/last seen and status |
| `records/tables/` | The full table for each day it was run |
| `docs/` | Plan, methodology, pipeline notes |

## Run it yourself

Needs Python 3.9+ and a free [Alchemy](https://www.alchemy.com) key.

```
git clone https://github.com/vectordotsats/Ashborn && cd Ashborn
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env               # put your Alchemy URL in .env

python3 scripts/discover_vaults.py               # find vaults (slow: scans 7 days of blocks)
python3 scripts/discover_vaults.py --manual-only # quick: only the hand-added list
python3 scripts/run_all.py                       # build today's table
```

One vault on its own:
```
python3 scripts/vault_history.py 0xdd0f28e19C1780eb6396170735D45153D261490d
```

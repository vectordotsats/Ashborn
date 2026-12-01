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

1. `discover_vaults.py` scans new blocks for vault events, checks each contract holds USDC,
   and adds confirmed vaults to a permanent record. It remembers what it has already scanned and
   ruled out, so every run builds on the last one instead of starting over.
2. `run_all.py` reads every vault in the permanent record at midnight UTC for the last 31 days and builds the table.
3. Data comes from an Ethereum node (Alchemy). No third-party yield feeds.

Status: data pipeline working and checked against pigi.finance on Gauntlet USDC Prime
(TVL matched to the cent, daily rates matched over 7 days). Next: database (Supabase),
daily runs (GitHub Actions), then the website.

## Files

| Path | What's in it |
|---|---|
| `scripts/` | The pipeline |
| `registry/manual_vaults.csv` | Vaults added by hand (address, note, where it came from) |
| `registry/discovered_vaults.csv` | Every vault ever found, with first/last seen and status. Saved the moment each vault is confirmed; nothing is ever removed. |
| `registry/checked_contracts.csv` | Contracts already ruled out (not a vault, or not USDC), so later runs skip them |
| `registry/scan_state.json` | How far the block scan has got and every candidate it has seen, so the scan only reads new blocks |
| `records/tables/` | The full table for each day it was run |
| `docs/` | Plan, methodology, pipeline notes |

## Run it yourself

You need three things:

- **Python 3.9 or newer.** Check with `python3 --version` (Mac) or `python --version` (Windows).
  If you don't have it, get it from [python.org](https://www.python.org/downloads/). On Windows, tick
  **"Add python.exe to PATH"** on the first screen of the installer.
- **Git.** Check with `git --version`. Mac: it installs itself the first time you run `git`.
  Windows: [git-scm.com](https://git-scm.com/download/win).
- **A free Alchemy key.** Sign up at [alchemy.com](https://www.alchemy.com), create an app on
  **Ethereum Mainnet**, and copy its HTTPS URL. It looks like
  `https://eth-mainnet.g.alchemy.com/v2/abc123...`. Keep it private.

Open a terminal. On Mac that's the Terminal app; on Windows use PowerShell. In VS Code,
**Terminal → New Terminal** works on both.

### 1. Download the project

Same on Mac and Windows:
```
git clone https://github.com/vectordotsats/Ashborn
cd Ashborn
```

### 2. Create and turn on a Python environment

This keeps Ashborn's libraries separate from the rest of your computer.

**Mac**
```
python3 -m venv .venv
source .venv/bin/activate
```

**Windows (PowerShell)**
```
python -m venv .venv
.venv\Scripts\activate
```
If Windows says running scripts is disabled, run this once, then try the activate line again:
```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

It worked if your terminal line now starts with `(.venv)`. You need to run the activate line
again every time you open a new terminal.

### 3. Install the libraries

Same on both:
```
pip install -r requirements.txt
```

### 4. Add your Alchemy key

**Mac**
```
cp .env.example .env
```
**Windows**
```
copy .env.example .env
```
Open `.env` in any editor (in VS Code: `code .env`) and replace the example line with your URL:
```
ETH_RPC_URL=https://eth-mainnet.g.alchemy.com/v2/your-key-here
```
Save it. `.env` is ignored by git, so your key never gets uploaded.

### 5. Run it

On Mac use `python3`, on Windows use `python`.

Read one vault, as it was at midnight UTC today. A good first test:
```
python3 scripts/read_vault.py 0xdd0f28e19C1780eb6396170735D45153D261490d
```
You should see `Gauntlet USDC Prime`, asset `USDC`, and its TVL.

30 days of history for that vault:
```
python3 scripts/vault_history.py 0xdd0f28e19C1780eb6396170735D45153D261490d
```

Find vaults, then build the full table:
```
python3 scripts/discover_vaults.py --manual-only   # quick: only the hand-added list
python3 scripts/discover_vaults.py                 # full: scans the last 7 days of blocks (slow on the free plan)
python3 scripts/run_all.py                         # reads every tracked vault and builds today's table
```
Results land in `data/` (your working files) and in `registry/` and `records/` (the permanent ones).

### If something goes wrong

| You see | What it means |
|---|---|
| `ETH_RPC_URL is not set` | `.env` is missing or still has the example key. Check step 4 and that you saved the file. |
| `401 Unauthorized` | Alchemy doesn't recognise the key. Copy the URL again from your Alchemy app. |
| `command not found: python3` (Mac) / `python is not recognized` (Windows) | Python isn't installed or isn't on your PATH. See the requirements above. |
| `No module named web3` | The environment isn't on. Run the activate line from step 2, then step 3. |
| `data/vaults.csv not found` | Run `discover_vaults.py` before `run_all.py`. |
| `NotOpenSSLWarning` on Mac | Harmless warning from the older Python that ships with macOS. You can ignore it. |

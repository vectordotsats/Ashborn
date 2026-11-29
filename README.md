# Ashborn

Measured, not advertised: what sits behind a stablecoin vault's yield, and whether you can get out.

v1: USDC vaults on Ethereum with >= $5M TVL.
- Realized rate (current, 7D range, 30D range) from on-chain share price
- TVL and its 1D / 7D / 30D change
- Later: gross vs net exposure, leverage, collateral mix, exit liquidity, admin powers, composite score

Docs: [Plan](docs/PLAN.md) · [Methodology](docs/METHODOLOGY.md) · [Pipeline](docs/PIPELINE.md)

## Run it locally
```
git clone https://github.com/vectordotsats/Ashborn && cd Ashborn
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # then put your Alchemy key in .env
python scripts/read_vault.py <vault_address> [YYYY-MM-DD]
```

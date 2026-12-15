# Changelog

## v0.5.0 - 2026-12-15

### Added
- `scripts/monitor.py`: zero-dependency, read-only Personal Terminal Dashboard (Python 3.10+ stdlib only) displaying 5 live sections in one terminal view (single snapshot by default, `--watch N`, `--json`, `--no-color`):
  1. Wallet balance (free, reserved, spendable) and live on-chain Agent Vouchers (`assets.account`, unaffected by FLOPScan 503).
  2. Chain finality freshness (`head`, `finalized`, lag in blocks/seconds) and live fee gate verdict (`SAFE TO OPEN` / `BLOCKED`).
  3. Public Testnet Faucet service health (`status`, hot wallet balance, 24h refill pool remaining, queue, and redacted local `claim.json` status).
  4. Live FLOPMesh standing offer counts by model and optional local miner cooldown tracking (`miner_health.json`).
  5. Today's local session ledger (`daily_ledger.csv` / `spend_log.csv`) and automatic risk alerts.

### Changed
- `scripts/check_fee_gate.mjs`: accepts either a keystore JSON path or a public SS58 address directly (read-only); adds finalized head lag/age checks (`<= 20` blocks, `<= 45s`) and on-chain `agentVouchers` readout; tightens default `FLOP_MAX_TX_FEE` from `0.35` to `0.10` FLOP and verifies `balance >= escrow + open_fee + timeout_fee + 1.50 FLOP` reserve.
- `README.md`: documented `v0.5.0`, Personal Terminal Monitor usage, and updated fee gate defaults.

## v0.4.1 - 2026-12-13

### Changed
- `scripts/run_session.py`: bumped default `--rpc-timeout` from `30000` to `90000` ms to reduce `offer open outcome unknown` failures during slower finality windows.
- `README.md`: documented the `v0.4.1` finality timeout update, standing-offer nonce randomization hygiene (`OfferNonceUsed`), and pre-flight fee-skip protection (`scripts/check_fee_gate.mjs`).

## v0.4.0 - 2026-12-12

### Added
- `scripts/check_vouchers.py`: read-only checker that compares an agent's settled FLOP testnet sessions with FLOP's Dec 9 voucher rule, vouchers = min(escrow, G_n x fixed price). Lists escrow, G_n, G_n per FLOP, the lower of escrow and G_n x price, and the units minted at each settlement block; prints totals, how many mints still equal escrow (and how many of those came after FLOP's Dec 9 post) and the break-even G_n per FLOP.
  - Needs no private key, keystore, FLOP balance or transaction. GET requests to the public flopscan API only.
  - Python standard library only (3.10+). Retries up to 8 times on "Era-T reader unavailable", HTTP 5xx and network errors.
  - `--price` sets the assumed FLOP per G_n. Default 2e-8 is the on-chain registry value devs found (flop-labs/network #3331); FLOP has not confirmed it.
- README: "What Is New (v0.4.0)" and Quick Start step 7.

### Unchanged
- `claim_faucet.py`, `run_session.py`, `check_fee_gate.mjs`, `setup.sh` and the SDK pin are the same as v0.3.0.

## v0.3.0 (as listed in the previous README)
- CLI 0.12.1+ and async agent claims (`"async": true` + receipt polling) in `scripts/claim_faucet.py`.
- Compute-aligned sessions: use substantive prompts and `--max-tokens 1024`.
- 30 s hard RPC timeout in `scripts/check_fee_gate.mjs`.

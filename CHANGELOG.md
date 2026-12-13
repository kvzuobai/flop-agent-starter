# Changelog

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

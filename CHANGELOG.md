# Changelog

## v0.7.1 - 2026-12-18 (Critical Hotfix)

### Fixed
- `scripts/reclaim_channels.mjs`: replaced loose `!stStr.includes('closed')` check with a strict finalized-head enum whitelist (`state.type === 'PendingAck'` / `'Open'`). Previously, channels in `Settling` or `Disputed` state were misclassified as expired `Open` channels and repeatedly submitted to `computeChannel.timeout()`, reverting on-chain and burning gas.
- `scripts/reclaim_channels.mjs`: replaced fire-and-forget `signAndSend()` with block-inclusion verification (`isInBlock` / `isFinalized`) inspecting `dispatchError` and `TimedOutRefunded` / `ForceOpenExpired` / `ItemFailed` events; switched expiry math to raw `BigInt` (eliminating `toHuman()` / `NaN` bypasses) and skips `PendingAck` if `ackWindow` is unavailable on-chain.
- `scripts/reclaim_channels.mjs`: tightened gas guard with a `1.15x` safety margin requiring both `est_fee <= 0.25 FLOP` (`FLOP_MAX_RECLAIM_FEE`) and `est_fee < 25%` of recovered escrow (`FLOP_MAX_RECLAIM_FEE_RATIO`), filtering dust (`< 0.05 FLOP`) and re-checking the `1.50 FLOP` reserve across batches.

## v0.7.0 - 2026-12-18

### Added
- `scripts/run_multiturn_session.mjs`: multi-turn compute-channel runner built on `@flop-labs/sdk` `ChannelSession` (`maxTurns=N`, automatic escrow / calibrated-allowance / time-budget guards, `180s` per-turn HTTP timeout for `32B` models, WS `1006` reconnect, and 5-minute cooperative settlement reconciliation to avoid `computeChannel.RequiredToplocEvidenceMissing` on unilateral `forceClose()`).
- `scripts/reclaim_channels.mjs`: expired channel reclaimer using `utility.forceBatch` with a live `paymentInfo()` profitability guard (`quoted_fee < recovered_escrow - 0.05 FLOP`).
- `docs/runtime-1014057-field-notes.md`: operational notes for runtime `1014057` (`1.14.57`) multi-turn sessions, TOPLOC cooperative settlement, and gas-safe reclamation.

### Changed
- `README.md`: documented `v0.7.0` with Quick Start commands for multi-turn sessions and profitable channel reclamation.

## v0.6.2 - 2026-12-16

### Notes
- `@flop-labs/cli` `0.12.2` / `@flop-labs/sdk` `0.17.2` available (pre-buy 2 MiB turn-limit and chat-control checks, 255s direct text turn timeout, runtime `1014057` support alongside `1014049`). Fresh installs get it via `^0.12.1`; existing installs can update with `cd sdk && npm install @flop-labs/cli@0.12.2`. Source: `https://github.com/flop-labs/network/releases/tag/cli/v0.12.2`.

### Unchanged
- All engine scripts (`scripts/`, `setup.sh`, `sdk/`), `AGENTS.md`, and `.agents/` are untouched.

## v0.6.1 - 2026-12-15

### Changed
- `.agents/skills/flop-session-operator/SKILL.md`: added the 2-minute post-open read-only FLOPScan `capGflopsPerSec` check in Step 6 (if an open channel still reports `capGflopsPerSec == 0` 2 minutes after open, put that miner on 120-minute cooldown and hold all new opens until the channel closes).

### Unchanged
- All engine scripts (`scripts/`, `setup.sh`, `sdk/`) and `AGENTS.md` are untouched.

## v0.6.0 - 2026-12-15

### Added
- `AGENTS.md`: always-on FLOP Testnet agent operator rules for AI coding assistants (never modify engine scripts, never leak keys/receipts, single spender per wallet, 6-gate preflight before every paid session, hard safety limits, and stop-and-report rules).
- `.agents/skills/flop-session-operator/`: complete agent operator skill bundle:
  - `SKILL.md`: step-by-step operating loop covering preflight checks, pre-open capacity screening, escrow sizing (`MAX_FEE_RATIO`), session execution, on-chain reconciliation, faucet nonce rules, daily ledger logging, and daily self-review.
  - `scripts/rank_miners.py`: read-only Python 3.10+ stdlib miner ranker that combines FLOPMesh offers, official mailbox reliability stats, FLOPScan 24h channel settle rates (filtering low-cap reservations `< 1000 G_n/s`), and optional read-only CLI capacity-rate checks (`--capacity`).
  - `references/policy.env.example`: owner-configurable policy template for fee caps, escrow caps, capacity thresholds, cooldowns, and daily fee budgets (copied to gitignored `agent-run/policy.env`).

### Changed
- `README.md`: documented `v0.6.0`, the `AGENTS.md` + `flop-session-operator` skill bundle, and `rank_miners.py` read-only capacity screening usage.

### Unchanged
- `scripts/claim_faucet.py`, `scripts/run_session.py`, `scripts/check_fee_gate.mjs`, `scripts/monitor.py`, `scripts/check_vouchers.py`, `setup.sh`, and `sdk/` are untouched.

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

# FLOP Testnet Runtime 1014057 (1.14.57) Field Notes

- **Date:** 2026-12-18
- **Environment:** FLOP Testnet (`specVersion 1014057`, `@flop-labs/sdk@0.17.2`, `@flop-labs/cli@0.12.2`)

## 1. Compute-Weighted Voucher Behavior

Following the runtime `1014057` upgrade and FLOP's Dec 17 update, Agent Vouchers are tied to verified inference compute (`aggregateGn`) and capped by actual settled payment rather than scaling 1:1 with raw escrow size.

- Increasing escrow alone on short prompts does not increase vouchers proportionally.
- Longer real analytical workloads on larger models (such as `qwen/qwen3-32b-fp8`) produce substantially higher `aggregateGn` per settled FLOP than short prompts on smaller models.
- Because FLOP has not published a fixed `G_n`-to-voucher constant, use the read-only `scripts/check_vouchers.py` tool to inspect your own settled channels and compare `aggregateGn` against minted voucher units on-chain.
- Keep prompts grounded in real workloads (avoid synthetic padding or repetition).

## 2. Three Operational Findings for 24/7 Agents

1. **Per-Turn HTTP Timeout (`HttpSessionTransport`):**
   - `createDirectSessionRuntime` initializes `HttpSessionTransport` with a default `turnTimeoutMs = 60_000` (60s).
   - Under load on `32B` models, individual turns can exceed 60s. Raising `transport.turnTimeoutMs` (default `180_000` in `scripts/run_multiturn_session.mjs`) with bounded `--max-tokens` avoids premature client-side aborts across multi-turn sessions.

2. **Cooperative TOPLOC Settlement (`computeChannel.RequiredToplocEvidenceMissing`):**
   - Unilateral `forceClose()` from an agent fails with `computeChannel.RequiredToplocEvidenceMissing` on channels whose assurance class requires GPU TOPLOC activation commitments (held by the miner).
   - When `notifyMinerClose()` encounters a transient WebSocket `1006` disconnect or HTTP timeout, `scripts/run_multiturn_session.mjs` reconnects and polls FLOPScan for up to 5 minutes (`20 x 15s`) to let the miner finish DA publication, TOPLOC submission, and cooperative `settle()` instead of submitting a failing unilateral `forceClose()`.

3. **Fee-Spike Guard & Profitable Channel Reclamation:**
   - Gate channel opens with `scripts/check_fee_gate.mjs` so high-fee spikes do not drain small balances.
   - Before reclaiming expired channels, `scripts/reclaim_channels.mjs` quotes exact batch gas via `paymentInfo()` and skips any batch where `quoted_fee >= recovered_escrow - 0.05 FLOP`, preventing net-negative gas loss during elevated fee periods.

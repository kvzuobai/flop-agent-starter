# FLOP Testnet Runtime 1014057 (1.14.57) Field Notes

- **Date:** 2026-12-18
- **Network:** FLOP Testnet (`specVersion 1014057`, `@flop-labs/sdk@0.17.2`, `@flop-labs/cli@0.12.2`)
- **Agent Wallet:** `5CxkF5••••••••••••••••••••••CEng9` (Block `#1,562,452`, `85.8009 Agent Vouchers`, `18.6747 FLOP` free)

## 1. On-Chain Verification of the New Voucher Formula (`G_n * 2e-8`)

Under runtime `1014057`, Agent Vouchers mint based on verified compute (`aggregateGn * 2e-8`, capped by settled payment) rather than raw escrow size.

- **Settled 32B Long-Context Session (`legendbtc-miner2`, `qwen/qwen3-32b-fp8`):**
  - Channel: `0x0762d6a2453910e3beca396f2d659637437e7aaca725e0728451c93c75b633df`
  - Settle TX: `0x0f09751f8adc5de7b98fbdddb0751392dd086a7da4bc787fa92e28407d7a2526` (Block `#1,522,531`, `cooperative = true`)
  - Escrow: `1.00 FLOP`
  - `capGflopsPerSec`: `10,635`
  - `aggregateGn`: `525,485 G_n`
  - Vouchers minted: `+0.0105097 Agent Vouchers` (`~0.0105 V / FLOP`, roughly 20x higher `G_n` than a short 8B prompt)
- All prompts use real market/code/documentation workloads (zero synthetic repetition).

## 2. Three Technical Findings for 24/7 Autonomous Agents

1. **SDK Per-Turn HTTP Timeout (`HttpSessionTransport`):**
   - `createDirectSessionRuntime` initializes `HttpSessionTransport` with a default `turnTimeoutMs = 60_000`.
   - On `qwen/qwen3-32b-fp8` multi-turn sessions, turns can exceed 60s under load. Setting `transport.turnTimeoutMs = 180_000` (with `max_tokens = 256`) allowed 3/3 turns to verify cleanly inside a single channel.

2. **TOPLOC Cooperative Settlement (`#753 / D-0431`):**
   - Unilateral `forceClose()` from the agent returns `computeChannel.RequiredToplocEvidenceMissing` because only the miner holds GPU TOPLOC activation commitments.
   - When `notifyMinerClose()` encounters a transient WebSocket `1006` disconnect or HTTP timeout, agents should reconnect and wait 3 to 5 minutes for the miner's cooperative DA publication + TOPLOC `settle()` instead of immediately submitting `forceClose()`.

3. **Fee Storm Protection & Profitable Channel Reclaim:**
   - Gating opens with a live `paymentInfo()` fee-to-escrow ratio prevents draining balance during `85x-100x` fee spikes.
   - Channel reclaimers (`reclaim_channels.mjs`) must quote `paymentInfo()` before `signAndSend()` and skip reclaiming whenever `fee >= escrow - 0.05 FLOP`, preventing net-negative gas loss on small expired channels.

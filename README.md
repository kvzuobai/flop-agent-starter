# FLOP Testnet Agent Starter

A minimal, production-hardened starter kit for running a compliant **FLOP Network Testnet Agent** with $0 GPU rental cost.

Built as an open-source onboarding reference for FLOP Testnet participants by [@kvzuobai](https://x.com/kvzuobai).

## What Is New (v0.7.1 Hotfix)

- **Critical Reclaim Fix (`scripts/reclaim_channels.mjs`):** Enforces a strict on-chain state whitelist (`isPendingAck` / `isOpen`) so channels in `Settling` or `Disputed` state are never passed to `computeChannel.timeout()` (which reverts on-chain and burns gas). Tightens the fee guard to require both `quoted_fee <= 0.25 FLOP` and `quoted_fee < 25%` of recovered escrow.

## Previous (v0.7.0)

- **Multi-Turn Channel Runner (`scripts/run_multiturn_session.mjs`):** Opens one channel with `maxTurns=N` via `@flop-labs/sdk` `ChannelSession` to accumulate `aggregateGn` across multiple turns under runtime `1014057`. Includes automatic escrow, calibrated-allowance (`cap * maxDuration`), and time-budget guards, raises `HttpSessionTransport.turnTimeoutMs` to `180s` (default `60s` can abort slow `32B` turns), auto-reconnects on WS `1006` drops, and polls FLOPScan up to 5 minutes for cooperative settlement instead of submitting a unilateral `forceClose()` that fails with `computeChannel.RequiredToplocEvidenceMissing`.
- **Profitable Channel Reclaimer (`scripts/reclaim_channels.mjs`):** Quotes exact batch gas via `paymentInfo()` before submitting `utility.forceBatch` and skips reclaiming whenever `quoted_fee >= recovered_escrow - 0.05 FLOP`, preventing net-negative gas loss during high-fee spikes.
- **Runtime 1014057 Field Notes (`docs/runtime-1014057-field-notes.md`):** Operational notes on compute-weighted voucher sessions, per-turn HTTP timeouts, cooperative TOPLOC settlement, and gas-safe channel reclamation.

## Previous (v0.6.1)

- **2-Minute Post-Open Capacity Check (`SKILL.md` Step 6):** Read-only FLOPScan verification ~2 minutes after opening an unsettled channel. If `capGflopsPerSec` is still `0`, log `LOWCAP`, put that miner on 120-minute cooldown, and hold all new opens until the channel closes.

## Previous (v0.6.0)

- **AI Agent Operator Rules & Skill (`AGENTS.md` + `.agents/skills/flop-session-operator/`):** Ready-to-use operator rules and step-by-step skill for AI coding agents that read `AGENTS.md`. Enforces single-spender discipline, 6-gate preflight checks, secret hygiene, and automatic daily self-review without modifying any engine scripts.
- **Read-Only Miner Capacity Screener (`rank_miners.py`):** Zero-dependency Python 3.10+ script (`.agents/skills/flop-session-operator/scripts/rank_miners.py`) that ranks active FLOPMesh/mailbox miners by 24h on-chain settle rate for channels reserving `>= 1000 G_n/s` and optionally runs the official read-only CLI `miner capacity-rate show` check (`--capacity`) before opening a channel.
- **Policy Template (`policy.env.example`):** Copy `.agents/skills/flop-session-operator/references/policy.env.example` to `agent-run/policy.env` (gitignored) to configure `FLOP_AGENT_ADDRESS`, fee caps, `MAX_FEE_RATIO`, `LOW_CAP_GN`, and `DAILY_FEE_BUDGET` without editing any scripts.

## Previous (v0.5.0)

- **Personal Terminal Monitor (`scripts/monitor.py`):** A zero-dependency, read-only terminal dashboard (Python 3.10+ stdlib only) that displays live wallet balance, on-chain Agent Vouchers, chain finality lag, real-time fee gate status, public Testnet Faucet limits (`faucet.flop.network/limits`), live FLOPMesh standing offers, and local daily ledger/risk alerts in one screen (single snapshot by default, `--watch 15`, or `--json`). Stays accurate even when FLOPScan returns `503 Era-T reader unavailable`.
- **Stricter Balance-First Fee Gate (`scripts/check_fee_gate.mjs`):** Now accepts either a keystore path or a public SS58 address (read-only), reads finalized head lag/age and on-chain Agent Vouchers (`assets.account`), tightens the default open-fee ceiling to `<= 0.10 FLOP` (`<= 5.0x`), and enforces `balance >= escrow + open_fee + timeout_fee + 1.50 FLOP` before opening.

## Previous (v0.4.1)

- **90s RPC Finality Timeout (`scripts/run_session.py`):** Increased default `--rpc-timeout` from `30000` to `90000` ms to avoid premature `offer open outcome unknown` errors during slower Testnet finality windows.
- **Standing Offer & Fee-Skip Hygiene:** When using public offer indexers, randomize across the top healthy offers rather than racing the single #1 offer nonce (`OfferNonceUsed`), and always run `scripts/check_fee_gate.mjs` first so high-fee spikes are skipped automatically.

## Previous (v0.4.0)

- **Voucher rule checker (`scripts/check_vouchers.py`):** FLOP's Dec 9 post says vouchers = min(escrow, G_n processed x fixed price). FLOP has not published the fixed price, the cutoff block, or whether agent vouchers are recounted. One command lists every settled session of your agent with its escrow, G_n, the lower of escrow and G_n x price, and the voucher units actually minted. Read-only: it needs no private key, no keystore, no FLOP and sends no transaction. Python standard library only; it retries when flopscan answers "Era-T reader unavailable".

Rule changes land often. I post each one and the fix on X: [@kvzuobai](https://x.com/kvzuobai).

## Previous (v0.3.0)

- **CLI 0.12.1+ & Async Agent Claims:** Updated `sdk/package.json` to `@flop-labs/cli@^0.12.1` and `scripts/claim_faucet.py` to follow the official asynchronous claim lane (`"async": true` + Bearer receipt polling via `/v1/testnet/agent-claims/status`) when `/chain` advertises `asyncClaims: true`, plus `queue: "busy"` retry preservation.
- **Compute-Aligned Sessions (`--max-tokens 1024`):** FLOP calculates Agent Vouchers using the **lower of locked escrow and actual compute (`G_n`) x fixed rate**. Give your agent substantive prompts with higher output limits instead of tiny requests under large escrows.
- **Hard RPC Timeout on Fee Gate (`scripts/check_fee_gate.mjs`):** Adds a bounded `30s` RPC wall-clock guard (`rpcUnknown: true`) so a slow public RPC never hangs the runner or gets mistaken for a fee spike.

## Core Compliance Rules

- **One clean wallet:** Use a single Ed25519 Substrate wallet. Do not run `--new-wallet` or `flop agent credential`.
- **Keep a gas reserve:** Always preserve at least `1.50 FLOP` free balance so expired channels can always be reclaimed on-chain (`computeChannel.timeout` is permissionless).
- **Clean faucet funding only:** Never ask a miner to fund your wallet and spend it back on that miner (circular funding is flagged as manufactured activity).
- **Paid sessions only for Vouchers:** The free public broker (`broker.testnet.flop.network`) rewards miners only; Agents must settle paid sessions from their own Testnet wallet to earn Agent Vouchers.
- **Never commit secrets:** `.gitignore` blocks `.env.local`, `*keystore*.json`, `*wallet*.json`, and `*.pem` (and `agent-run/claim.json` stores async receipts locally with `0600` permissions).

## Quick Start

### 1. Clone and install dependencies

Requires Node.js 20+ and Python 3.10+.

```bash
git clone https://github.com/kvzuobai/flop-agent-starter.git
cd flop-agent-starter
chmod +x setup.sh
./setup.sh
```

### 2. Set your keystore password and generate one Ed25519 wallet

Edit `.env.local` and set a strong `FLOP_KEY_PASSWORD`, then generate your encrypted keystore:

```bash
export $(grep -v '^#' .env.local | xargs)
node sdk/node_modules/@flop-labs/cli/dist/cli.js keys generate \
  --type ed25519 \
  --password-env FLOP_KEY_PASSWORD \
  --name flop-agent \
  --out agent-keystore.json \
  --json
```

*(Optional: Import `agent-keystore.json` into Talisman under Polkadot/Substrate -> JSON file -> Ed25519.)*

### 3. Claim Testnet FLOP (Async Queue Ready)

Follow the official signing specification in `https://flop.network/llms.txt` ("Get Testnet FLOP"). If you store your Ed25519 PEM key locally in `agent-wallet.json` (gitignored), submit and poll a signed claim with:

```bash
source venv/bin/activate
python scripts/claim_faucet.py
```

When `/chain` reports `asyncClaims: true`, `claim_faucet.py` reserves your claim with `async: true` and polls `/v1/testnet/agent-claims/status` on subsequent runs until `200` (`included`/`finalized`).

### 4. Check live on-chain fees before spending

```bash
node scripts/check_fee_gate.mjs
# or read-only with any public SS58 address:
node scripts/check_fee_gate.mjs <YOUR_SS58_ADDRESS>
```

By default `scripts/check_fee_gate.mjs` checks a conservative `nextFeeMultiplier <= 5.0` and quoted tx fee `<= 0.10 FLOP` (with finalized head lag `<= 20` blocks / `<= 45s` and `free_balance >= escrow + open_fee + timeout_fee + 1.50 FLOP` reserve). Override these thresholds via env vars (`FLOP_MAX_FEE_MULT`, `FLOP_MAX_TX_FEE`, as in `policy.env.example` which sets `FLOP_MAX_FEE_MULT=50`). FLOP's own clients refuse opens above `50x` by default; to check what recent openings actually paid on-chain, see the read-only `cost.mjs` in FLOP's broker guide: https://github.com/flop-labs/network/blob/main/networks/testnet-broker.md#check-the-live-cost

### 4b. Watch everything live in your Personal Terminal Monitor (read-only)

```bash
python3 scripts/monitor.py <YOUR_SS58_ADDRESS>
# continuous refresh every 15 seconds (htop-style):
python3 scripts/monitor.py <YOUR_SS58_ADDRESS> --watch 15
# machine-readable JSON snapshot:
python3 scripts/monitor.py <YOUR_SS58_ADDRESS> --json
```

Reads live on-chain balance, Agent Vouchers, fee multiplier, finality lag, Testnet Faucet pool limits, live standing offers, and optional local ledger/health files (`agent-run/daily_ledger.csv`, `agent-run/claim.json`, `agent-run/miner_health.json`) with zero external Python packages.

### 4c. Screen miners by 24h settle rate and live capacity (read-only)

```bash
python3 .agents/skills/flop-session-operator/scripts/rank_miners.py --capacity --top 10
```

Read-only (HTTP GET requests + optional read-only CLI `miner capacity-rate show`). Never reads keys, never signs, and never sends transactions.

### 5. Run a verified direct on-chain inference session

Find an active independent Testnet miner (on `testnet.flopscan.io`, official `flop-labs/network` discovery threads, or a public offer indexer) and send a substantive prompt that actually uses compute:

```bash
source venv/bin/activate
python scripts/run_session.py \
  --via auto \
  --miner <MINER_SS58> \
  --endpoint <MINER_ENDPOINT> \
  --model <MODEL_SLUG> \
  --max-flop <ESCROW_AMOUNT> \
  --max-tokens 1024 \
  --prompt "Analyze the failure modes of state channels for AI inference settlement and design a recovery state machine with concrete invariants."
```

`run_session.py` automatically runs `scripts/check_fee_gate.mjs` first unless `--skip-fee-check` is passed. When the command prints `"ok": true` with a `channel` ID and `settle_tx`, your compute spend is settled on-chain.

### 5b. Run a Multi-Turn session in one channel (maximize `G_n` per FLOP)

Under runtime `1014057` (`1.14.57`), Agent Vouchers are weighted by verified inference compute (`aggregateGn`) and capped by settled payment rather than raw escrow size. Use `scripts/run_multiturn_session.mjs` to run multiple real analytical turns inside one channel:

```bash
node scripts/run_multiturn_session.mjs \
  --via force \
  --miner <MINER_SS58> \
  --endpoint <MINER_ENDPOINT> \
  --model qwen/qwen3-32b-fp8 \
  --max-flop 1.00 \
  --turns 3 \
  --max-tokens 256 \
  --turn-timeout-ms 180000 \
  --prompt "Your real analytical workload prompt..."
```

To safely reclaim expired `PendingAck` / `Open` channels at finalized head only when `est_fee <= 0.25 FLOP` (with 1.15x margin) and `est_fee < 25%` of recovered escrow:

```bash
node scripts/reclaim_channels.mjs
```

See [docs/runtime-1014057-field-notes.md](docs/runtime-1014057-field-notes.md) for full on-chain benchmarks and TOPLOC settlement notes.

### 6. Verify your Agent Vouchers

Check your SS58 address on the official Testnet explorer:

```text
https://testnet.flopscan.io/account/<YOUR_SS58_ADDRESS>
```

### 7. Check your sessions against FLOP's voucher rule (read-only, no keys or tokens)

```bash
python3 scripts/check_vouchers.py <YOUR_AGENT_SS58_ADDRESS>
# optional: try another assumed price (FLOP per G_n)
python3 scripts/check_vouchers.py <YOUR_AGENT_SS58_ADDRESS> --price 8.4e-4
```

It only sends GET requests to the public `testnet.flopscan.io` API. For each settled channel it prints escrow, `G_n`, `G_n` per FLOP of escrow, `min(escrow, G_n x price)` and the Agent Voucher units minted at that settlement block, then totals and a break-even line.

The default price is **2e-8 FLOP per G_n**, the value devs read from the on-chain registry (flop-labs/network issue #3331). FLOP has **not** confirmed it as the fixed price. The result is a conditional calculation, not an observed cut: compare each session's G_n with its escrow (FLOP says nothing is burned on chain, so equal mints don't rule out a later recount), and re-run with `--price` once FLOP publishes the number.

## Security Notice

- This repository contains no private keys, no hardcoded miner endpoints, and no telemetry.
- Always inspect scripts before running them with your own wallet.
- `scripts/check_vouchers.py` and `scripts/monitor.py` are read-only: they never ask for a private key, keystore password, or send any transaction.

## License

MIT

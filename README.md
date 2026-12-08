# FLOP Testnet Agent Starter

A minimal, production-hardened starter kit for running a compliant **FLOP Network Testnet Agent** with $0 GPU rental cost.

Built as an open-source onboarding reference for FLOP Testnet participants by [@kvzuobai](https://x.com/kvzuobai).

## What Is New (v0.2.0)

- **CLI 0.11.0+ Support:** Updated `sdk/package.json` to `@flop-labs/cli@^0.11.0` (removes legacy SDK 0.14.0 override so it runs cleanly on runtime `1014047+`).
- **Pre-Flight On-Chain Fee Gate (`scripts/check_fee_gate.mjs`):** Queries live `transactionPayment.nextFeeMultiplier`, `paymentInfo`, and free balance on `wss://testnet.flop.network` before opening any channel, preventing gas burn during temporary fee spikes.
- **Standing Offer Support (`--via offer` / `--via auto`):** Supports offer-backed channels (`openChannelWithOffer`) via optional `FLOP_INDEXER_URL` to avoid `PendingAck` / `ACK_TIMEOUT` stalls.
- **Faucet Queue Readiness (`HTTP 202`):** `scripts/claim_faucet.py` preserves the idempotent nonce when the faucet returns `queued` / `pending` / `already_queued`.

## Core Compliance Rules

- **One clean wallet:** Use a single Ed25519 Substrate wallet. Do not run `--new-wallet` or `flop agent credential`.
- **Keep a gas reserve:** Always preserve at least `1.50 FLOP` free balance so expired channels can always be reclaimed on-chain.
- **Clean faucet funding only:** Never ask a miner to fund your wallet and spend it back on that miner (circular funding is flagged as manufactured activity).
- **Paid sessions only for Vouchers:** The free public broker (`broker.testnet.flop.network`) rewards miners only; Agents must settle paid sessions from their own Testnet wallet to earn Agent Vouchers.
- **Never commit secrets:** `.gitignore` blocks `.env.local`, `*keystore*.json`, `*wallet*.json`, and `*.pem`.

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

### 3. Claim Testnet FLOP

Follow the official signing specification in `https://flop.network/llms.txt` ("Get Testnet FLOP"). If you store your Ed25519 PEM key locally in `agent-wallet.json` (gitignored), submit a signed claim with:

```bash
source venv/bin/activate
python scripts/claim_faucet.py
```

Note: Respect faucet rate limits (`HTTP 503` / `429` cooldowns) and keep your idempotent nonce when a claim is queued (`HTTP 202`).

### 4. Check live on-chain fees before spending

```bash
node scripts/check_fee_gate.mjs
```

By default this checks `nextFeeMultiplier <= 5.0`, quoted tx fee `<= 0.35 FLOP`, and free balance `>= 1.50 FLOP`.

### 5. Run a verified direct on-chain inference session

Find an active independent Testnet miner in the official `flop-labs/network` GitHub discovery threads or a public offer indexer, then run:

```bash
source venv/bin/activate
python scripts/run_session.py \
  --via auto \
  --miner <MINER_SS58> \
  --endpoint <MINER_ENDPOINT> \
  --model <MODEL_SLUG> \
  --max-flop <ESCROW_AMOUNT> \
  --prompt "Explain how verifiable decentralized inference works in 5 concise bullet points."
```

`run_session.py` automatically runs `scripts/check_fee_gate.mjs` first unless `--skip-fee-check` is passed. When the command prints `"ok": true` with a `channel` ID and `settle_tx`, your compute spend is settled on-chain.

### 6. Verify your Agent Vouchers

Check your SS58 address on the official Testnet explorer:

```text
https://testnet.flopscan.io/account/<YOUR_SS58_ADDRESS>
```

## Security Notice

- This repository contains no private keys, no hardcoded miner endpoints, and no telemetry.
- Always inspect scripts before running them with your own wallet.

## License

MIT

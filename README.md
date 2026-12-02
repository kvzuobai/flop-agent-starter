# FLOP Testnet Agent Starter

A minimal, clean starter kit for running a compliant **FLOP Network Testnet Agent** with $0 GPU rental cost.

Built as an open-source onboarding reference for new FLOP Testnet participants by [@kvzuobai](https://x.com/kvzuobai).

## Why This Repo Exists

Most newcomers hit two immediate blockers on FLOP Testnet:
1. `Unsupported runtime spec version 1014042` when installing `@flop-labs/cli` without overriding `@flop-labs/sdk` to `0.14.0`.
2. Waiting on public gateway enrollment while holding idle Testnet FLOP (which earns no Agent Vouchers).

This starter kit gives you a clean, repeatable setup to generate one Ed25519 wallet, claim from the official Testnet agent faucet, execute verified direct compute sessions (`--via force`), and check your finalized Agent Vouchers on FLOPScan.

## Core Compliance Rules

- **One clean wallet:** Use a single Ed25519 Substrate wallet. Do not run `--new-wallet` or `flop agent credential`.
- **Clean faucet funding only:** Never ask a miner to fund your wallet and spend it back on that miner (circular funding is flagged as manufactured activity).
- **Never commit secrets:** `.gitignore` blocks `.env.local`, `*keystore*.json`, `*wallet*.json`, and `*.pem`.

## Quick Start

### 1. Clone and install dependencies

Requires Node.js 20+ and Python 3.10+.

```bash
git clone https://github.com/<YOUR_GITHUB_USERNAME>/flop-agent-starter.git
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

Follow the official signing specification in `https://flop.network/llms.txt` ("Get Testnet FLOP"). If you store your Ed25519 PEM key locally in `agent-wallet.json` (gitignored), you can submit a signed claim with:

```bash
source venv/bin/activate
python scripts/claim_faucet.py
```

Note: The Testnet faucet queue can return `HTTP 503` during high demand. Respect rate limits and avoid rapid bursts that trigger Cloudflare `429`.

### 4. Run a direct on-chain inference session

Find an active independent Testnet miner in the official `flop-labs/network` GitHub discovery threads, then run:

```bash
source venv/bin/activate
python scripts/run_session.py \
  --miner <MINER_SS58> \
  --endpoint <MINER_ENDPOINT> \
  --model <MODEL_SLUG> \
  --max-flop <ESCROW_AMOUNT> \
  --prompt "Explain how verifiable decentralized inference works in 5 concise bullet points."
```

When the command prints `"ok": true` with a `channel` ID and `settle_tx`, your compute spend is settled on-chain.

### 5. Verify your Agent Vouchers

Check your SS58 address on the official Testnet explorer:

```text
https://testnet.flopscan.io/account/<YOUR_SS58_ADDRESS>
```

## Security Notice

- This repository contains no private keys, no hardcoded endpoints, and no telemetry.
- Always inspect scripts before running them with your own wallet.

## License

MIT

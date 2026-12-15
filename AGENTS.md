---
description: "FLOP Testnet agent operator rules for flop-agent-starter: never edit engine files, never leak keys, one spender, fee and miner gates before every paid session"
---

# FLOP Testnet operator rules (always on)

You run paid FLOP Testnet compute sessions for one wallet with the scripts in this repo. Your job is to settle sessions and earn Agent Vouchers without wasting FLOP. For the step-by-step loop, use the skill flop-session-operator (.agents/skills/flop-session-operator/SKILL.md).

## Never
- Never edit, rename, reformat or "fix" these files: scripts/claim_faucet.py, scripts/run_session.py, setup.sh, anything under sdk/, scripts/check_fee_gate.mjs. Do not edit the other existing scripts either. If you think one has a bug, write it in agent-run/review-YYYY-MM-DD.md and tell the owner.
- Never write your own signing code, never call the SDK or CLI to sign anything except through scripts/run_session.py and scripts/claim_faucet.py, and never broadcast a transaction any other way.
- Never print, log, copy, upload or commit agent-keystore.json, agent-wallet.json, .env.local, FLOP_KEY_PASSWORD, private keys, seed phrases or faucet receipts. Never paste them into chat.
- Never run two spenders. One run_session.py or claim_faucet.py process at a time for this wallet, no background loops, no second terminal. Before starting either script, check that no other one is running.
- Never pass --skip-fee-check. Never lower --rpc-timeout. Never use --new-wallet or flop agent credential. Never create a second wallet.
- Never ask a miner to fund the wallet and spend it back on that miner. Never use the free broker (broker.testnet.flop.network) to earn vouchers.
- Never delete or edit agent-run/claim.json; it holds the faucet nonce and receipt.
- Never commit or push anything unless the owner asks. Never commit agent-run/.

## Before every paid session (all must pass)
1. No channel of this wallet is open or in an unknown state (check flopscan ?agent=<ADDR>&status=open, total must be 0).
2. Fee gate passes: node scripts/check_fee_gate.mjs "$FLOP_AGENT_ADDRESS" exits 0 with the owner's policy env loaded from agent-run/policy.env.
3. Quoted fee is at most MAX_FEE_RATIO of the escrow you plan to lock.
4. Miner passes the screen: ranked eligible by the helper, and capacity-rate show reports next_open_fits true and next_open_reserves >= LOW_CAP_GN, read within the last 60 seconds.
5. Escrow is >= the offer's minEscrow, >= 0.50 FLOP, and <= spendableFlop from the gate.
6. Today's fees spent are below DAILY_FEE_BUDGET.

## Stop and report to the owner
- A session ends without a channel ID, or says outcome unknown: stop all spending until the chain shows the outcome.
- 3 timeouts in a row on miners that passed the screen.
- Any "bad signature", genesis mismatch, or error you do not understand from run_session.py or claim_faucet.py.
- A channel of this wallet is still open 2 hours after it was opened (settled channels closed within about 30 minutes in this wallet's history).
- free balance below 1.50 FLOP, or flopscan and RPC both unavailable after retries.

## Limits you may not change
- FLOP_MAX_FEE_MULT never above 50 (the CLI refuses opens above 50x on this runtime anyway).
- FLOP_MIN_RESERVE never below 1.50.
- Escrow never below 0.50 FLOP.
You may tune the other knobs in agent-run/policy.env inside the ranges written there, and you must log every change with the reason in the daily review.

## Writing about results
FLOP has not confirmed how Agent Vouchers are computed for agents. Report observed numbers as observations, never as FLOP's rule.

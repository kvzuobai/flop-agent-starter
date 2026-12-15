---
name: flop-session-operator
description: Runs one paid FLOP Testnet compute session at a time for this repo's wallet - fee gate, miner and capacity screen, escrow sizing, run_session.py, on-chain check, faucet refill, daily ledger and self-review. Use when asked to run, schedule, debug or review FLOP Testnet sessions, Agent Vouchers, faucet claims, miners or timeouts.
---

# FLOP session operator

Run from the repo root. Bash shown; on Windows PowerShell set env vars with $env:NAME="value".
AGENTS.md rules always apply. This skill never needs an engine file change.

## 0. Setup (once)
- ./setup.sh must have been run (Node + CLI in sdk/node_modules). Check: test -f sdk/node_modules/@flop-labs/cli/dist/cli.js
- mkdir -p agent-run; if agent-run/policy.env is missing, copy .agents/skills/flop-session-operator/references/policy.env.example there and ask the owner to fill FLOP_AGENT_ADDRESS. Never invent the address.
- Load policy before every step: set -a; . agent-run/policy.env; set +a
- Shorthand used below: ADDR="$FLOP_AGENT_ADDRESS"; FS=https://testnet.flopscan.io

## 1. Why sessions failed so far (learn this)
- Channels whose reservation capGflopsPerSec was under 1000 G_n/s never settled: in this wallet 0 of 71 (60 of them reserved 0), and across 63 busy miners on Dec 15 2026, 0 of 29,809. Channels that reserved 1000 or more settled 98.8% network-wide. This is an observation from flopscan data, not a documented FLOP rule, so keep checking it in the daily review.
- So the miner's free capacity at open time matters more than the fee cap. Check it right before every open (step 4).
- A timed-out channel refunds its escrow (all 102 in this wallet were refunded in full) but you still pay the fees, and the escrow stays locked until someone times the channel out (some took days).

## 2. Fee policy (owner's numbers, not FLOP's)
- Fee per transaction is about 0.0135 FLOP per 1x multiplier: 0.41 at 30x, 0.66 at 49x, 0.68 at 50x, 1.01 at 75x, 1.35 at 100x. The gate quotes the timeout call and uses it as the open-fee estimate.
- The multiplier moved between 30x and 100x on Dec 14-15 and is capped at 100x on this runtime. The CLI refuses to open above 50x, so FLOP_MAX_FEE_MULT above 50 does nothing useful.
- Value per attempt = settle probability x escrow in vouchers (observed 1 voucher per FLOP of settled escrow in this wallet, not confirmed by FLOP) against fees = open fee + timeout fee when it fails.
  - 50x, escrow 5, settle 99%: about 4.95 vouchers for about 0.69 FLOP of fees.
  - 50x, escrow 1, settle 99%: about 0.99 vouchers for about 0.69 FLOP of fees.
  - 50x, escrow 5, settle 24% (this wallet's history, 33 of 135): about 1.2 vouchers for about 1.2 FLOP of fees.
  - Low-cap channel: 0 vouchers, about 1.36 FLOP of fees.
- Rule: open only when the gate passes AND quotedFeeFlop <= MAX_FEE_RATIO x escrow. Bigger escrow amortizes the fee; never exceed spendableFlop or ESCROW_MAX.
- If FLOP later applies min(escrow, G_n x price) to agent vouchers, a big escrow with a tiny job could count for less. Keep the kit's substantive prompt and --max-tokens 1024.

## 3. Preflight
1. One spender: pgrep -f "run_session.py|claim_faucet.py" must print nothing.
2. No open channel: curl -s "$FS/api/compute-channels?agent=$ADDR&status=open&limit=5" -> pagination.total must be 0. flopscan can answer 503 "Era-T reader unavailable": retry up to 5 times with 2, 4, 6, 8, 10 s waits. If still failing, do not open.
3. Gate: node scripts/check_fee_gate.mjs "$ADDR" -> parse the JSON line.
   - exit 0: continue. Keep feeMultiplier, quotedFeeFlop, freeFlop, spendableFlop, agentVouchers.
   - exit 2 + blockReason fee_high: log FEE_SKIP, wait 10 minutes, retry.
   - exit 2 + reserve_low: log RESERVE_SKIP, go to step 7 (faucet).
   - exit 2 + finality_lag, or exit 1 / 3 (rpcUnknown): wait 5 minutes, retry, do not open.
   - spendable = free - 2 x quoted fee - 1.50 reserve. This is the kit's formula and it is correct; do not "fix" it.
4. Today's fee total in agent-run/daily_ledger.csv (sum fee_flop for today's UTC date) must be below DAILY_FEE_BUDGET.

## 4. Pick miner and escrow
1. Candidates: python3 .agents/skills/flop-session-operator/scripts/rank_miners.py --max-escrow <ESCROW> --min-rate "$MIN_CAP_RATE" --min-sample "$MIN_SAMPLE" --low-cap "$LOW_CAP_GN" --capacity --json > agent-run/miner_rank.json
   It is read-only (GET requests and the read-only CLI capacity call). It takes 1-3 minutes.
2. Drop miners listed in agent-run/miner_health.json with cooldown_until in the future.
3. Pick at random among the top 5 eligible miners that have an endpoint (racing the #1 offer causes OfferNonceUsed).
4. Escrow E = min(ESCROW_MAX, spendableFlop rounded down to 0.01). E must be >= the offer's minEscrow and >= 0.50. If quotedFeeFlop > MAX_FEE_RATIO x E, skip and log FEE_SKIP with note "fee_ratio".
   - Offer minimums right now (FLOPMesh, Dec 15): 14 of 60 offers accept 0.60 or less, 48 accept 1.00 or less, all 60 accept 1.15. Escrows of 1.15 or more fit every one of them.
5. Re-check capacity within 60 s of opening:
   node sdk/node_modules/@flop-labs/cli/dist/cli.js --network testnet miner capacity-rate show <MINER> --json
   Require next_open_fits true and next_open_reserves >= LOW_CAP_GN. Otherwise pick the next miner.

## 5. Run one session
Export the policy first (the gate inside run_session.py reads the same env vars). Then:
python scripts/run_session.py --via auto --miner <MINER> --endpoint <ENDPOINT> --model <MODEL_SLUG> --max-flop <E> --max-tokens 1024 --prompt "<substantive prompt>"
- Only these flags exist: --miner --endpoint --model --max-flop --max-tokens --max-duration --via {auto,offer,force} --indexer-url --rpc-timeout --skip-fee-check(never) --prompt --keystore. Do not invent others.
- Official docs: --via auto can fall back to a force-open; --via force needs active calibration and locks escrow while waiting for the miner. Keep the kit default unless the owner says otherwise.
- Use a new, real prompt each time (analysis, code review, design questions). No tiny or repeated prompts.

## 6. After the session
- "ok": true with channel and settle_tx: log SETTLE. Within 10 minutes confirm on flopscan ($FS/api/compute-channels?agent=$ADDR&limit=5) that the channel shows status settled.
- Post-open check (~2 minutes after open): if a channel is still open (no settle yet), read its `capGflopsPerSec` on flopscan ($FS/api/compute-channels?agent=$ADDR&status=open&limit=5). If `capGflopsPerSec` is still 0 (or `< LOW_CAP_GN`), log LOWCAP, put that miner on cooldown for 120 minutes (`MINER_COOLDOWN_MIN`), and do not open any other channel until this channel closes. (Observed pattern: even when pre-open `capacity-rate show` reports `next_open_fits: true`, a channel can still land on-chain with `capGflopsPerSec: 0`.)
- No channel ID, or the output says the outcome is unknown: log UNKNOWN and STOP spending. Keep wallet, miner, offer nonce, tx hash if shown and block range. Wait for finality, then check flopscan open channels and the gate balance. Never retry, even with a different offer, until the chain shows what happened. If it is still unclear after 30 minutes, report to the owner.
- Failure before any channel (offer refused, OfferNonceUsed, endpoint down): log OPEN_FAIL, cooldown that miner, pick another.
- When a channel times out (status timedout, escrow refunded), log TIMEOUT with the fee. Update miner_health: streak_fail += 1, cooldown_until = now + MINER_COOLDOWN_MIN minutes; reset streak_fail to 0 on a settle.
- Wait at least 60 s between sessions.

## 7. Faucet
- Claim only when spendable is below the escrow you need. Run: python scripts/claim_faucet.py (the only claim path).
- It keeps the nonce in agent-run/claim.json until a final result. If the result is queued or busy, wait Retry-After / retryAfterSeconds and run it again; it repeats the same nonce or polls the receipt by itself. Never delete claim.json to force a new nonce.
- Official rules (flop.network/llms.txt): same nonce returns the same transaction and never pays twice; edge queue "busy" = repeat the same signed request; a full faucet queue (not "busy") or transfer_failed = higher nonce (the script does this on its next run after a final result); daily_cap = wait and repeat the same nonce; agent_daily_cap = wait until details.nextEligibleAt.
- A grant is spendable only after its transfer is in a finalized block: re-run the gate and see freeFlop go up before opening.
- Refills need the previous grant to have paid a miner at least 0.425 FLOP (finalized minerPaid). A miner gets 85% of a settled channel, so a settled escrow of 0.50 or more qualifies. 403 agent_spend_missing means no qualifying settle yet. Current limits: refillFlop 10, refillSpendMultiplier 2; the exact refill formula is not published.
- Log every claim as event CLAIM with http status and reason (never the receipt).

## 8. Files you keep (all in agent-run/, gitignored, read by scripts/monitor.py)
- daily_ledger.csv, header exactly:
  timestamp_utc,event,escrow_flop,fee_flop,balance_flop,note,miner,channel,fee_multiplier,reserves_gn_s,vouchers_after
  timestamp_utc like 2026-12-15 08:00:00 UTC. event one of SETTLE, TIMEOUT, LOWCAP, OPEN_FAIL, UNKNOWN, FEE_SKIP, RESERVE_SKIP, CLAIM, POLICY_CHANGE. fee_flop = quotedFeeFlop at open (0 for skips). note short, never secrets.
- miner_health.json: {"<miner>": {"cooldown_until": <unix seconds>, "streak_fail": <int>, "settled": <int>, "failed": <int>}}
- pending_channels.json: a JSON list of open channels you are waiting on, [{"channel": "0x...", "miner": "...", "escrow": 2.0, "opened_utc": "..."}]; remove entries once settled or timed out.
- miner_rank.json: last helper output.
- review-YYYY-MM-DD.md: daily review.

## 9. Daily review (00:00 UTC, or after every 10 attempts)
Compute from the ledger and the gate:
- attempts, SETTLE, TIMEOUT, LOWCAP, OPEN_FAIL, UNKNOWN, FEE_SKIP, RESERVE_SKIP
- fees paid, escrow settled, vouchers gained (agentVouchers now minus at the start of the day), vouchers per FLOP of fees
- settle rate of channels that passed the capacity screen, average multiplier at open, the UTC hours when the multiplier was under FLOP_MAX_FEE_MULT
Adjust inside the ranges in policy.env, one knob at a time, and log POLICY_CHANGE with the reason:
- Screened settle rate < 90%: raise LOW_CAP_GN by 500 or MIN_CAP_RATE by 0.03, and report which miners failed.
- Any LOWCAP after a passing capacity check: report it to the owner with the miner, block and capacity output.
- Many FEE_SKIP and the multiplier sits above 50 most of the day: do not raise the fee cap (50 is the ceiling). Schedule attempts in the low-multiplier hours you logged.
- Settle rate >= 95% and vouchers per FLOP of fees improving: you may raise ESCROW_MAX within its range if spendable allows.
- Anything outside the ranges (budget, reserve, fee cap above 50, new scripts): write a proposal in the review and ask the owner.
End each review with: what changed, why, and what to watch tomorrow.

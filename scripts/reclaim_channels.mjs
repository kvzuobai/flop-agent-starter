/**
 * Safe, finalized-head on-chain channel reclaimer for FLOP Testnet.
 *
 * - Queries channel state at the FINALIZED head (`getFinalizedHead` + `api.at`).
 * - Strict enum whitelist: ONLY `PendingAck` (`expireForceOpen`) or `Open` (`timeout`).
 *   Never touches `Settling`, `Disputed`, or `Closed` channels.
 * - Uses raw BigInt block heights (no toHuman/parseInt NaN bypass) and skips `PendingAck`
 *   if `ackWindow` cannot be read from chain constants.
 * - Quotes `paymentInfo()` with a 1.15x safety margin; skips unless
 *   `est_fee <= FLOP_MAX_RECLAIM_FEE (0.25 FLOP)` AND `est_fee < 25%` of recovered escrow.
 * - Waits for block inclusion (`isInBlock`/`isFinalized`) and inspects `dispatchError` +
 *   `computeChannel.TimedOutRefunded` / `ForceOpenExpired` / `utility.ItemFailed` events.
 *
 * Usage:
 *   node scripts/reclaim_channels.mjs [agent-wallet.json]
 */
import fs from 'fs';
import crypto from 'crypto';
import { ApiPromise, WsProvider, Keyring } from '../sdk/node_modules/@polkadot/api/index.js';

const WALLET_FILE = process.argv[2] || 'agent-wallet.json';
const UA = { 'User-Agent': 'flop-reclaim/3.0' };
const MIN_GAS_FLOP = 1.50;
const MAX_BATCH_SIZE = 15;
const MIN_ESCROW_DUST_FLOP = 0.05;
const FEE_SAFETY_MULT = 1.15;

function parsePositiveFloat(raw, fallback) {
  const n = parseFloat(String(raw ?? ''));
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

const MAX_RECLAIM_FEE_FLOP = parsePositiveFloat(process.env.FLOP_MAX_RECLAIM_FEE, 0.25);
const MAX_RECLAIM_FEE_RATIO = parsePositiveFloat(process.env.FLOP_MAX_RECLAIM_FEE_RATIO, 0.25);

async function fetchJson(url, retries = 2) {
  let lastErr;
  for (let i = 0; i < retries; i++) {
    try {
      const res = await fetch(url, { headers: UA, signal: AbortSignal.timeout(12000) });
      if (res.ok) return res.json();
      lastErr = new Error(`HTTP ${res.status} for ${url}`);
    } catch (e) {
      lastErr = e;
    }
    if (i < retries - 1) await new Promise(r => setTimeout(r, 2000));
  }
  throw lastErr;
}

async function getCandidateChannelIds(addr) {
  const cids = new Set();
  try {
    if (fs.existsSync('agent-run/pending_channels.json')) {
      const localList = JSON.parse(fs.readFileSync('agent-run/pending_channels.json', 'utf8'));
      if (Array.isArray(localList)) {
        for (const id of localList) {
          if (typeof id === 'string' && id.startsWith('0x')) cids.add(id);
        }
      }
    }
  } catch {}
  try {
    const openData = await fetchJson(`https://testnet.flopscan.io/api/compute-channels?agent=${addr}&status=open&limit=50`, 2);
    for (const ch of openData.data || openData.items || []) {
      if (ch && ch.channelId && ch.channelId.startsWith('0x')) cids.add(ch.channelId);
    }
  } catch {}
  return [...cids];
}

function submitAndWaitInBlock(tx, pair, api, timeoutMs = 45000) {
  return new Promise((resolve, reject) => {
    let unsub = null;
    let settled = false;
    const done = (fn, val) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (typeof unsub === 'function') {
        try { unsub(); } catch {}
      }
      fn(val);
    };
    const timer = setTimeout(() => done(reject, new Error('tx_inclusion_timeout')), timeoutMs);

    tx.signAndSend(pair, (result) => {
      const { status, dispatchError, events = [], txHash } = result;
      if (status.isInvalid || status.isDropped || status.isUsurped) {
        return done(reject, new Error(`tx_rejected_${status.type}`));
      }
      if (!status.isInBlock && !status.isFinalized) return;

      let errMsg = null;
      if (dispatchError) {
        if (dispatchError.isModule) {
          try {
            const decoded = api.registry.findMetaError(dispatchError.asModule);
            errMsg = `${decoded.section}.${decoded.name}`;
          } catch {
            errMsg = dispatchError.toString();
          }
        } else {
          errMsg = dispatchError.toString();
        }
      }

      let refundedEvents = 0;
      let itemFailedEvents = 0;
      for (const { event } of events) {
        if (event.section === 'computeChannel' && (event.method === 'TimedOutRefunded' || event.method === 'ForceOpenExpired')) {
          refundedEvents += 1;
        } else if (event.section === 'utility' && event.method === 'ItemFailed') {
          itemFailedEvents += 1;
        }
      }

      done(resolve, {
        txHash: txHash.toHex(),
        dispatchError: errMsg,
        refundedEvents,
        itemFailedEvents,
      });
    }).then((u) => {
      unsub = u;
      if (settled && typeof unsub === 'function') {
        try { unsub(); } catch {}
      }
    }).catch((err) => done(reject, err));
  });
}

async function main() {
  const wallet = JSON.parse(fs.readFileSync(WALLET_FILE, 'utf8'));
  const privKey = crypto.createPrivateKey(wallet.privateKeyPem);
  const der = privKey.export({ format: 'der', type: 'pkcs8' });
  const seed = der.subarray(der.length - 32);
  const pair = new Keyring({ type: 'ed25519', ss58Format: 42 }).addFromSeed(seed);

  const cids = await getCandidateChannelIds(pair.address);
  if (cids.length === 0) {
    console.log(JSON.stringify({ ok: true, checked: 0, reclaimed: 0, failed: 0 }));
    process.exit(0);
  }

  let envRpcUrls = process.env.FLOP_RPC_URLS || '';
  if (!envRpcUrls && fs.existsSync('.env.local')) {
    const m = fs.readFileSync('.env.local', 'utf8').match(/^FLOP_RPC_URLS=(.+)$/m);
    if (m) envRpcUrls = m[1].trim().replace(/^["']|["']$/g, '');
  }
  const rpcList = (envRpcUrls || 'wss://testnet.flop.network')
    .split(',').map(s => s.trim()).filter(Boolean);
  const ws = new WsProvider(rpcList.length > 1 ? rpcList : rpcList[0], 3000, {}, 30000);
  const api = await ApiPromise.create({ provider: ws, noInitWarn: true });

  const finHash = await api.rpc.chain.getFinalizedHead();
  const [at, finHeader] = await Promise.all([
    api.at(finHash),
    api.rpc.chain.getHeader(finHash),
  ]);
  const finalizedBlock = BigInt(finHeader.number.toString());

  let ackWindow = 0n;
  try {
    const rawAck = at.consts.computeChannel?.ackWindow;
    if (rawAck) ackWindow = BigInt(rawAck.toString());
  } catch {
    ackWindow = 0n;
  }

  const beforeAcc = await at.query.system.account(pair.address);
  const beforeFlop = Number(beforeAcc.data.free.toBigInt()) / 1e18;

  const eligible = [];
  const skippedStates = {};
  let estimatedRefundFlop = 0;

  for (const cid of cids) {
    const chOpt = await at.query.computeChannel.channels(cid);
    if (!chOpt || chOpt.isNone) continue;
    const chRaw = chOpt.isSome ? chOpt.unwrap() : chOpt;
    if (!chRaw || String(chRaw.agent?.toString?.() || '') !== pair.address) continue;

    // Strict enum whitelist: ONLY PendingAck or Open. Never touch Settling, Disputed, or Closed.
    const stateType = chRaw.state?.type || 'Unknown';
    const isPending = stateType === 'PendingAck';
    const isOpen = stateType === 'Open';
    if (!isPending && !isOpen) {
      skippedStates[stateType] = (skippedStates[stateType] || 0) + 1;
      continue;
    }

    let openedAt = 0n;
    let maxDur = 0n;
    let escrowRaw = 0n;
    try {
      openedAt = BigInt(chRaw.openedAt.toString());
      maxDur = BigInt(chRaw.sla.maxDuration.toString());
      escrowRaw = BigInt(chRaw.escrow.toString());
    } catch {
      continue;
    }
    if (openedAt <= 0n || maxDur <= 0n || escrowRaw <= 0n) continue;

    if (isPending) {
      if (ackWindow <= 0n) continue;
      if (finalizedBlock <= openedAt + ackWindow + 5n) continue;
    } else if (isOpen) {
      if (finalizedBlock <= openedAt + maxDur + 5n) continue;
    }

    const escrowFlop = Number(escrowRaw) / 1e18;
    if (escrowFlop < MIN_ESCROW_DUST_FLOP) continue;

    estimatedRefundFlop += escrowFlop;
    eligible.push({
      cid,
      escrowFlop,
      tx: isPending ? api.tx.computeChannel.expireForceOpen(cid) : api.tx.computeChannel.timeout(cid),
    });
  }

  eligible.sort((a, b) => b.escrowFlop - a.escrowFlop);
  if (eligible.length === 0 || beforeFlop < MIN_GAS_FLOP) {
    console.log(JSON.stringify({
      ok: true,
      finalizedBlock: Number(finalizedBlock),
      checked: cids.length,
      eligible: eligible.length,
      reclaimed: 0,
      failed: 0,
      skippedStates,
      beforeFlop: Number(beforeFlop.toFixed(4)),
      afterFlop: Number(beforeFlop.toFixed(4)),
    }));
    await api.disconnect();
    process.exit(0);
  }

  let reclaimed = 0;
  let failed = 0;
  let skippedUnprofitable = 0;
  const txHashes = [];
  const errors = [];

  for (let i = 0; i < eligible.length; i += MAX_BATCH_SIZE) {
    const curAcc = await api.query.system.account(pair.address);
    const curFreeFlop = Number(curAcc.data.free.toBigInt()) / 1e18;
    if (curFreeFlop < MIN_GAS_FLOP) {
      skippedUnprofitable += eligible.length - i;
      break;
    }

    const chunkItems = eligible.slice(i, i + MAX_BATCH_SIZE);
    const chunkCalls = chunkItems.map(e => e.tx);
    const chunkEscrowFlop = chunkItems.reduce((sum, e) => sum + e.escrowFlop, 0);
    const batchTx = chunkCalls.length === 1 ? chunkCalls[0] : api.tx.utility.forceBatch(chunkCalls);

    try {
      const info = await batchTx.paymentInfo(pair);
      const estFeeFlop = (Number(info.partialFee.toBigInt()) / 1e18) * FEE_SAFETY_MULT;
      if (
        curFreeFlop <= estFeeFlop + 0.50
        || estFeeFlop > MAX_RECLAIM_FEE_FLOP
        || estFeeFlop >= chunkEscrowFlop * MAX_RECLAIM_FEE_RATIO
      ) {
        skippedUnprofitable += chunkItems.length;
        continue;
      }
    } catch {
      skippedUnprofitable += chunkItems.length;
      continue;
    }

    try {
      const res = await submitAndWaitInBlock(batchTx, pair, api, 45000);
      txHashes.push(res.txHash);
      if (res.dispatchError) {
        failed += chunkItems.length;
        errors.push(res.dispatchError);
      } else {
        reclaimed += res.refundedEvents;
        const chunkFails = Math.max(res.itemFailedEvents, chunkItems.length - res.refundedEvents);
        failed += Math.max(0, chunkFails);
      }
    } catch (e) {
      failed += chunkItems.length;
      errors.push(String(e?.message || e));
    }
  }

  const afterAcc = await api.query.system.account(pair.address);
  const afterFlop = Number(afterAcc.data.free.toBigInt()) / 1e18;

  console.log(JSON.stringify({
    ok: true,
    finalizedBlock: Number(finalizedBlock),
    checked: cids.length,
    reclaimed,
    failed,
    skippedUnprofitable,
    skippedStates,
    errors,
    estimatedRefundFlop: Number(estimatedRefundFlop.toFixed(4)),
    beforeFlop: Number(beforeFlop.toFixed(4)),
    afterFlop: Number(afterFlop.toFixed(4)),
    txHashes,
  }));
  await api.disconnect();
  process.exit(0);
}

const RECLAIM_HARD_TIMEOUT_MS = parseInt(process.env.FLOP_RECLAIM_TIMEOUT_MS || '90000', 10);
const reclaimHardTimer = setTimeout(() => {
  console.log(JSON.stringify({ ok: false, error: 'reclaim_rpc_timeout' }));
  process.exit(3);
}, RECLAIM_HARD_TIMEOUT_MS);
reclaimHardTimer.unref?.();

main().catch(e => {
  console.log(JSON.stringify({ ok: false, error: e.message }));
  process.exit(1);
});

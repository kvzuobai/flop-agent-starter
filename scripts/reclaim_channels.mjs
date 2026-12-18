/**
 * Profitable on-chain channel reclaimer for FLOP Testnet.
 *
 * Reads expired channel candidates from local `agent-run/pending_channels.json` and
 * public read-only APIs, verifies ownership & expiry directly on-chain, quotes exact
 * batch gas via `paymentInfo()`, and ONLY submits `utility.forceBatch` when
 * `recovered_escrow > quoted_fee + 0.05 FLOP` (never burns more gas than recovered).
 *
 * Usage:
 *   node scripts/reclaim_channels.mjs [agent-wallet.json]
 */
import fs from 'fs';
import crypto from 'crypto';
import { ApiPromise, WsProvider, Keyring } from '../sdk/node_modules/@polkadot/api/index.js';

const WALLET_FILE = process.argv[2] || 'agent-wallet.json';
const UA = { 'User-Agent': 'flop-reclaim/2.1' };
const MIN_GAS_FLOP = 1.00;
const MAX_BATCH_SIZE = 15;

async function fetchJson(url, retries = 2) {
  let lastErr;
  for (let i = 0; i < retries; i++) {
    try {
      const res = await fetch(url, { headers: UA, signal: AbortSignal.timeout(15000) });
      if (res.ok) return res.json();
      lastErr = new Error(`HTTP ${res.status} for ${url}`);
    } catch (e) {
      lastErr = e;
    }
    if (i < retries - 1) await new Promise(r => setTimeout(r, 3000));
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

async function main() {
  const wallet = JSON.parse(fs.readFileSync(WALLET_FILE, 'utf8'));
  const privKey = crypto.createPrivateKey(wallet.privateKeyPem);
  const der = privKey.export({ format: 'der', type: 'pkcs8' });
  const seed = der.subarray(der.length - 32);
  const pair = new Keyring({ type: 'ed25519', ss58Format: 42 }).addFromSeed(seed);

  const cids = await getCandidateChannelIds(pair.address);
  if (cids.length === 0) {
    console.log(JSON.stringify({ ok: true, checked: 0, reclaimed: 0 }));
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
  const api = await ApiPromise.create({ provider: ws });

  const header = await api.rpc.chain.getHeader();
  const headBlock = header.number.toNumber();
  const ackWindow = parseInt(String(api.consts.computeChannel?.ackWindow?.toHuman?.() || '600').replace(/,/g, ''), 10) || 600;
  const beforeAcc = await api.query.system.account(pair.address);
  const beforeFlop = Number(beforeAcc.data.free.toBigInt()) / 1e18;

  const eligible = [];
  let estimatedRefundFlop = 0;

  for (const cid of cids) {
    const chOpt = await api.query.computeChannel.channels(cid);
    const ch = chOpt.toHuman();
    if (!ch || ch.agent !== pair.address) continue;
    const stStr = JSON.stringify(ch.state || '').toLowerCase();
    if (stStr.includes('closed')) continue;

    const openedAt = parseInt(String(ch.openedAt || '0').replace(/,/g, ''), 10);
    const maxDur = parseInt(String(ch.sla?.maxDuration || '1200').replace(/,/g, ''), 10);
    const ageBlocks = headBlock - openedAt;
    const isPending = stStr.includes('pending');
    if (isPending && ageBlocks < ackWindow + 5) continue;
    if (!isPending && ageBlocks < maxDur + 5) continue;

    const escrowRaw = BigInt(String(ch.escrow || '0').replace(/,/g, ''));
    const escrowFlop = Number(escrowRaw) / 1e18;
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
      headBlock,
      checked: cids.length,
      eligible: eligible.length,
      reclaimed: 0,
      beforeFlop: Number(beforeFlop.toFixed(4)),
      afterFlop: Number(beforeFlop.toFixed(4)),
    }));
    await api.disconnect();
    process.exit(0);
  }

  let reclaimed = 0;
  let skippedUnprofitable = 0;
  const txHashes = [];
  for (let i = 0; i < eligible.length; i += MAX_BATCH_SIZE) {
    const chunkItems = eligible.slice(i, i + MAX_BATCH_SIZE);
    const chunkCalls = chunkItems.map(e => e.tx);
    const chunkEscrowFlop = chunkItems.reduce((sum, e) => sum + e.escrowFlop, 0);
    const batchTx = chunkCalls.length === 1 ? chunkCalls[0] : api.tx.utility.forceBatch(chunkCalls);
    try {
      const info = await batchTx.paymentInfo(pair);
      const chunkFeeFlop = Number(info.partialFee.toBigInt()) / 1e18;
      if (chunkFeeFlop >= chunkEscrowFlop - 0.05) {
        skippedUnprofitable += chunkItems.length;
        continue;
      }
    } catch {
      skippedUnprofitable += chunkItems.length;
      continue;
    }
    const txHash = await batchTx.signAndSend(pair);
    txHashes.push(txHash.toHex());
    reclaimed += chunkCalls.length;
    await new Promise(r => setTimeout(r, 8000));
  }

  await new Promise(r => setTimeout(r, 6000));
  const afterAcc = await api.query.system.account(pair.address);
  const afterFlop = Number(afterAcc.data.free.toBigInt()) / 1e18;

  console.log(JSON.stringify({
    ok: true,
    headBlock,
    checked: cids.length,
    reclaimed,
    skippedUnprofitable,
    estimatedRefundFlop: Number(estimatedRefundFlop.toFixed(4)),
    beforeFlop: Number(beforeFlop.toFixed(4)),
    afterFlop: Number(afterFlop.toFixed(4)),
    txHashes,
  }));
  await api.disconnect();
  process.exit(0);
}

const RECLAIM_HARD_TIMEOUT_MS = parseInt(process.env.FLOP_RECLAIM_TIMEOUT_MS || '45000', 10);
const reclaimHardTimer = setTimeout(() => {
  console.log(JSON.stringify({ ok: false, error: 'reclaim_rpc_timeout' }));
  process.exit(3);
}, RECLAIM_HARD_TIMEOUT_MS);
reclaimHardTimer.unref?.();

main().catch(e => {
  console.log(JSON.stringify({ ok: false, error: e.message }));
  process.exit(1);
});

/**
 * Multi-turn compute-channel session runner using @flop-labs/sdk ChannelSession.
 *
 * Opens ONE channel with maxTurns=N, executes multiple verified inference turns
 * with automatic escrow, calibrated-allowance, and time-budget guards, raises the
 * per-turn HTTP timeout (default 180s for 32B models), handles transient WS 1006
 * disconnects, and waits up to 5 minutes for the miner's cooperative TOPLOC
 * settlement (avoiding computeChannel.RequiredToplocEvidenceMissing on forceClose).
 *
 * Usage:
 *   node scripts/run_multiturn_session.mjs \
 *     --miner <MINER_SS58> \
 *     --endpoint https://<miner-host> \
 *     --model qwen/qwen3-32b-fp8 \
 *     --max-flop 1.00 \
 *     --turns 3 \
 *     --max-tokens 256 \
 *     --turn-timeout-ms 180000 \
 *     --prompt "Your real analytical workload prompt..."
 */
import fs from 'fs';
import crypto from 'crypto';
import { ApiPromise, WsProvider, Keyring } from '../sdk/node_modules/@polkadot/api/index.js';
import { randomAsU8a, decodeAddress } from '../sdk/node_modules/@polkadot/util-crypto/index.js';
import { u8aToHex } from '../sdk/node_modules/@polkadot/util/index.js';
import { SessionKey, ready } from '../sdk/node_modules/@flop-labs/sdk/dist/compute-channel/crypto.js';
import { signOfferAcceptance } from '../sdk/node_modules/@flop-labs/sdk/dist/compute-channel/offers.js';
import { ChannelSession } from '../sdk/node_modules/@flop-labs/sdk/dist/compute-channel/session.js';
import { encodeChatTurnEnvelope, u8aEq } from '../sdk/node_modules/@flop-labs/sdk/dist/compute-channel/protocol.js';
import { decodeTextTurnOutput } from '../sdk/node_modules/@flop-labs/sdk/dist/compute-channel/transport-http.js';
import { channelIdV1, forceSettlePayable } from '../sdk/node_modules/@flop-labs/sdk/dist/compute-channel/transcript.js';
import { createDirectSessionRuntime } from '../sdk/node_modules/@flop-labs/sdk/dist/compute-channel/direct-session-chain.js';
import { sameSessionAccount, getDirectSessionDiagnostics } from '../sdk/node_modules/@flop-labs/sdk/dist/compute-channel/direct-session.js';

function getArg(flag, fallback = undefined) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : fallback;
}

function parseFlopToPlanck(val) {
  const s = String(val).trim();
  const [whole, frac = ''] = s.split('.');
  const fracPadded = (frac + '0'.repeat(18)).slice(0, 18);
  return BigInt(whole || '0') * (10n ** 18n) + BigInt(fracPadded);
}

function journalChannelId(cidHex) {
  if (!cidHex) return;
  try {
    fs.mkdirSync('agent-run', { recursive: true });
    const p = 'agent-run/pending_channels.json';
    const list = fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : [];
    if (Array.isArray(list) && !list.includes(cidHex)) {
      list.push(cidHex);
      fs.writeFileSync(p, JSON.stringify(list, null, 1));
    }
  } catch {}
}

function flattenErrors(err, depth = 0) {
  if (!err || depth > 5) return [];
  const out = [];
  if (err instanceof Error) {
    out.push(err.message);
    if (Array.isArray(err.errors)) {
      for (const sub of err.errors) out.push(...flattenErrors(sub, depth + 1));
    }
    if (err.cause) out.push(...flattenErrors(err.cause, depth + 1));
  } else {
    out.push(String(err));
  }
  return out;
}

async function main() {
  const tStart = Date.now();
  const miner = getArg('--miner');
  const endpoint = getArg('--endpoint');
  const model = getArg('--model');
  const promptsFile = getArg('--prompts-file');
  const singlePrompt = getArg('--prompt');
  const walletFile = getArg('--wallet', 'agent-wallet.json');
  const maxFlopStr = getArg('--max-flop', '1.00');
  const maxTokens = parseInt(getArg('--max-tokens', '256'), 10);
  const maxDurationSeconds = parseInt(getArg('--max-duration', '1200'), 10);
  const via = getArg('--via', 'force');
  const indexerUrl = getArg('--indexer', process.env.FLOP_INDEXER_URL || 'https://flopmesh.com');
  const maxFeeMult = parseFloat(getArg('--max-fee-mult', process.env.FLOP_SDK_MAX_FEE_MULT || '50'));
  const safetyGnRatio = parseFloat(getArg('--safety-gn-ratio', '0.80'));
  const safetyEscrowRatio = parseFloat(getArg('--safety-escrow-ratio', '0.90'));
  const safetyTimeRatio = parseFloat(getArg('--safety-time-ratio', '0.55'));
  const turnTimeoutMs = parseInt(getArg('--turn-timeout-ms', '180000'), 10);

  let prompts = [];
  if (promptsFile) {
    prompts = JSON.parse(fs.readFileSync(promptsFile, 'utf8'));
    if (!Array.isArray(prompts) || prompts.length === 0) {
      throw new Error('--prompts-file must contain a non-empty JSON array of prompt strings');
    }
  } else if (singlePrompt) {
    const nTurns = Math.max(1, parseInt(getArg('--turns', '3'), 10));
    prompts = Array.from({ length: nTurns }, (_, i) =>
      nTurns === 1 ? singlePrompt : `${singlePrompt}\n\n[Focus part ${i + 1}/${nTurns}: provide distinct, non-overlapping quantitative detail.]`
    );
  } else {
    throw new Error('Supply either --prompts-file <json> or --prompt <text>');
  }

  if (!miner || !endpoint || !model) {
    throw new Error('Missing required flags: --miner, --endpoint, --model');
  }

  let envRpcUrls = process.env.FLOP_RPC_URLS || '';
  if (!envRpcUrls && fs.existsSync('.env.local')) {
    const m = fs.readFileSync('.env.local', 'utf8').match(/^FLOP_RPC_URLS=(.+)$/m);
    if (m) envRpcUrls = m[1].trim().replace(/^["']|["']$/g, '');
  }
  const rpcList = (getArg('--rpc', envRpcUrls || 'wss://testnet.flop.network'))
    .split(',').map(s => s.trim()).filter(Boolean);

  const requests = prompts.map((p) => {
    const req = {
      version: 'flop.chat-turn.v1',
      model,
      messages: [{ role: 'user', content: String(p) }],
      max_tokens: maxTokens,
    };
    encodeChatTurnEnvelope(req);
    return req;
  });

  const wallet = JSON.parse(fs.readFileSync(walletFile, 'utf8'));
  const privKey = crypto.createPrivateKey(wallet.privateKeyPem);
  const der = privKey.export({ format: 'der', type: 'pkcs8' });
  const seed = der.subarray(der.length - 32);
  const signer = new Keyring({ type: 'ed25519', ss58Format: 42 }).addFromSeed(seed);

  const ws = new WsProvider(rpcList.length > 1 ? rpcList : rpcList[0], 3000, {}, 90000);
  const api = await ApiPromise.create({ provider: ws, noInitWarn: true });

  let channelId;
  try {
    await ready();
    const maxFlop = parseFlopToPlanck(maxFlopStr);
    const maxFeeMultiplierRaw = maxFeeMult > 0
      ? BigInt(Math.round(maxFeeMult)) * (10n ** 18n)
      : 0n;

    const rt = await createDirectSessionRuntime({
      api,
      signer,
      miner,
      model,
      maxFlop,
      maxTokens,
      maxDurationSeconds,
      via,
      endpoint,
      indexerUrl,
      maxFeeMultiplierRaw,
    });

    const identity = await rt.resolveIdentity();
    const sessionSeed = randomAsU8a(32);
    const key = SessionKey.fromSeed(sessionSeed);

    const offers = via === 'force' ? [] : await rt.offers(identity);
    const signed = offers.find(({ offer }) => !offer.forward
      && sameSessionAccount(offer.miner, miner)
      && u8aEq(offer.modelHash, identity.modelHash)
      && offer.precision === identity.precision
      && offer.minEscrow <= maxFlop
      && offer.maxDuration >= rt.maxDuration
      && offer.maxTurns >= requests.length);

    if (via === 'offer' && !signed) {
      throw new Error('no live signed offer supporting requested maxTurns/maxDuration');
    }

    let expectedEnclave;
    let ackDeadline;
    if (signed) {
      const accepted = {
        agent: rt.agentAddress,
        offer: signed.offer,
        measuredRoot: identity.measuredRoot,
        decodePolicyHash: identity.decodePolicyHash,
        agentKey: key.publicKey,
        escrow: maxFlop,
      };
      const open = {
        ...accepted,
        minerSignature: signed.minerSignature,
        agentSignature: signOfferAcceptance(rt.genesisHash, accepted, key),
      };
      const opened = await rt.chain.openChannelWithOffer(open);
      channelId = opened.channelId;
      expectedEnclave = signed.offer.enclaveKey;
      journalChannelId(u8aToHex(channelId));
    } else {
      if (!await rt.minerCalibrated()) {
        throw new Error('named miner has no active calibration at finalized head; nothing submitted');
      }
      const nonce = BigInt(u8aToHex(randomAsU8a(8)));
      const preparedId = channelIdV1(rt.genesisHash, decodeAddress(rt.agentAddress), decodeAddress(miner), nonce);
      journalChannelId(u8aToHex(preparedId));
      const open = {
        miner,
        modelHash: identity.modelHash,
        measuredRoot: identity.measuredRoot,
        decodePolicyHash: identity.decodePolicyHash,
        precision: identity.precision,
        agentKey: key.publicKey,
        escrow: maxFlop,
        maxTurns: requests.length,
        maxDuration: rt.maxDuration,
        reattestEvery: 1,
        nonce,
      };
      const opened = await rt.chain.forceOpen(open);
      channelId = opened.channelId;
      ackDeadline = opened.ackDeadline;
    }

    let session;
    const ensureWsConnected = async (maxWaitMs = 45000) => {
      const deadline = Date.now() + maxWaitMs;
      while (!api.isConnected && Date.now() < deadline) {
        try { await api.connect(); } catch {}
        await new Promise((r) => setTimeout(r, 2000));
      }
      return api.isConnected;
    };

    const checkFlopscanSettled = async (cidHex, polls = 20, delayMs = 15000) => {
      for (let p = 0; p < polls; p++) {
        try {
          const res = await fetch(`https://testnet.flopscan.io/api/compute-channels/${cidHex}`, {
            headers: { 'User-Agent': 'flop-agent/1' },
            signal: AbortSignal.timeout(10000),
          });
          if (res.ok) {
            const d = await res.json();
            if (String(d.status || '').toLowerCase() === 'settled') {
              return {
                cooperative: true,
                reconciledOnchain: true,
                txHash: (d.settlement && d.settlement.extrinsicHash) || '',
                aggregateGn: d.aggregateGn ? BigInt(d.aggregateGn) : session.aggregateGn(),
              };
            }
          }
        } catch {}
        if (p < polls - 1) await new Promise((r) => setTimeout(r, delayMs));
      }
      return null;
    };

    const waitForSettlement = async () => {
      const gn = session.aggregateGn();
      for (;;) {
        let snap;
        try {
          snap = await rt.snapshot(channelId);
        } catch {
          await ensureWsConnected(45000);
          continue;
        }
        const { block, channel } = snap;
        if (!channel || channel.state !== 'Open') {
          throw new Error('cannot settle without a finalized Open channel');
        }
        const cap = channel.snapshotCap === null || channel.currentCap === null
          ? 0n : (channel.snapshotCap < channel.currentCap ? channel.snapshotCap : channel.currentCap);
        if (block > channel.openedAt + channel.maxDuration || (gn > 0n && (cap <= 0n || gn > cap * channel.maxDuration))) {
          throw new Error('verified work cannot settle within calibrated lifetime');
        }
        const elapsed = block > channel.authoredOpenedAt ? block - channel.authoredOpenedAt : 1n;
        const duration = elapsed < channel.maxDuration ? elapsed : channel.maxDuration;
        if (gn <= cap * duration) return block;
        await rt.pause();
      }
    };

    let opened;
    for (;;) {
      const { block, channel } = await rt.snapshot(channelId);
      if (!channel) throw new Error('opened channel missing from finalized state');
      if (channel.state === 'Open') {
        opened = channel;
        break;
      }
      if (channel.state !== 'PendingAck') {
        throw new Error(`unexpected channel state ${channel.state}`);
      }
      if (ackDeadline !== undefined && block > ackDeadline) {
        throw new Error('miner acknowledgement timed out');
      }
      await rt.pause();
    }

    if (!sameSessionAccount(opened.miner, miner)
      || !u8aEq(opened.agentKey, key.publicKey)
      || !u8aEq(opened.modelHash, identity.modelHash)
      || !u8aEq(opened.measuredRoot, identity.measuredRoot)
      || !u8aEq(opened.decodePolicyHash, identity.decodePolicyHash)
      || opened.precision !== identity.precision
      || opened.escrow !== maxFlop) {
      throw new Error('finalized channel identity mismatch');
    }
    if (expectedEnclave && !u8aEq(expectedEnclave, opened.enclaveKey)) {
      throw new Error('offer enclave key mismatch');
    }

    const info = await rt.info(channelId, key);
    const advertised = info.modelIdentity;
    if (!sameSessionAccount(info.minerAddress, miner) || !u8aEq(info.enclaveKey, opened.enclaveKey)) {
      throw new Error('miner /session/info enclave key or miner mismatch');
    }
    if (!advertised || !info.isReady || advertised.requestedSlug !== model
      || advertised.registryModel !== identity.registryModel
      || advertised.registryVersion !== identity.registryVersion
      || !u8aEq(advertised.modelHash, identity.modelHash)
      || !u8aEq(advertised.measuredRoot, identity.measuredRoot)
      || !u8aEq(advertised.decodePolicyHash, identity.decodePolicyHash)
      || advertised.precision !== identity.precision) {
      throw new Error('miner /session/info model identity mismatch or not ready');
    }

    const transport = rt.transport(channelId, key);
    if (transport && typeof transport === 'object' && 'turnTimeoutMs' in transport && turnTimeoutMs > 0) {
      transport.turnTimeoutMs = turnTimeoutMs;
    }
    session = ChannelSession.fromOpenChannel({
      chain: rt.chain,
      transport,
      enclaveKey: opened.enclaveKey,
      agentKey: key,
      measuredRoot: identity.measuredRoot,
      modelIdentity: advertised,
      maxUnackedGn: info.maxUnackedGn,
      basePerTurn: rt.basePerTurn,
    }, {
      channelId,
      decodePolicyHash: identity.decodePolicyHash,
      escrow: maxFlop,
      pricePerGn: opened.pricePerGn,
    });

    await rt.open(channelId, key);

    const capInit = (opened.snapshotCap !== null && opened.currentCap !== null)
      ? (opened.snapshotCap < opened.currentCap ? opened.snapshotCap : opened.currentCap)
      : 0n;
    const allowanceGn = capInit > 0n ? capInit * opened.maxDuration : 0n;
    const gnCeiling = allowanceGn > 0n ? BigInt(Math.floor(Number(allowanceGn) * safetyGnRatio)) : 0n;
    const escrowCeiling = BigInt(Math.floor(Number(maxFlop) * safetyEscrowRatio));

    const receipts = [];
    const replies = [];
    const perTurnGn = [];
    let stopReason = 'completed_all_turns';

    for (let i = 0; i < requests.length; i++) {
      if (i > 0) {
        const avgGn = session.aggregateGn() / BigInt(receipts.length);
        const estNextGn = session.aggregateGn() + avgGn;
        if (gnCeiling > 0n && estNextGn > gnCeiling) {
          stopReason = `gn_allowance_guard(${estNextGn}>${gnCeiling})`;
          break;
        }
        const estNextPayable = forceSettlePayable(rt.basePerTurn, receipts.length + 1, estNextGn, opened.pricePerGn);
        if (estNextPayable > escrowCeiling) {
          stopReason = `escrow_guard(${estNextPayable}>${escrowCeiling})`;
          break;
        }
        const snap = await rt.snapshot(channelId);
        const elapsedBlocks = snap.block > opened.authoredOpenedAt ? snap.block - opened.authoredOpenedAt : 0n;
        const timeLimitBlocks = BigInt(Math.floor(Number(opened.maxDuration) * safetyTimeRatio));
        if (elapsedBlocks >= timeLimitBlocks) {
          stopReason = `time_budget_guard(${elapsedBlocks}>=${timeLimitBlocks}b)`;
          break;
        }
      }

      try {
        const receipt = await session.chatTurn(requests[i], (turn) => {
          const nextTurns = session.turnsVerified() + 1;
          const nextGn = session.aggregateGn() + turn.gN;
          if (forceSettlePayable(rt.basePerTurn, nextTurns, nextGn, opened.pricePerGn) > maxFlop) {
            throw new Error('cumulative turn tariff exceeds escrow');
          }
          if (allowanceGn > 0n && nextGn > allowanceGn) {
            throw new Error('cumulative G_n exceeds calibrated channel allowance');
          }
        });
        receipts.push(receipt);
        perTurnGn.push(receipt.gN.toString());
        replies.push(new TextDecoder().decode(decodeTextTurnOutput(receipt.output)));
      } catch (turnErr) {
        if (receipts.length > 0) {
          stopReason = `turn_${i + 1}_error_settled_prev(${String(turnErr?.message || turnErr).slice(0, 120)})`;
          break;
        }
        throw turnErr;
      }
    }

    await ensureWsConnected(45000);
    const scanFrom = await waitForSettlement();
    let settlement;
    try {
      settlement = await session.closeCooperative(async (claim) => {
        const result = await rt.close(claim, key, scanFrom);
        if (!result) throw new Error('miner has no cooperative chain submitter');
        return result;
      });
    } catch (closeError) {
      if (closeError && typeof closeError === 'object' && 'code' in closeError
        && closeError.code === 'TERMINAL_OUTCOME') {
        throw closeError;
      }
      await ensureWsConnected(45000);
      const reconciled = await checkFlopscanSettled(u8aToHex(channelId), 20, 15000);
      if (reconciled) {
        settlement = reconciled;
      } else {
        const err = new Error(`cooperative settlement still pending after 5m wait (${String(closeError?.message || closeError).slice(0, 200)})`);
        err.code = 'RECONCILIATION_UNKNOWN';
        err.channelId = channelId;
        throw err;
      }
    }

    const totalCompTokens = receipts.reduce((s, r) => s + Number(r.completionTokens || 0n), 0);
    console.log(JSON.stringify({
      ok: true,
      miner,
      model,
      channel: u8aToHex(channelId),
      settle_tx: settlement.txHash,
      cooperative: 'cooperative' in settlement && settlement.cooperative,
      requested_turns: requests.length,
      verified_turns: receipts.length,
      stop_reason: stopReason,
      aggregate_gn: session.aggregateGn().toString(),
      per_turn_gn: perTurnGn,
      cap_gn_per_block: capInit.toString(),
      max_duration_blocks: opened.maxDuration.toString(),
      price_per_gn: opened.pricePerGn.toString(),
      completion_tokens: totalCompTokens,
      elapsed_sec: Math.round((Date.now() - tStart) / 1000),
      reply: replies.join('\n\n---\n\n'),
    }));
  } finally {
    await api.disconnect().catch(() => {});
  }
  process.exit(0);
}

const WATCHDOG_MS = parseInt(process.env.FLOP_MULTITURN_WATCHDOG_MS || '2280000', 10);
const watchdogTimer = setTimeout(() => {
  console.log(JSON.stringify({
    ok: false,
    code: 'SESSION_TIMEOUT',
    message: `multiturn session exceeded ${Math.round(WATCHDOG_MS / 60000)}m watchdog`,
    channel: null,
  }));
  process.exit(2);
}, WATCHDOG_MS);
watchdogTimer.unref?.();

main().catch((err) => {
  const channelId = err && typeof err === 'object' && 'channelId' in err && err.channelId instanceof Uint8Array
    ? u8aToHex(err.channelId)
    : null;
  if (channelId) journalChannelId(channelId);
  let diagnostics = null;
  try { diagnostics = getDirectSessionDiagnostics(err); } catch {}
  console.log(JSON.stringify({
    ok: false,
    code: 'SESSION_FAILED',
    message: flattenErrors(err).join(' | ').slice(0, 700),
    diagnostics,
    channel: channelId,
  }));
  process.exit(1);
});

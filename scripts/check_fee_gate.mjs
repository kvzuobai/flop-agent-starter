/**
 * Pre-flight on-chain fee, finality, voucher, and balance gate for FLOP Testnet.
 *
 * Queries live `transactionPayment.nextFeeMultiplier`, `system.account(address)`,
 * `assets.account(AGENT_VOUCHER_ASSET, address)`, finalized head freshness, and
 * `paymentInfo` directly on wss://testnet.flop.network.
 *
 * Read-only: accepts either a keystore JSON file path OR a public SS58 address.
 *
 * Usage:
 *   node scripts/check_fee_gate.mjs [agent-keystore.json | <SS58_ADDRESS>]
 *
 * Optional env vars:
 *   FLOP_MAX_TX_FEE=0.10          Maximum quoted tx fee in FLOP (default: 0.10)
 *   FLOP_MAX_FEE_MULT=5.0         Maximum allowed nextFeeMultiplier (default: 5.0)
 *   FLOP_MIN_RESERVE=1.50         Minimum free gas reserve in FLOP (default: 1.50)
 *   FLOP_MAX_FINALITY_LAG=20      Maximum allowed head - finalized lag in blocks (default: 20)
 *   FLOP_MAX_FINALITY_AGE_SEC=45  Maximum allowed finalized block age in seconds (default: 45)
 */
import fs from 'fs';
import { ApiPromise, WsProvider } from '../sdk/node_modules/@polkadot/api/index.js';

const MAX_TX_FEE = parseFloat(process.env.FLOP_MAX_TX_FEE || '0.10');
const MAX_MULT = parseFloat(process.env.FLOP_MAX_FEE_MULT || '5.0');
const MIN_RESERVE = parseFloat(process.env.FLOP_MIN_RESERVE || '1.50');
const MIN_ESCROW = parseFloat(process.env.FLOP_MIN_ESCROW || '0.75');
const MAX_FINALITY_LAG = parseInt(process.env.FLOP_MAX_FINALITY_LAG || '20', 10);
const MAX_FINALITY_AGE_SEC = parseInt(process.env.FLOP_MAX_FINALITY_AGE_SEC || '45', 10);
const AGENT_VOUCHER_ASSET = '0x9eeb574d95c5fec6786b691f65a4b78ca519c5241883113a15418f44f7f076ee';
const TARGET = process.argv[2] || 'agent-keystore.json';

function resolveAddress(target) {
  if (/^5[1-9A-HJ-NP-Za-km-z]{45,48}$/.test(target)) {
    return target;
  }
  if (!fs.existsSync(target)) {
    throw new Error(`${target} not found (pass a keystore path or a public SS58 address)`);
  }
  const parsed = JSON.parse(fs.readFileSync(target, 'utf8'));
  if (!parsed.address) {
    throw new Error(`No "address" field found in ${target}`);
  }
  return parsed.address;
}

async function main() {
  const addr = resolveAddress(TARGET);
  const ws = new WsProvider('wss://testnet.flop.network', 3000, {}, 25000);
  const api = await ApiPromise.create({ provider: ws, noInitWarn: true });

  const [header, finHash] = await Promise.all([
    api.rpc.chain.getHeader(),
    api.rpc.chain.getFinalizedHead(),
  ]);
  const headBlock = header.number.toNumber();

  let finalizedBlock = null;
  let finalityLagBlocks = null;
  let finalizedAgeSec = null;
  try {
    const finHeader = await api.rpc.chain.getHeader(finHash);
    finalizedBlock = finHeader.number.toNumber();
    finalityLagBlocks = Math.max(0, headBlock - finalizedBlock);
    const finAt = await api.at(finHash);
    const finTsRaw = await finAt.query.timestamp.now();
    const finTs = Number(finTsRaw.toString());
    if (finTs > 0) {
      finalizedAgeSec = Math.round((Date.now() - finTs) / 1000);
    }
  } catch {
    // Keep nulls if finalized head read fails
  }

  const [acc, vAcc] = await Promise.all([
    api.query.system.account(addr),
    api.query.assets.account(AGENT_VOUCHER_ASSET, addr).catch(() => null),
  ]);
  const freeFlop = Number(acc.data.free.toBigInt()) / 1e18;
  const reservedFlop = Number(acc.data.reserved.toBigInt()) / 1e18;
  const nonce = acc.nonce.toNumber();
  const agentVouchers = (vAcc && vAcc.isSome)
    ? Number(vAcc.unwrap().balance.toBigInt()) / 1e18
    : 0;

  let feeMultiplier = null;
  try {
    const multRaw = await api.query.transactionPayment.nextFeeMultiplier();
    feeMultiplier = Number(multRaw.toBigInt()) / 1e18;
  } catch {
    feeMultiplier = null;
  }

  const dummyCid = '0x' + '00'.repeat(32);
  let quotedFeeFlop = null;
  try {
    const info = await api.tx.computeChannel.timeout(dummyCid).paymentInfo(addr);
    quotedFeeFlop = Number(info.partialFee.toBigInt()) / 1e18;
  } catch {
    quotedFeeFlop = null;
  }

  const openFeeFlop = quotedFeeFlop ?? 0.05;
  const timeoutFeeFlop = quotedFeeFlop ?? 0.05;
  const spendableFlop = Math.max(0, freeFlop - openFeeFlop - timeoutFeeFlop - MIN_RESERVE);

  const multOk = feeMultiplier === null || feeMultiplier <= MAX_MULT;
  const feeOk = quotedFeeFlop === null || quotedFeeFlop <= MAX_TX_FEE;
  const reserveOk = spendableFlop >= MIN_ESCROW;
  const lagOk = finalityLagBlocks === null || finalityLagBlocks <= MAX_FINALITY_LAG;
  const ageOk = finalizedAgeSec === null || finalizedAgeSec <= MAX_FINALITY_AGE_SEC;
  const finalityOk = lagOk && ageOk;
  const safeToOpen = finalityOk && multOk && feeOk && reserveOk;
  const blockReason = !finalityOk
    ? 'finality_lag'
    : (!multOk || !feeOk ? 'fee_high' : (!reserveOk ? 'reserve_low' : null));

  console.log(JSON.stringify({
    ok: true,
    address: addr,
    headBlock,
    finalizedBlock,
    finalityLagBlocks,
    finalizedAgeSec,
    finalityOk,
    nonce,
    freeFlop: Number(freeFlop.toFixed(4)),
    reservedFlop: Number(reservedFlop.toFixed(4)),
    spendableFlop: Number(spendableFlop.toFixed(4)),
    agentVouchers: Number(agentVouchers.toFixed(4)),
    feeMultiplier: feeMultiplier !== null ? Number(feeMultiplier.toFixed(4)) : null,
    quotedFeeFlop: quotedFeeFlop !== null ? Number(quotedFeeFlop.toFixed(4)) : null,
    limits: {
      maxTxFee: MAX_TX_FEE,
      maxMultiplier: MAX_MULT,
      minReserve: MIN_RESERVE,
      minEscrow: MIN_ESCROW,
    },
    blockReason,
    safeToOpen,
  }));

  await api.disconnect();
  process.exit(safeToOpen ? 0 : 2);
}

const HARD_TIMEOUT_MS = parseInt(process.env.FLOP_FEE_CHECK_TIMEOUT_MS || '30000', 10);
const hardTimer = setTimeout(() => {
  console.log(JSON.stringify({ ok: false, safeToOpen: false, rpcUnknown: true, error: 'rpc_timeout' }));
  process.exit(3);
}, HARD_TIMEOUT_MS);
hardTimer.unref?.();

main().catch(err => {
  console.log(JSON.stringify({ ok: false, safeToOpen: false, rpcUnknown: true, error: String(err) }));
  process.exit(1);
});

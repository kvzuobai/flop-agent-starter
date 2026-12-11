/**
 * Pre-flight on-chain fee and balance gate for FLOP Testnet.
 *
 * Queries live `transactionPayment.nextFeeMultiplier`, `system.account(address)`,
 * and `paymentInfo` directly on wss://testnet.flop.network before opening a channel
 * so agents avoid burning test FLOP during temporary network fee spikes.
 *
 * Usage:
 *   node scripts/check_fee_gate.mjs
 *
 * Optional env vars:
 *   FLOP_MAX_TX_FEE=0.35      Maximum quoted tx fee in FLOP (default: 0.35)
 *   FLOP_MAX_FEE_MULT=5.0     Maximum allowed nextFeeMultiplier (default: 5.0)
 *   FLOP_MIN_RESERVE=1.50     Minimum free gas reserve in FLOP (default: 1.50)
 */
import fs from 'fs';
import { ApiPromise, WsProvider } from '../sdk/node_modules/@polkadot/api/index.js';

const MAX_TX_FEE = parseFloat(process.env.FLOP_MAX_TX_FEE || '0.35');
const MAX_MULT = parseFloat(process.env.FLOP_MAX_FEE_MULT || '5.0');
const MIN_RESERVE = parseFloat(process.env.FLOP_MIN_RESERVE || '1.50');
const KEYSTORE = process.argv[2] || 'agent-keystore.json';

async function main() {
  if (!fs.existsSync(KEYSTORE)) {
    console.log(JSON.stringify({ ok: false, safeToOpen: false, error: `${KEYSTORE} not found` }));
    process.exit(1);
  }
  const addr = JSON.parse(fs.readFileSync(KEYSTORE, 'utf8')).address;
  const ws = new WsProvider('wss://testnet.flop.network', 3000, {}, 25000);
  const api = await ApiPromise.create({ provider: ws });

  const header = await api.rpc.chain.getHeader();
  const headBlock = header.number.toNumber();
  const acc = await api.query.system.account(addr);
  const freeFlop = Number(acc.data.free.toBigInt()) / 1e18;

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

  const multOk = feeMultiplier === null || feeMultiplier <= MAX_MULT;
  const feeOk = quotedFeeFlop === null || quotedFeeFlop <= MAX_TX_FEE;
  const reserveOk = freeFlop >= MIN_RESERVE;
  const safeToOpen = multOk && feeOk && reserveOk;

  console.log(JSON.stringify({
    ok: true,
    headBlock,
    freeFlop: Number(freeFlop.toFixed(4)),
    feeMultiplier: feeMultiplier !== null ? Number(feeMultiplier.toFixed(4)) : null,
    quotedFeeFlop: quotedFeeFlop !== null ? Number(quotedFeeFlop.toFixed(4)) : null,
    limits: { maxTxFee: MAX_TX_FEE, maxMultiplier: MAX_MULT, minReserve: MIN_RESERVE },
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

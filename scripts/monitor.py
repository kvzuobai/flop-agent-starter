#!/usr/bin/env python3
"""Personal Terminal Dashboard (TUI) for a FLOP Testnet Agent.

Read-only observability monitor using Python 3.10+ standard library only.
Needs NO private key, NO password, and sends NO on-chain transaction.

Reads live data directly from primary public sources (so it stays accurate even
when FLOPScan returns 503 Era-T reader unavailable):
  1. Direct RPC via scripts/check_fee_gate.mjs (balance, vouchers, fee, finality)
  2. Public Faucet limits API (https://faucet.flop.network/limits)
  3. Public FLOPMesh offer indexer (https://flopmesh.com/api/session-offers)
  4. Optional FLOPScan vouchers mint count (best-effort, non-blocking)
  5. Optional local agent state files (claim.json, miner_health.json, daily_ledger.csv, pending_channels.json)

Usage:
  python scripts/monitor.py <YOUR_SS58_ADDRESS>
  python scripts/monitor.py --watch 15
  python scripts/monitor.py --address <YOUR_SS58_ADDRESS> --json
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

UA = {"User-Agent": "flop-agent-starter/0.5.0"}
FAUCET_LIMITS_URL = "https://faucet.flop.network/limits"
FLOPMESH_OFFERS_URL = "https://flopmesh.com/api/session-offers"
FLOPSCAN_BASE = "https://testnet.flopscan.io"


class Colors:
    def __init__(self, enabled=True):
        self.enabled = enabled

    def _c(self, code, text):
        if not self.enabled:
            return str(text)
        return f"\033[{code}m{text}\033[0m"

    def bold(self, t): return self._c("1", t)
    def dim(self, t): return self._c("2", t)
    def cyan(self, t): return self._c("36", t)
    def green(self, t): return self._c("32", t)
    def yellow(self, t): return self._c("33", t)
    def red(self, t): return self._c("31", t)
    def blue(self, t): return self._c("34", t)


def enable_windows_ansi():
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            pass


def first_json(text):
    for i, ch in enumerate(text or ""):
        if ch == "{":
            try:
                return json.JSONDecoder().raw_decode(text[i:])[0]
            except ValueError:
                continue
    return None


def http_get_json(url, timeout=10):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def resolve_address(cli_addr, keystore_path):
    if cli_addr:
        return cli_addr.strip()
    env_addr = os.environ.get("FLOP_AGENT_ADDRESS", "").strip()
    if env_addr:
        return env_addr
    for cand in [keystore_path, "agent-keystore.json"]:
        p = Path(cand)
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if d.get("address"):
                    return str(d["address"]).strip()
            except Exception:
                pass
    return None


def find_fee_gate_script(custom_path=None):
    candidates = []
    if custom_path:
        candidates.append(Path(custom_path))
    script_dir = Path(__file__).resolve().parent
    candidates.extend([
        script_dir / "check_fee_gate.mjs",
        Path("scripts/check_fee_gate.mjs"),
        Path("check_onchain_fee.mjs"),
    ])
    for p in candidates:
        if p.exists():
            return p
    return None


def fetch_rpc_gate(addr, gate_script):
    if not gate_script or not addr:
        return {"ok": False, "error": "fee_gate_script_or_address_missing"}
    try:
        # Pass SS58 address directly for read-only check_fee_gate.mjs
        cmd = ["node", str(gate_script), addr]
        r = subprocess.run(
            cmd, capture_output=True, text=True, timeout=35, encoding="utf-8", errors="replace"
        )
        data = first_json(r.stdout) or first_json(r.stderr)
        if data:
            return data
        return {"ok": False, "error": (r.stderr or r.stdout or "no_json_output")[:180]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def fetch_faucet_limits():
    try:
        d = http_get_json(FAUCET_LIMITS_URL, timeout=10)
        f = d.get("faucet") or {}
        ag = f.get("agent") or {}
        pools = ag.get("pools") or {}
        refill = pools.get("refill") or {}
        q = ag.get("queue") or {}
        return {
            "ok": True,
            "status": f.get("status", "unknown"),
            "funded": bool(f.get("funded")),
            "balanceFlop": f.get("balanceFlop", "0"),
            "minBalanceFlop": f.get("minBalanceFlop", "0"),
            "refillLimitFlop": refill.get("limitFlop", "0"),
            "refillRemainingFlop": refill.get("remainingFlop", "0"),
            "refillMultiplier": ag.get("refillSpendMultiplier"),
            "rolling24hCap": ag.get("rolling24HourCapFlop"),
            "minRefillSpend": ag.get("minimumRefillSpendFlop"),
            "queueWaiting": q.get("waiting", 0),
            "queueCapacity": q.get("capacity", 0),
            "asOf": d.get("asOf"),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def fetch_offers():
    try:
        d = http_get_json(FLOPMESH_OFFERS_URL, timeout=15)
        rows = d.get("data") or []
        routable = [x for x in rows if x.get("routable") and x.get("capacity_fits")]
        models = {}
        min_escrow = None
        for item in routable:
            slug = item.get("model_slug") or "unknown"
            models[slug] = models.get(slug, 0) + 1
            off = item.get("offer") or {}
            me = int(off.get("minEscrow") or 0) / 1e18
            if min_escrow is None or me < min_escrow:
                min_escrow = me
        return {
            "ok": True,
            "total": len(rows),
            "routable": len(routable),
            "models": dict(sorted(models.items(), key=lambda kv: -kv[1])),
            "minEscrowFlop": round(min_escrow, 4) if min_escrow is not None else None,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def fetch_flopscan_vouchers(addr):
    if not addr:
        return {"ok": False, "error": "no_address"}
    try:
        d = http_get_json(f"{FLOPSCAN_BASE}/api/accounts/{addr}/vouchers?limit=10", timeout=8)
        mints = 0
        units = None
        for s in d.get("streams") or []:
            if s.get("source") == "Agent":
                mints = int(s.get("mints") or 0)
                units = int(s.get("totalUnits") or 0) / 1e18
        recent = d.get("recent") or []
        last_blk = recent[0].get("blockNumber") if recent else None
        last_units = (int(recent[0].get("units") or 0) / 1e18) if recent else None
        return {
            "ok": True,
            "mints": mints,
            "vouchers": round(units, 4) if units is not None else None,
            "lastMintBlock": last_blk,
            "lastMintUnits": round(last_units, 4) if last_units is not None else None,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def read_local_state(ledger_path=None):
    state = {
        "claim": None,
        "minerHealth": {"total": 0, "cooledDown": 0, "cooldownMiners": []},
        "pendingChannels": [],
        "ledger": {"path": None, "today": {"settle": 0, "feeSkip": 0, "fail": 0, "gasFlop": 0.0, "escrowFlop": 0.0}, "recent": []},
    }

    # 1. Local faucet claim state (never expose bearer receipt)
    claim_file = Path("agent-run/claim.json")
    if claim_file.exists():
        try:
            c = json.loads(claim_file.read_text(encoding="utf-8"))
            resp = c.get("resp") or {}
            state["claim"] = {
                "at": c.get("at"),
                "http": c.get("http"),
                "reason": resp.get("reason") or resp.get("status") or ("ok" if c.get("http") == 200 else "unknown"),
                "retryAfter": resp.get("retryAfterSeconds"),
                "hasReceipt": bool(c.get("receipt")),
            }
        except Exception:
            pass

    # 2. Local miner health
    mh_file = Path("agent-run/miner_health.json")
    if mh_file.exists():
        try:
            mh = json.loads(mh_file.read_text(encoding="utf-8"))
            now = time.time()
            cooled = []
            for m_addr, rec in mh.items():
                cu = float(rec.get("cooldown_until") or 0)
                if cu > now:
                    cooled.append({
                        "miner": m_addr,
                        "minsLeft": max(1, int((cu - now) // 60)),
                        "streakFail": int(rec.get("streak_fail") or 0),
                    })
            state["minerHealth"] = {
                "total": len(mh),
                "cooledDown": len(cooled),
                "cooldownMiners": sorted(cooled, key=lambda x: -x["minsLeft"])[:4],
            }
        except Exception:
            pass

    # 3. Pending tracked channels
    pc_file = Path("agent-run/pending_channels.json")
    if pc_file.exists():
        try:
            pc = json.loads(pc_file.read_text(encoding="utf-8"))
            if isinstance(pc, list):
                state["pendingChannels"] = pc
        except Exception:
            pass

    # 4. Daily ledger or spend_log CSV
    candidates = []
    if ledger_path:
        candidates.append(Path(ledger_path))
    candidates.extend([Path("agent-run/daily_ledger.csv"), Path("agent-tasks/out/spend_log.csv")])
    for lp in candidates:
        if not lp.exists():
            continue
        try:
            with lp.open("r", encoding="utf-8", errors="replace") as f:
                rows = list(csv.DictReader(f))
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            t_settle = t_skip = t_fail = 0
            t_gas = t_esc = 0.0
            recent = []
            for r in rows:
                ts = r.get("timestamp_utc") or r.get("timestamp") or ""
                ev = r.get("event") or ("SETTLE" if r.get("settle_tx") else "SESSION")
                esc = float(r.get("escrow_flop") or 0.0)
                fee = float(r.get("fee_flop") or 0.0)
                if ts.startswith(today_str):
                    if ev == "SETTLE":
                        t_settle += 1
                        t_esc += esc
                        t_gas += fee
                    elif ev == "FEE_SKIP":
                        t_skip += 1
                    elif ev in ("OPEN_FAIL", "TIMEOUT"):
                        t_fail += 1
                        t_gas += fee
                recent.append({
                    "ts": ts,
                    "event": ev,
                    "escrow": esc,
                    "fee": fee,
                    "balance": r.get("balance_flop") or "",
                    "note": (r.get("note") or r.get("model_or_miner") or "")[:64],
                })
            state["ledger"] = {
                "path": str(lp),
                "today": {
                    "settle": t_settle,
                    "feeSkip": t_skip,
                    "fail": t_fail,
                    "gasFlop": round(t_gas, 4),
                    "escrowFlop": round(t_esc, 4),
                },
                "recent": recent[-6:],
            }
            break
        except Exception:
            pass

    return state


def fetch_flopscan_fallback(addr):
    """Best-effort FLOPScan read-only fallback when local sdk/node_modules is not installed yet."""
    out = {"ok": False, "freeFlop": None, "headBlock": None}
    if not addr:
        return out
    try:
        a = http_get_json(f"{FLOPSCAN_BASE}/api/accounts/{addr}", timeout=8)
        if "balance" in a:
            out["freeFlop"] = round(int(a["balance"]) / 1e18, 4)
            out["ok"] = True
    except Exception:
        pass
    try:
        st = http_get_json(f"{FLOPSCAN_BASE}/api/stats", timeout=8)
        if st.get("latestBlockNumber"):
            out["headBlock"] = int(st["latestBlockNumber"])
            out["ok"] = True
    except Exception:
        pass
    return out


def collect_snapshot(addr, gate_script, ledger_path):
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_rpc = pool.submit(fetch_rpc_gate, addr, gate_script)
        f_faucet = pool.submit(fetch_faucet_limits)
        f_offers = pool.submit(fetch_offers)
        f_fs = pool.submit(fetch_flopscan_vouchers, addr)
        local = read_local_state(ledger_path)

        rpc = f_rpc.result()
        faucet = f_faucet.result()
        offers = f_offers.result()
        flopscan = f_fs.result()

    fs_fallback = fetch_flopscan_fallback(addr) if not rpc.get("ok") else {"ok": False}

    # Build risk alerts strictly from observed live data
    alerts = []
    if not rpc.get("ok"):
        alerts.append(("YELLOW", "Direct RPC gate unavailable (run ./setup.sh for live fee multiplier and finality lag)"))
    else:
        if not rpc.get("finalityOk", True):
            alerts.append(("RED", f"Finality lag high: {rpc.get('finalityLagBlocks')} blocks / {rpc.get('finalizedAgeSec')}s"))
        if not rpc.get("safeToOpen"):
            alerts.append(("YELLOW", f"Gate BLOCKED ({rpc.get('blockReason') or 'fee_high'}): fee={rpc.get('quotedFeeFlop')} FLOP ({rpc.get('feeMultiplier')}x)"))
        free_f = float(rpc.get("freeFlop") or 0.0)
        min_res = float((rpc.get("limits") or {}).get("minReserve") or 1.50)
        if free_f < min_res:
            alerts.append(("RED", f"Free balance ({free_f:.4f} FLOP) is below safety reserve ({min_res:.2f} FLOP)"))
    if faucet.get("ok") and not faucet.get("funded"):
        alerts.append(("YELLOW", f"Faucet hot wallet is {faucet.get('status')} ({faucet.get('balanceFlop')} / {faucet.get('minBalanceFlop')} FLOP)"))
    if local["pendingChannels"]:
        alerts.append(("YELLOW", f"{len(local['pendingChannels'])} tracked pending channel(s) awaiting timeout/reclaim"))
    if local["ledger"]["today"]["gasFlop"] >= 3.0:
        alerts.append(("RED", f"Today's logged gas spend reached {local['ledger']['today']['gasFlop']:.4f} FLOP"))

    return {
        "capturedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "address": addr,
        "rpc": rpc,
        "faucet": faucet,
        "offers": offers,
        "flopscan": flopscan,
        "flopscanFallback": fs_fallback,
        "local": local,
        "alerts": alerts,
    }


def fmt_addr(addr, full=False):
    if not addr:
        return "not configured"
    if full or len(addr) <= 18:
        return addr
    return f"{addr[:8]}...{addr[-6:]}"


def fmt_num(val):
    try:
        n = float(val)
        if n >= 1_000_000:
            return f"{n / 1_000_000:.2f}M"
        if n >= 1_000:
            return f"{n:,.0f}"
        return f"{n:.4f}"
    except Exception:
        return str(val)


def render_dashboard(snap, c, full_address=False, watch_sec=0):
    W = 96
    bar = "=" * W
    sub = "-" * W
    lines = []

    mode_tag = f"WATCH {watch_sec}s (Ctrl+C to quit)" if watch_sec else "SNAPSHOT"
    lines.append(c.cyan(bar))
    lines.append(
        f"  {c.bold('FLOP TESTNET PERSONAL MONITOR')}   "
        f"{c.dim(snap['capturedAtUtc'])}   {c.blue('[' + mode_tag + ']')}"
    )
    lines.append(c.cyan(bar))

    rpc = snap["rpc"]
    fs = snap["flopscan"]
    faucet = snap["faucet"]
    offers = snap["offers"]
    local = snap["local"]

    # 1. WALLET & VOUCHERS
    lines.append(c.bold("1. WALLET & AGENT VOUCHERS"))
    addr_disp = fmt_addr(snap["address"], full=full_address)
    fs_fb = snap.get("flopscanFallback") or {}
    if rpc.get("ok"):
        free_f = rpc.get("freeFlop", 0.0)
        res_f = rpc.get("reservedFlop", 0.0)
        spend_f = rpc.get("spendableFlop", rpc.get("estAvail", 0.0))
        v_rpc = rpc.get("agentVouchers")
        v_str = f"{v_rpc:.4f}" if v_rpc is not None else (f"{fs['vouchers']:.4f}" if fs.get("ok") and fs.get("vouchers") is not None else "n/a")
        mints_str = f" ({fs['mints']} mints)" if fs.get("ok") and fs.get("mints") else " (on-chain live)"
        nonce_str = str(rpc.get("nonce")) if rpc.get("nonce") is not None else "n/a"
        bal_col = c.green(f"{free_f:.4f} FLOP") if free_f >= 1.50 else c.red(f"{free_f:.4f} FLOP")
        lines.append(f"   Address   : {c.bold(addr_disp)}   Nonce: {nonce_str}")
        lines.append(f"   Balance   : {bal_col} free | {res_f:.4f} reserved | {spend_f:.4f} spendable")
        lines.append(f"   Vouchers  : {c.cyan(v_str)}{mints_str}")
    else:
        lines.append(f"   Address   : {c.bold(addr_disp)}   {c.dim('(FLOPScan fallback mode)')}")
        fb_bal = fs_fb.get("freeFlop")
        bal_s = f"{fb_bal:.4f} FLOP" if fb_bal is not None else "n/a"
        v_str = f"{fs['vouchers']:.4f} ({fs['mints']} mints)" if fs.get("ok") and fs.get("vouchers") is not None else "n/a"
        lines.append(f"   Balance   : {bal_s}")
        lines.append(f"   Vouchers  : {c.cyan(v_str)}")
    lines.append(c.dim(sub))

    # 2. CHAIN & FEE GATE
    lines.append(c.bold("2. CHAIN FINALITY & FEE GATE"))
    if rpc.get("ok"):
        head = rpc.get("headBlock")
        fin = rpc.get("finalizedBlock")
        lag = rpc.get("finalityLagBlocks")
        age = rpc.get("finalizedAgeSec")
        mult = rpc.get("feeMultiplier")
        fee = rpc.get("quotedFeeFlop")
        lim = rpc.get("limits") or {}
        max_fee = lim.get("maxTxFee", rpc.get("maxTxFeeFlop", 0.10))
        max_mult = lim.get("maxMultiplier", rpc.get("maxMultiplier", 5.0))
        safe = bool(rpc.get("safeToOpen"))
        badge = c.green("[SAFE TO OPEN]") if safe else c.red(f"[BLOCKED: {rpc.get('blockReason') or 'fee_high'}]")
        fin_str = f"#{fin:,} (lag {lag}b, {age}s)" if fin is not None else "n/a"
        fee_col = c.green(f"{fee:.4f} FLOP") if (fee is not None and fee <= max_fee) else c.yellow(f"{fee:.4f} FLOP" if fee is not None else "n/a")
        mult_col = c.green(f"{mult:.2f}x") if (mult is not None and mult <= max_mult) else c.yellow(f"{mult:.2f}x" if mult is not None else "n/a")
        lines.append(f"   Blocks    : Head #{head:,} | Finalized {fin_str}")
        lines.append(f"   Live Fee  : {fee_col} ({mult_col})   Gate <= {max_fee} FLOP / <= {max_mult}x")
        lines.append(f"   Verdict   : {badge}")
    else:
        hb = fs_fb.get("headBlock")
        if hb:
            lines.append(f"   Blocks    : Head #{hb:,} (via FLOPScan)")
        lines.append(f"   Verdict   : {c.yellow('[FALLBACK: run ./setup.sh for live RPC fee & finality gate]')}")
    lines.append(c.dim(sub))

    # 3. TESTNET FAUCET
    lines.append(c.bold("3. TESTNET FAUCET STATUS"))
    if faucet.get("ok"):
        fst = faucet["status"]
        fst_col = c.green(fst.upper()) if faucet["funded"] else c.red(fst.upper())
        rem = fmt_num(faucet["refillRemainingFlop"])
        lim_p = fmt_num(faucet["refillLimitFlop"])
        lines.append(
            f"   Service   : {fst_col} | Hot Wallet: {fmt_num(faucet['balanceFlop'])} FLOP "
            f"(floor {fmt_num(faucet['minBalanceFlop'])})"
        )
        lines.append(
            f"   Refill 24h: {rem} / {lim_p} FLOP left | "
            f"Scale {faucet['refillMultiplier']}x spend (cap {faucet['rolling24hCap']} FLOP, queue {faucet['queueWaiting']}/{faucet['queueCapacity']})"
        )
    else:
        lines.append(f"   Service   : {c.yellow('unavailable')} ({faucet.get('error', '')[:60]})")
    if local["claim"]:
        cl = local["claim"]
        rcpt = " | async receipt active" if cl["hasReceipt"] else ""
        lines.append(f"   Last Claim: HTTP {cl['http']} ({cl['reason']}) at {cl['at']}{rcpt}")
    lines.append(c.dim(sub))

    # 4. LIVE OFFERS & MINER HEALTH
    lines.append(c.bold("4. LIVE STANDING OFFERS & MINER HEALTH"))
    if offers.get("ok"):
        top_models = ", ".join(f"{k} ({v})" for k, v in list(offers["models"].items())[:3]) or "none"
        lines.append(
            f"   FLOPMesh  : {c.green(str(offers['routable']))} routable / {offers['total']} total | "
            f"minEscrow >= {offers['minEscrowFlop']} FLOP"
        )
        lines.append(f"   Models    : {top_models}")
    else:
        lines.append(f"   FLOPMesh  : {c.yellow('unavailable')} ({offers.get('error', '')[:60]})")
    mh = local["minerHealth"]
    if mh["total"] > 0:
        cd_col = c.yellow(str(mh["cooledDown"])) if mh["cooledDown"] > 0 else c.green("0")
        lines.append(f"   Local Map : {mh['total']} tracked miners | {cd_col} in cooldown")
        for cm in mh["cooldownMiners"][:2]:
            lines.append(f"               cooldown {fmt_addr(cm['miner'])} ({cm['minsLeft']}m left, streak={cm['streakFail']})")
    lines.append(c.dim(sub))

    # 5. LOCAL LEDGER & ALERTS
    lines.append(c.bold("5. TODAY'S LEDGER & RISK ALERTS"))
    led = local["ledger"]
    if led["path"]:
        td = led["today"]
        lines.append(
            f"   Today UTC : {c.green(str(td['settle']) + ' settled')} | "
            f"{td['feeSkip']} fee-skips | {c.yellow(str(td['fail']) + ' fail/timeout')} | "
            f"Escrow {td['escrowFlop']:.2f} | Gas {td['gasFlop']:.4f} FLOP"
        )
        if led["recent"]:
            lines.append(c.dim("   Recent    : UTC Time            Event      Escrow     Fee      Bal   Note"))
            for row in led["recent"][-5:]:
                ev_str = f"{row['event']:<9}"
                if row["event"] == "SETTLE":
                    ev_str = c.green(ev_str)
                elif row["event"] in ("OPEN_FAIL", "TIMEOUT"):
                    ev_str = c.red(ev_str)
                else:
                    ev_str = c.dim(ev_str)
                bal_s = f"{float(row['balance']):6.2f}" if row["balance"] else "     -"
                lines.append(
                    f"               {row['ts']:<19} {ev_str} {row['escrow']:6.2f}  {row['fee']:6.4f}  {bal_s}  {row['note'][:42]}"
                )
    else:
        lines.append(c.dim("   Ledger    : No local ledger found (expected agent-run/daily_ledger.csv)"))

    if snap["alerts"]:
        lines.append("")
        lines.append(c.bold("   ALERTS:"))
        for sev, msg in snap["alerts"]:
            tag = c.red("[!]") if sev == "RED" else c.yellow("[*]")
            lines.append(f"   {tag} {msg}")
    else:
        lines.append(f"   {c.green('[OK]')} All checks healthy.")

    lines.append(c.cyan(bar))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Read-only Personal Terminal Dashboard for a FLOP Testnet Agent.")
    ap.add_argument("address_pos", nargs="?", default=None, help="Public agent SS58 address (starts with 5)")
    ap.add_argument("--address", default=None, help="Public agent SS58 address (alternative to positional arg)")
    ap.add_argument("--keystore", default="agent-keystore.json", help="Optional keystore JSON to read public address from")
    ap.add_argument("--rpc-gate", default=None, help="Path to check_fee_gate.mjs")
    ap.add_argument("--ledger", default=None, help="Optional CSV ledger path (daily_ledger.csv or spend_log.csv)")
    ap.add_argument("--watch", nargs="?", const=15, type=int, default=0, help="Refresh continuously every N seconds (default: 15)")
    ap.add_argument("--json", action="store_true", help="Output a single JSON snapshot and exit")
    ap.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    ap.add_argument("--full-address", action="store_true", help="Display full SS58 address instead of shortened form")
    args = ap.parse_args()

    addr = resolve_address(args.address or args.address_pos, args.keystore)
    if not addr:
        sys.exit("No agent address provided. Pass <SS58_ADDRESS>, set FLOP_AGENT_ADDRESS, or place agent-keystore.json in cwd.")

    gate_script = find_fee_gate_script(args.rpc_gate)
    enable_windows_ansi()
    use_color = (not args.no_color) and (not args.json) and sys.stdout.isatty()
    c = Colors(enabled=use_color)

    if args.json or not args.watch:
        snap = collect_snapshot(addr, gate_script, args.ledger)
        if args.json:
            print(json.dumps(snap, indent=2))
        else:
            print(render_dashboard(snap, c, full_address=args.full_address, watch_sec=0))
        return

    interval = max(5, int(args.watch))
    try:
        while True:
            snap = collect_snapshot(addr, gate_script, args.ledger)
            if sys.stdout.isatty():
                sys.stdout.write("\033[2J\033[H")
            print(render_dashboard(snap, c, full_address=args.full_address, watch_sec=interval), flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nMonitor stopped.")


if __name__ == "__main__":
    main()

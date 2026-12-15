#!/usr/bin/env python3
"""Rank FLOP Testnet miners for the next paid session. READ-ONLY.

What it does
  1. Reads candidate offers from FLOPMesh (https://flopmesh.com/api/session-offers): miner,
     endpoint, model, minEscrow, free slots.
  2. Adds the official mailbox reliability counters when the miner is listed there
     (https://mailbox.testnet.flop.network/api/session-offers, onChainFacts.reliability).
  3. Counts each miner's channels from testnet.flopscan.io opened in the last --hours that already
     closed: settled vs timedout, plus how many of them reserved < --low-cap G_n/s
     (channel field capGflopsPerSec). capRate = settle rate of the channels that reserved at least
     --low-cap. Observation, not a documented rule: on Dec 15 2026, 0 of 29,809 recent closed
     channels below 1000 G_n/s settled across 63 miners, vs 98.8% of the rest.
  4. Optional --capacity: for the top candidates, runs the official CLI read-only command
       node sdk/node_modules/@flop-labs/cli/dist/cli.js --network testnet miner capacity-rate show <MINER> --json
     (an explicit address uses a read-only client: no keystore, no password, no signing).

It never reads a key, keystore, password or .env file, never signs and never sends a transaction.
Only HTTP GET requests (and the optional read-only CLI call above). Python 3.10+ stdlib only.

Usage (run from the repo root)
  python3 .agents/skills/flop-session-operator/scripts/rank_miners.py
  python3 .agents/skills/flop-session-operator/scripts/rank_miners.py --max-escrow 1.2 --capacity
  python3 .agents/skills/flop-session-operator/scripts/rank_miners.py --miners 5Giy...,5HTo... --json
"""
import argparse
import json
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

UA = {"User-Agent": "flop-agent-starter-rank-miners/0.1 (read-only)"}
FLOPSCAN = "https://testnet.flopscan.io"
FLOPMESH_OFFERS = "https://flopmesh.com/api/session-offers"
MAILBOX_OFFERS = "https://mailbox.testnet.flop.network/api/session-offers"
CLI = Path("sdk/node_modules/@flop-labs/cli/dist/cli.js")


def get_json(url, tries=5, timeout=30):
    """GET with retry on 429/5xx (flopscan can answer 503 in bursts)."""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code not in (429, 500, 502, 503, 504):
                break
        except Exception as e:  # timeout, DNS, bad JSON
            last = repr(e)
        time.sleep(min(20, 2 * (i + 1)))
    raise RuntimeError(f"{url} failed: {last}")


def load_offers():
    out = {}
    try:
        rows = get_json(FLOPMESH_OFFERS).get("data") or []
    except RuntimeError as e:
        print(f"warn: FLOPMesh offers unavailable: {e}", file=sys.stderr)
        rows = []
    for x in rows:
        off = x.get("offer") or {}
        m = off.get("miner")
        if not m:
            continue
        out[m] = {
            "miner": m,
            "endpoint": x.get("endpoint"),
            "model": x.get("model_slug"),
            "minEscrow": int(off.get("minEscrow") or 0) / 1e18,
            "maxDuration": int(off.get("maxDuration") or 0),
            "routable": bool(x.get("routable")) and bool(x.get("capacity_fits")),
            "freeSlots": x.get("capacity_free_slots"),
        }
    return out


def load_mailbox():
    rel = {}
    try:
        rows = get_json(MAILBOX_OFFERS).get("data") or []
    except RuntimeError as e:
        print(f"warn: mailbox offers unavailable: {e}", file=sys.stderr)
        return rel
    for x in rows:
        facts = x.get("onChainFacts") or {}
        r = facts.get("reliability") or {}
        m = (x.get("offer") or {}).get("miner")
        if m and r:
            rel[m] = {
                "settledCount": r.get("settledCount"),
                "timeoutCount": r.get("timeoutCount"),
                "offerOpenFailedCount": r.get("offerOpenFailedCount"),
                "active": facts.get("active"),
                "blacklisted": facts.get("blacklisted"),
            }
    return rel


def window_stats(miner, cutoff_ms, low_cap, max_pages):
    """Closed channels opened since cutoff. If a status hits --max-pages before the cutoff, both
    statuses are trimmed to the same shorter window so the rate is not biased."""
    seen = {"settled": [], "timedout": []}
    floor = cutoff_ms
    error = None
    for status in seen:
        reached = False
        oldest = None
        for page in range(max_pages):
            url = f"{FLOPSCAN}/api/compute-channels?miner={miner}&status={status}&limit=100&offset={page * 100}"
            try:
                d = get_json(url)
            except RuntimeError as e:
                error = str(e)
                reached = True
                break
            rows = d.get("data") or []
            for c in rows:
                opened = int(c.get("openedAt") or 0)
                oldest = opened if oldest is None else min(oldest, opened)
                if opened >= cutoff_ms:
                    seen[status].append((opened, int(c.get("capGflopsPerSec") or 0)))
                else:
                    reached = True
            if reached or not (d.get("pagination") or {}).get("hasMore"):
                reached = True
                break
        if not reached and oldest is not None:
            floor = max(floor, oldest)
    res = {"settled": 0, "timedout": 0, "lowCap": 0, "lowCapSettled": 0, "caps": [], "error": error,
           "windowHours": round((time.time() * 1000 - floor) / 3.6e6, 1)}
    for status, items in seen.items():
        for opened, cap in items:
            if opened < floor:
                continue
            res[status] += 1
            res["caps"].append(cap)
            if cap < low_cap:
                res["lowCap"] += 1
                if status == "settled":
                    res["lowCapSettled"] += 1
    return res


def capacity(miner):
    if not CLI.exists():
        return {"error": "CLI not installed (run ./setup.sh once)"}
    cmd = ["node", str(CLI), "--network", "testnet", "miner", "capacity-rate", "show", miner, "--json"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        txt = p.stdout
        return json.loads(txt[txt.index("{"):]) if "{" in txt else {"error": (p.stderr or "no output")[:200]}
    except Exception as e:
        return {"error": repr(e)[:200]}


def main():
    ap = argparse.ArgumentParser(description="Rank FLOP Testnet miners by recent on-chain settle rate (read-only)")
    ap.add_argument("--hours", type=float, default=24.0, help="look-back window by channel open time (default 24)")
    ap.add_argument("--min-sample", type=int, default=20, help="min closed channels in window to be eligible (default 20)")
    ap.add_argument("--min-rate", type=float, default=0.90, help="min settle rate of channels that reserved >= --low-cap (default 0.90)")
    ap.add_argument("--max-low-share", type=float, default=0.50, help="skip miners where more than this share of recent channels reserved < --low-cap (default 0.50)")
    ap.add_argument("--low-cap", type=int, default=1000, help="G_n/s below which a channel reservation counts as low (default 1000)")
    ap.add_argument("--max-escrow", type=float, default=None, help="only offers whose minEscrow <= this FLOP amount")
    ap.add_argument("--miners", default="", help="comma-separated miner SS58 list to score instead of / in addition to FLOPMesh offers")
    ap.add_argument("--only-listed", action="store_true", help="score only --miners, skip FLOPMesh discovery")
    ap.add_argument("--max-pages", type=int, default=10, help="max flopscan pages (100 rows) per status per miner (default 10)")
    ap.add_argument("--capacity", action="store_true", help="also run the read-only CLI capacity check for the top candidates")
    ap.add_argument("--top", type=int, default=10, help="rows to print / capacity checks to run (default 10)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    a = ap.parse_args()

    offers = {} if a.only_listed else load_offers()
    for m in [s.strip() for s in a.miners.split(",") if s.strip()]:
        offers.setdefault(m, {"miner": m, "endpoint": None, "model": None, "minEscrow": None,
                              "maxDuration": None, "routable": None, "freeSlots": None})
    if a.max_escrow is not None:
        offers = {m: o for m, o in offers.items() if o["minEscrow"] is None or o["minEscrow"] <= a.max_escrow}
    if not offers:
        sys.exit("no candidate miners (offers unavailable or all filtered out)")

    mailbox = load_mailbox()
    cutoff = int((time.time() - a.hours * 3600) * 1000)
    with ThreadPoolExecutor(max_workers=4) as ex:
        stats = dict(zip(offers, ex.map(lambda m: window_stats(m, cutoff, a.low_cap, a.max_pages), offers)))

    rows = []
    for m, o in offers.items():
        s = stats[m]
        n = s["settled"] + s["timedout"]
        rate = s["settled"] / n if n else None
        n_ok = n - s["lowCap"]
        rate_ok = (s["settled"] - s["lowCapSettled"]) / n_ok if n_ok else None
        low_share = s["lowCap"] / n if n else None
        reasons = []
        if s["error"]:
            reasons.append("flopscan_error")
        if n_ok < a.min_sample:
            reasons.append(f"sample<{a.min_sample}")
        if rate_ok is not None and rate_ok < a.min_rate:
            reasons.append(f"capRate<{a.min_rate:.2f}")
        if low_share is not None and low_share > a.max_low_share:
            reasons.append(f"lowShare>{a.max_low_share:.2f}")
        mb = mailbox.get(m) or {}
        if mb.get("blacklisted") or mb.get("active") is False:
            reasons.append("inactive_or_blacklisted")
        if o.get("routable") is False:
            reasons.append("not_routable")
        rows.append({**o, "closed": n, "settled": s["settled"], "timedout": s["timedout"],
                     "settleRate": round(rate, 4) if rate is not None else None,
                     "capRate": round(rate_ok, 4) if rate_ok is not None else None,
                     "lowShare": round(low_share, 4) if low_share is not None else None,
                     "lowCapChannels": s["lowCap"], "lowCapSettled": s["lowCapSettled"],
                     "windowHours": s["windowHours"],
                     "medianCap": int(statistics.median(s["caps"])) if s["caps"] else None,
                     "mailbox": mb or None, "eligible": not reasons, "skipReasons": reasons})

    rows.sort(key=lambda r: (r["eligible"], r["capRate"] or 0, -(r["lowShare"] or 0), r["closed"]), reverse=True)
    if a.capacity:
        for r in [r for r in rows if r["eligible"]][: a.top]:
            c = capacity(r["miner"])
            r["capacity"] = {k: c.get(k) for k in ("next_open_fits", "next_open_reserves", "free_gn_per_sec",
                                                   "cap_gflops_per_sec", "reason", "block", "error") if k in c}
            fits = c.get("next_open_fits")
            reserves = int(c.get("next_open_reserves") or 0)
            if fits is False or (fits and reserves < a.low_cap):
                r["eligible"] = False
                r["skipReasons"].append("capacity_screen")
        rows.sort(key=lambda r: (r["eligible"], r["capRate"] or 0, -(r["lowShare"] or 0), r["closed"]), reverse=True)

    meta = {"generatedAtUtc": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), "hours": a.hours,
            "minSample": a.min_sample, "minRate": a.min_rate, "maxLowShare": a.max_low_share, "lowCap": a.low_cap, "maxEscrow": a.max_escrow,
            "candidates": len(rows), "eligible": sum(r["eligible"] for r in rows),
            "note": "window counts only channels already closed; in-flight channels are excluded"}
    if a.json:
        print(json.dumps({"meta": meta, "miners": rows[: max(a.top, 1)] if a.top else rows}, indent=2))
        return
    print(f"# {meta['generatedAtUtc']}  window {a.hours}h  eligible {meta['eligible']}/{meta['candidates']}  "
          f"(min sample {a.min_sample}, min capRate {a.min_rate:.0%}, low cap < {a.low_cap} G_n/s)")
    print("capRate = settle rate of channels that reserved >= low cap; rate = all closed channels")
    print(f"{'ok':<3} {'miner':<50} {'capRate':>7} {'rate':>6} {'set/n':>9} {'lowCap':>6} {'medCap':>7} {'minEsc':>6} {'win_h':>5}  endpoint / reasons")
    for r in rows[: a.top]:
        rate = f"{r['settleRate']:.1%}" if r["settleRate"] is not None else "n/a"
        crate = f"{r['capRate']:.1%}" if r["capRate"] is not None else "n/a"
        me = f"{r['minEscrow']:.2f}" if r["minEscrow"] is not None else "?"
        cap = r.get("capacity") or {}
        extra = f" cap:fits={cap.get('next_open_fits')} reserves={cap.get('next_open_reserves')}" if cap else ""
        why = "" if r["eligible"] else " SKIP:" + ",".join(r["skipReasons"])
        print(f"{'Y' if r['eligible'] else '-':<3} {r['miner']:<50} {crate:>7} {rate:>6} {str(r['settled']) + '/' + str(r['closed']):>9} "
              f"{r['lowCapChannels']:>6} {str(r['medianCap']):>7} {me:>6} {r['windowHours']:>5}  {r['endpoint'] or '-'}{extra}{why}")


if __name__ == "__main__":
    main()

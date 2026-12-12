#!/usr/bin/env python3
"""Check an agent wallet's FLOP testnet sessions against the Dec 9 voucher rule.

Read-only. Needs NO private key, NO keystore, NO FLOP balance and NO transaction:
it only calls the public flopscan API (GET requests) with the Python standard library.

FLOP's Dec 9 post says: vouchers = min(escrow, G_n processed x fixed price).
FLOP has NOT published the fixed price, the cutoff block, or whether agent vouchers
are recounted. 2e-8 FLOP per G_n is the on-chain registry price some devs found
(flop-labs/network issue #3331). It is NOT confirmed, so it is an argument:

    python3 scripts/check_vouchers.py <your_agent_ss58> [--price 2e-8]

For every settled channel it prints escrow, G_n, G_n per FLOP of escrow,
min(escrow, G_n x price) and the Agent Voucher units actually minted at that
settlement block, then totals. This is a conditional calculation, not an observed cut.
"""
import argparse
import datetime
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "https://testnet.flopscan.io"
RULE_POST_UTC = datetime.datetime(2026, 12, 9, 10, 11, 2, tzinfo=datetime.timezone.utc)  # FLOP's Dec 9 rule post
ATOMS = 10**18  # on-chain amounts are in 1e-18 FLOP units
RETRIES = 8
WAIT_SECONDS = 6


def get_json(path, retries=RETRIES, wait=WAIT_SECONDS, opener=urllib.request.urlopen):
    """GET BASE+path and return parsed JSON. Retries on 'Era-T reader unavailable', 5xx and network errors."""
    last = "no attempt"
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(BASE + path, headers={"User-Agent": "flop-agent-starter/0.4.0"})
            with opener(req, timeout=30) as resp:
                body = resp.read().decode("utf-8", "replace")
            if "Era-T reader unavailable" in body[:200]:
                last = "Era-T reader unavailable"
            else:
                return json.loads(body)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace") if hasattr(e, "read") else ""
            if e.code < 500 and "Era-T reader unavailable" not in body[:200]:
                sys.exit(f"flopscan returned HTTP {e.code} for {path}: {body[:200]}")
            last = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ConnectionError) as e:
            last = str(e)
        if attempt < retries:
            time.sleep(wait)
    sys.exit(f"flopscan API unavailable after {retries} tries ({last}): {path}. Try again in a few minutes.")


def fetch_channels(addr, **kw):
    rows, offset = [], 0
    while True:
        page = get_json(f"/api/compute-channels?agent={addr}&limit=50&offset={offset}", **kw)
        rows += page["data"]
        if not page["pagination"]["hasMore"]:
            return rows
        offset += 50


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only check of FLOP agent sessions vs the min(escrow, G_n x price) voucher rule.")
    ap.add_argument("address", help="your agent SS58 address (public, starts with 5)")
    ap.add_argument("--price", type=float, default=2e-8, help="assumed FLOP per G_n (default 2e-8, NOT confirmed by FLOP)")
    args = ap.parse_args(argv)
    addr, price = args.address, args.price

    rows = fetch_channels(addr)
    vouchers = get_json(f"/api/accounts/{addr}/vouchers?limit=50")
    recent = vouchers.get("recent", [])
    mints = {m["blockNumber"]: (int(m["units"]) / ATOMS, m["timestamp"]) for m in recent}
    stream_mints = sum(s.get("mints", 0) for s in vouchers.get("streams", []) if s.get("source") == "Agent")

    statuses = {}
    for r in rows:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    print(f"{addr}: {len(rows)} channels " + ", ".join(f"{n} {s}" for s, n in sorted(statuses.items())))
    print(f"assumed price: {price:g} FLOP per G_n (not confirmed by FLOP)\n")
    print(f"{'opened (UTC)':13} {'escrow':>9} {'G_n':>9} {'G_n/FLOP':>10} {'min(esc,Gn*P)':>14} {'minted':>9}")

    tot_esc = tot_gn = tot_cnt = tot_mint = 0.0
    n_settled = n_equal = n_after = n_after_equal = n_unmatched = 0
    for r in sorted((r for r in rows if r["status"] == "settled" and r.get("settlement")), key=lambda r: r["openedAt"]):
        esc = int(r["escrow"]) / ATOMS
        gn = int(r["aggregateGn"] or 0)
        counted = min(esc, gn * price)
        minted = mints.get(r["settlement"]["blockNumber"])
        opened = datetime.datetime.fromtimestamp(r["openedAt"] / 1000, datetime.timezone.utc).strftime("%m-%d %H:%M")
        print(f"{opened:13} {esc:9.4f} {gn:9d} {(gn / esc if esc else 0):10.0f} {counted:14.8f} " + (f"{minted[0]:9.4f}" if minted else f"{'-':>9}"))
        n_settled += 1
        tot_esc += esc
        tot_gn += gn
        tot_cnt += counted
        if minted is None:
            n_unmatched += 1
            continue
        tot_mint += minted[0]
        equal = abs(minted[0] - esc) < 1e-9
        n_equal += equal
        if datetime.datetime.fromtimestamp(minted[1] / 1000, datetime.timezone.utc) >= RULE_POST_UTC:
            n_after += 1
            n_after_equal += equal

    pct = tot_cnt / tot_esc * 100 if tot_esc else 0
    print(f"\nsettled sessions: {n_settled} | escrow {tot_esc:.4f} FLOP | G_n {int(tot_gn)}")
    print(f"minted {tot_mint:.4f} FLOP | would count at {price:g}: {tot_cnt:.6f} FLOP ({pct:.4f}% of escrow)")
    print(f"mint equals escrow: {n_equal} of {n_settled - n_unmatched} matched | after FLOP's Dec 9 rule post: {n_after_equal} of {n_after} still equal escrow")
    print(f"break-even: a session counts in full only above {1 / price:,.0f} G_n per FLOP of escrow")
    if n_unmatched:
        if stream_mints > len(recent):
            print(f"note: {n_unmatched} settled sessions have no matching mint in the {len(recent)} newest ({stream_mints} agent mints exist); the API only returns the newest 50.")
        else:
            print(f"note: {n_unmatched} settled sessions minted no voucher (e.g. they closed before vouchers went live at block 448,897).")
    print("\nThis is a conditional calculation, not an observed cut. FLOP has not published the fixed price or the cutoff block, and has not said how agent vouchers are treated.")
    print("FLOP says nothing is burned on chain, so mints that equal escrow do not rule out a later recount.")


if __name__ == "__main__":
    main()

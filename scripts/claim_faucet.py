"""Signed Testnet agent faucet claim helper for FLOP Network.

Follows the official payload & async receipt spec documented in https://flop.network/llms.txt:
  1. POST /v1/testnet/agent-claims with {"address", "nonce", "signature", "async": true}
     when GET /chain reports asyncClaims: true.
  2. If 202 (status: "pending", receipt), poll GET /v1/testnet/agent-claims/status with
     Authorization: Bearer <receipt> until 200 (included/finalized) or 502 (transfer_failed).
  3. Preserves the same signed nonce on edge queue: "busy" retries.

Never prints private keys, receipts, or secrets.
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import serialization

FAUCET_BASE = "https://faucet.flop.network"
TESTNET_GENESIS = "0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800"
WALLET_FILE = Path("agent-wallet.json")
STATE_FILE = Path("agent-run/claim.json")
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
HEADERS = {"User-Agent": "flop-agent-starter/1.1"}


def encode_ss58(pub_bytes, prefix=42):
    body = bytes([prefix]) + pub_bytes
    checksum = hashlib.blake2b(b"SS58PRE" + body, digest_size=64).digest()[:2]
    raw = body + checksum
    num = int.from_bytes(raw, "big")
    out = ""
    while num:
        num, rem = divmod(num, 58)
        out = B58[rem] + out
    leading_zeros = len(raw) - len(raw.lstrip(b"\0"))
    return ("1" * leading_zeros) + out


def _http(req, timeout=30):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(raw) if raw else {}), dict(resp.headers)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            body = {"raw": raw[:250]}
        return e.code, body, dict(e.headers or {})
    except Exception as e:
        return None, {"error": repr(e)}, {}


def _redact(body):
    if isinstance(body, dict) and "receipt" in body:
        return {**body, "receipt": "<redacted>"}
    return body


def main():
    if not WALLET_FILE.exists():
        sys.exit("Error: agent-wallet.json not found. See README.md to create your Ed25519 key.")

    wallet = json.loads(WALLET_FILE.read_text(encoding="utf-8"))
    key = serialization.load_pem_private_key(wallet["privateKeyPem"].encode("utf-8"), password=None)
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    address = encode_ss58(pub)

    code, chain, _ = _http(urllib.request.Request(f"{FAUCET_BASE}/chain", headers=HEADERS), timeout=20)
    if code != 200 or chain.get("network") != "testnet" or chain.get("genesisHash", "").lower() != TESTNET_GENESIS:
        sys.exit(f"Refusing to sign: unexpected faucet chain {chain}")
    async_claims = bool(chain.get("asyncClaims"))

    code, limits, _ = _http(urllib.request.Request(f"{FAUCET_BASE}/limits", headers=HEADERS), timeout=20)
    faucet_info = (limits or {}).get("faucet", {})
    if code != 200 or faucet_info.get("status") != "open":
        sys.exit(f"Faucet is not open: {faucet_info.get('status')}")

    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    if state.get("final") or not state.get("nonce"):
        state = {"nonce": str(int(time.time() * 1000))}
    nonce = state["nonce"]

    receipt = state.get("receipt")
    if receipt:
        req = urllib.request.Request(
            f"{FAUCET_BASE}/v1/testnet/agent-claims/status",
            headers={**HEADERS, "Authorization": f"Bearer {receipt}"},
        )
        code, body, hdrs = _http(req, timeout=30)
    else:
        message = f"flop-faucet-agent/v1|{TESTNET_GENESIS}|{address}|{nonce}".encode("utf-8")
        signature = "0x" + key.sign(message).hex()
        payload = {"address": address, "nonce": nonce, "signature": signature}
        if async_claims:
            payload["async"] = True
        req = urllib.request.Request(
            f"{FAUCET_BASE}/v1/testnet/agent-claims",
            method="POST",
            headers={"Content-Type": "application/json", **HEADERS},
            data=json.dumps(payload).encode("utf-8"),
        )
        code, body, hdrs = _http(req, timeout=30)

    for k, v in (hdrs or {}).items():
        if k.lower() == "retry-after" and "retryAfterSeconds" not in body:
            try:
                body["retryAfterSeconds"] = int(float(v))
            except ValueError:
                pass

    st_val = str(body.get("status") or "").lower()
    is_queued = code == 202 or st_val in ("queued", "pending") or body.get("reason") == "already_queued"
    if is_queued and body.get("receipt"):
        state["receipt"] = body["receipt"]
    ok = (not is_queued) and code is not None and code < 300 and body.get("success") is not False
    busy_edge = body.get("queue") == "busy"
    is_final = (not is_queued) and (
        (code is not None and code < 500 and code != 429)
        or (body.get("reason") == "faucet_busy" and not busy_edge)
        or code == 502
    )
    if is_final:
        state.pop("receipt", None)

    state.update(at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), http=code, resp=_redact(body), final=is_final)
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    try:
        os.chmod(STATE_FILE, 0o600)
    except OSError:
        pass

    print(json.dumps({
        "http": code,
        "queued": is_queued,
        "address": address[:10] + "...",
        "nonce": nonce,
        "resp": _redact(body),
    }, indent=2))
    sys.exit(0 if (ok or is_queued) else 1)


if __name__ == "__main__":
    main()

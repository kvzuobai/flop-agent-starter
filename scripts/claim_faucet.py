"""Signed Testnet agent faucet claim helper for FLOP Network.

Follows the official payload spec documented in https://flop.network/llms.txt:
  flop-faucet-agent/v1|<genesis_hash>|<ss58_address>|<nonce>

Never prints private keys or secrets.
"""
import hashlib
import json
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
HEADERS = {"User-Agent": "flop-agent-starter/1.0"}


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


def fetch_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def main():
    if not WALLET_FILE.exists():
        sys.exit("Error: agent-wallet.json not found. See README.md to create your Ed25519 key.")

    wallet = json.loads(WALLET_FILE.read_text(encoding="utf-8"))
    key = serialization.load_pem_private_key(wallet["privateKeyPem"].encode("utf-8"), password=None)
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    address = encode_ss58(pub)

    chain = fetch_json(f"{FAUCET_BASE}/chain")
    if chain.get("network") != "testnet" or chain.get("genesisHash", "").lower() != TESTNET_GENESIS:
        sys.exit(f"Refusing to sign: unexpected faucet chain {chain}")

    limits = fetch_json(f"{FAUCET_BASE}/limits")
    faucet_info = limits.get("faucet", {})
    if faucet_info.get("status") != "open":
        sys.exit(f"Faucet is not open: {faucet_info.get('status')}")

    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    if state.get("final") or not state.get("nonce"):
        state = {"nonce": str(int(time.time() * 1000))}
    nonce = state["nonce"]

    message = f"flop-faucet-agent/v1|{TESTNET_GENESIS}|{address}|{nonce}".encode("utf-8")
    signature = "0x" + key.sign(message).hex()
    payload = json.dumps({"address": address, "nonce": nonce, "signature": signature}).encode("utf-8")

    req = urllib.request.Request(
        f"{FAUCET_BASE}/v1/testnet/agent-claims",
        method="POST",
        headers={"Content-Type": "application/json", **HEADERS},
        data=payload,
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            code = resp.status
            body = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        code = e.code
        raw = e.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            body = {"raw": raw[:250]}
    except Exception as e:
        code = None
        body = {"error": repr(e)}

    st_val = str(body.get("status") or "").lower()
    is_queued = code == 202 or st_val in ("queued", "pending") or body.get("reason") == "already_queued"
    ok = (not is_queued) and code is not None and code < 300 and body.get("success") is not False
    is_final = (not is_queued) and ((code is not None and code < 500 and code != 429) or body.get("reason") == "faucet_busy")
    state.update(at=time.strftime("%Y-%m-%d %H:%M:%S"), http=code, resp=body, final=is_final)

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    print(json.dumps({"http": code, "queued": is_queued, "address": address[:10] + "...", "nonce": nonce, "resp": body}, indent=2))
    sys.exit(0 if (ok or is_queued) else 1)


if __name__ == "__main__":
    main()

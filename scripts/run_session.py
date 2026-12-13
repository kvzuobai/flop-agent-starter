"""Run a single verified direct compute session on FLOP Testnet.

Usage:
  python scripts/run_session.py \
    --miner <MINER_SS58> \
    --endpoint <MINER_URL> \
    --model <MODEL_SLUG> \
    --max-flop 1.0 \
    --prompt "Summarize key principles of decentralized AI inference."
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path


def load_env(path=Path(".env.local")):
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def main():
    parser = argparse.ArgumentParser(description="Run a direct compute session on FLOP Testnet")
    parser.add_argument("--miner", required=True, help="Independent miner SS58 address")
    parser.add_argument("--endpoint", required=True, help="Miner session endpoint URL")
    parser.add_argument("--model", required=True, help="Model slug served by the miner")
    parser.add_argument("--max-flop", type=float, required=True, help="Escrow amount in FLOP")
    parser.add_argument("--max-tokens", type=int, default=1024, help="Max completion tokens (default: 1024)")
    parser.add_argument("--max-duration", type=int, default=1200, help="Channel max duration in seconds")
    parser.add_argument("--via", choices=["auto", "offer", "force"], default="auto", help="Session open mode (default: auto)")
    parser.add_argument("--indexer-url", default=os.environ.get("FLOP_INDEXER_URL", ""), help="Optional public offer indexer URL")
    parser.add_argument("--rpc-timeout", type=int, default=90000, help="RPC timeout in milliseconds (default: 90000 for finality safety)")
    parser.add_argument("--skip-fee-check", action="store_true", help="Skip pre-flight on-chain fee gate")
    parser.add_argument("--prompt", required=True, help="Prompt text for the inference turn")
    parser.add_argument("--keystore", default="agent-keystore.json", help="Path to encrypted keystore JSON")
    args = parser.parse_args()

    cli_js = Path("sdk/node_modules/@flop-labs/cli/dist/cli.js").resolve()
    if not cli_js.exists():
        sys.exit("Error: local CLI not installed. Run ./setup.sh first.")

    if not args.skip_fee_check and Path("scripts/check_fee_gate.mjs").exists():
        gate = subprocess.run(["node", "scripts/check_fee_gate.mjs", args.keystore], text=True)
        if gate.returncode != 0:
            sys.exit("Aborted by pre-flight fee gate (high network fee multiplier or balance below gas reserve).")

    env_file = load_env()
    password = os.environ.get("FLOP_KEY_PASSWORD") or env_file.get("FLOP_KEY_PASSWORD")
    if not password:
        sys.exit("Error: FLOP_KEY_PASSWORD missing in environment or .env.local")

    cmd = [
        "node", str(cli_js),
        "--network", "testnet",
        "--rpc-timeout", str(args.rpc_timeout),
        "--keystore", args.keystore,
        "--password-env", "FLOP_KEY_PASSWORD",
        "session", "run",
        "--via", args.via,
        "--max-duration", str(args.max_duration),
        "--max-flop", f"{args.max_flop:.4f}",
        "--miner", args.miner,
        "--endpoint", args.endpoint,
        "--model", args.model,
        "--max-tokens", str(args.max_tokens),
        "--prompt", args.prompt,
        "--json",
    ]

    run_env = {**os.environ, "FLOP_KEY_PASSWORD": password}
    if args.indexer_url:
        run_env["FLOP_INDEXER_URL"] = args.indexer_url
    proc = subprocess.run(cmd, env=run_env, text=True)
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()

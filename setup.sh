#!/usr/bin/env bash
set -e

echo "=== FLOP Agent Starter Setup ==="

if ! command -v node &> /dev/null; then
  echo "Error: Node.js 20+ is required. Install Node.js first."
  exit 1
fi

if ! command -v python3 &> /dev/null; then
  echo "Error: Python 3.10+ is required. Install Python 3 first."
  exit 1
fi

echo "1. Installing @flop-labs/cli@0.10.4 with @flop-labs/sdk@0.14.0 override..."
(cd sdk && npm install)

echo "2. Setting up Python virtual environment..."
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install cryptography

if [ ! -f ".env.local" ]; then
  cp .env.example .env.local
  echo "Created .env.local from .env.example. Please edit .env.local and set FLOP_KEY_PASSWORD."
fi

echo "=== Setup Complete ==="
echo "Next step: set FLOP_KEY_PASSWORD in .env.local and follow README.md to create your Ed25519 wallet."

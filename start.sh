#!/usr/bin/env bash
set -e

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  AI Code Reviewer — Setup"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""

# 1. Python check
if ! command -v python3 &>/dev/null; then
  echo "❌  Python 3 not found. Install it first."
  exit 1
fi

# 2. Virtualenv
if [ ! -d ".venv" ]; then
  echo "→  Creating virtual environment..."
  python3 -m venv .venv
fi
source .venv/bin/activate

# 3. Dependencies
echo "→  Installing dependencies..."
pip install -q -r requirements.txt

# 4. .env check
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo ""
  echo "⚠️   Created .env from template."
  echo "    Fill in ANTHROPIC_API_KEY, GITHUB_TOKEN, GITHUB_WEBHOOK_SECRET"
  echo "    then re-run this script."
  echo ""
  exit 0
fi

# 5. ngrok check
if ! command -v ngrok &>/dev/null; then
  echo ""
  echo "⚠️   ngrok not found. Install from https://ngrok.com/download"
  echo "    Then run: ngrok http 8000"
  echo "    Use the HTTPS URL as your GitHub webhook URL."
  echo ""
fi

echo ""
echo "→  Starting server on http://localhost:8000"
echo "   Dashboard: http://localhost:8000"
echo "   Webhook:   POST http://localhost:8000/webhook"
echo ""
echo "   In another terminal, run:"
echo "   ngrok http 8000"
echo "   Then add the ngrok URL + /webhook to your GitHub repo settings."
echo ""

python3 -m uvicorn api.server:app --host 0.0.0.0 --port 8000 --reload

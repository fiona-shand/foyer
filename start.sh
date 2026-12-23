#!/bin/bash
set -eu
cd "$(dirname "$0")"
python="$HOME/Downloads/foyer/.venv/bin/python"
if [ ! -x "$python" ]; then
  python3 -m venv .venv
  python="$PWD/.venv/bin/python"
  "$python" -m pip install -r requirements.txt
fi
if [ "${1:-}" = repair ]; then
  shift
  exec "$python" setup_agent.py "$@"
fi
if [ ! -f voice-client.js ] || [ voice.js -nt voice-client.js ]; then
  npm ci
  npm run build
fi
echo "Foyer 3.2 · http://127.0.0.1:8011"
if [ -z "${ELEVENLABS_API_KEY:-}" ] || [ -z "${ELEVENLABS_AGENT_ID:-}" ]; then
  echo 'Voice is offline. Use the Terminal session where you exported your ElevenLabs settings.'
fi
exec "$python" -m uvicorn main:app --host 127.0.0.1 --port 8011

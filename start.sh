#!/bin/bash
# bash start.sh [venue]                  run a venue (default: linden-house)
# bash start.sh evals [--new]            test both agents with simulated guests
# bash start.sh setup [venue] [--check]  create or update its ElevenLabs agent
set -eu
cd "$(dirname "$0")"
command=serve
case "${1:-}" in
  setup|repair) command=setup; shift;;
  evals) command=evals; shift;;
esac
python="$HOME/Downloads/foyer/.venv/bin/python"
if [ ! -x "$python" ]; then
  python="$PWD/.venv/bin/python"
  if [ ! -x "$python" ]; then
    python3 -m venv .venv
    "$python" -m pip install -r requirements.txt
  fi
fi
if [ "$command" = setup ]; then
  exec "$python" setup_agent.py "$@"
fi
if [ "$command" = evals ]; then
  exec "$python" -m evals.run "$@"
fi
export FOYER_VENUE="${1:-linden-house}"
"$python" -c 'import venue; v = venue.load(); print(f"{v.name} · http://127.0.0.1:8011")'
if [ ! -f voice-client.js ] || [ voice.js -nt voice-client.js ]; then
  npm ci
  npm run build
fi
if ! "$python" -c 'import os, sys, venue; sys.exit(not (os.getenv("ELEVENLABS_API_KEY") and venue.agent_id(os.environ["FOYER_VENUE"])))'; then
  echo "Voice is offline. Export your ElevenLabs settings in this Terminal, then run: bash start.sh setup $FOYER_VENUE"
fi
exec "$python" -m uvicorn main:app --host 127.0.0.1 --port 8011

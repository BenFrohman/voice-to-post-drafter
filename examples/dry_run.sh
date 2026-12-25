#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/voice_to_post.py examples/sample-call.txt --voice examples/voice_profile.json

#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
exec python3 -B app.py --legacy-qa --db "qa-legacy-$(date +%Y%m%d%H%M%S)-$$" --initial empty --port 8977 --open

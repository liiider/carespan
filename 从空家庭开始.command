#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
exec python3 -B app.py --db fresh --initial empty --port 8877 --open

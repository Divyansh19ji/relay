#!/bin/sh
set -eu
python storage.py
python worker.py &
exec uvicorn hosted:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log --no-proxy-headers

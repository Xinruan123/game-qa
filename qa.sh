#!/bin/sh
# 入口：./qa.sh run <项目目录> <剧本名>
root=$(cd "$(dirname "$0")" && pwd) || exit 1
venv="$root/.venv"
[ -x "$venv/bin/python" ] || { python3 -m venv "$venv" && "$venv/bin/pip" -q install websockets==17.4 || exit 1; }
export PYTHONPATH="$root${PYTHONPATH:+:$PYTHONPATH}"
exec "$venv/bin/python" -P -m qa "$@"

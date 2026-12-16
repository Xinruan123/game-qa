#!/bin/sh
# 入口：./qa.sh run <项目目录> <剧本名>
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip -q install websockets==17.4 || exit 1; }
exec .venv/bin/python -m qa "$@"

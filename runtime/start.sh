#!/usr/bin/env bash
# start.sh — Project Arcus 啟動腳本
# 用法：bash start.sh
# 啟動後 PID 記錄到 arcus.pid

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# 啟用 venv
source "$SCRIPT_DIR/venv/bin/activate"

# 停止已存在的 arcus 進程
if [ -f "$SCRIPT_DIR/arcus.pid" ]; then
    OLD_PID=$(cat "$SCRIPT_DIR/arcus.pid")
    if kill -0 "$OLD_PID" 2>/dev/null; then
        echo "停止舊進程 PID=$OLD_PID"
        kill "$OLD_PID"
        sleep 1
    fi
    rm -f "$SCRIPT_DIR/arcus.pid"
fi

# 啟動 Flask
echo "啟動 Project Arcus (port 7800)…"
nohup python3 "$SCRIPT_DIR/server.py" \
    >> "$SCRIPT_DIR/arcus.log" 2>&1 &
echo $! > "$SCRIPT_DIR/arcus.pid"
echo "PID=$(cat "$SCRIPT_DIR/arcus.pid") — 日誌：$SCRIPT_DIR/arcus.log"

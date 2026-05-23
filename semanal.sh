#!/bin/bash
DIR="files"
DIR_RESPALDO="LOGS"

mkdir -p "$DIR"
mkdir -p "$DIR_RESPALDO"

cleanup() {
    echo "Apagando MCP (pid=$MCP_PID)..."
    
    kill "$MCP_PID" 2>/dev/null || true
    wait "$MCP_PID" 2>/dev/null || true
}


echo "=================================="
echo "Levantando MCP"
echo $(date)
echo "=================================="
python3 utils/app_mcp.py &
MCP_PID=$!
trap cleanup EXIT INT TERM
until curl -sf http://localhost:3333/health >/dev/null 2>&1; do
  sleep 1
done

sleep 5


echo "=================================="
echo "Generando Reporte"
echo $(date)
echo "=================================="
python3 semanal/generar_reporte.py
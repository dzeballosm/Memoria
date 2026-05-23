#!/bin/bash
set -e

# ================= CONFIG =================
MCP_PORT=3333
HEALTH_URL="http://localhost:${MCP_PORT}/health"
# =========================================

if [ -z "$1" ]; then
  echo "Uso: $0 <segundos>"
  echo "Ejemplo: $0 300"
  exit 1
fi

RUN_SECONDS="$1"

cleanup() {
  echo "=================================="
  echo "Apagando MCP (pid=$MCP_PID)"
  echo $(date)
  echo "=================================="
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

echo "Esperando MCP en ${HEALTH_URL}..."
until curl -sf http://localhost:3333/health >/dev/null 2>&1; do
  sleep 0.2
done

echo "MCP levantado correctamente"
echo "Manteniendo MCP activo por ${RUN_SECONDS} segundos..."
sleep "$RUN_SECONDS"

echo "Tiempo cumplido, cerrando MCP..."

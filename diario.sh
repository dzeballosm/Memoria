#!/bin/bash

####
## EJECUTAR EN PANDORA
####
# docker run -d \
#   -v ollama_data:/root/.ollama \
#   -p 11434:11434 \
#   -m 32g
#   --name ollama \
#   ollama/ollama:latest
set -e

DIR="files"
DIR_RESPALDO="LOGS"

mkdir -p "$DIR"
mkdir -p "$DIR_RESPALDO"
rm -rf "$DIR"/*


cleanup() {
  echo "Apagando MCP (pid=$MCP_PID)..."
  
  kill "$MCP_PID" 2>/dev/null || true
  wait "$MCP_PID" 2>/dev/null || true
}


echo "=================================="
echo "Obteniendo Noticias"
echo $(date)
echo "=================================="
python3 diario/obtener_noticias.py
echo "done"

echo "=================================="
echo "Levantando MCP"
echo $(date)
echo "=================================="
python3 utils/app_mcp.py &
MCP_PID=$!
trap cleanup EXIT INT TERM
until curl -sf http://localhost:3333/health >/dev/null 2>&1; do
  sleep 0.2
done

sleep 0.2

echo "=================================="
echo "Analizando Noticias"
echo $(date)
echo "=================================="
python3 diario/analizar_noticias.py
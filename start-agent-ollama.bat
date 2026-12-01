@echo off
cd /d "%~dp0"

rem ---- Point the agent at Ollama instead of Jan ----
set JAN_BASE_URL=http://localhost:11434/v1
set JAN_API_KEY=ollama
set JAN_MODEL=qwen2.5:7b-instruct-q4_K_M
set JAN_CONTEXT_WINDOW=16384

rem ---- Ollama speed settings (only apply when THIS script starts the server) ----
set OLLAMA_CONTEXT_LENGTH=16384
set OLLAMA_KEEP_ALIVE=1h
set OLLAMA_FLASH_ATTENTION=1
set OLLAMA_KV_CACHE_TYPE=q8_0

rem ---- Start the Ollama server unless it is already running ----
start "Ollama server" /min cmd /c "ollama serve"
timeout /t 3 >nul

rem ---- Build a tuned copy (fewer, faster threads) and prefer it ----
ollama create qwen2.5-fast -f Modelfile.fast >nul 2>&1
if not errorlevel 1 (
  set JAN_MODEL=qwen2.5-fast
) else (
  set JAN_MODEL=qwen2.5:7b-instruct-q4_K_M
)

uv run python jan_chat.py
pause

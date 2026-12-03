@echo off
cd /d "%~dp0"

rem ---- Point the agent at Ollama instead of Jan ----
set PANDA_BASE_URL=http://localhost:11434/v1
set PANDA_API_KEY=ollama
set PANDA_MODEL=qwen3:8b
set PANDA_CONTEXT_WINDOW=16384

rem ---- Ollama speed settings (only apply when THIS script starts the server) ----
set OLLAMA_CONTEXT_LENGTH=16384
set PANDA_TURN_SECONDS=1200
set OLLAMA_KEEP_ALIVE=1h
set OLLAMA_FLASH_ATTENTION=1
set OLLAMA_KV_CACHE_TYPE=q8_0
set OLLAMA_NUM_PARALLEL=1

rem ---- Start the Ollama server unless it is already running ----
start "Ollama server" /min cmd /c "ollama serve"
timeout /t 3 >nul

rem ---- Make sure the model is present, then build the tuned copy and prefer it ----
echo Checking qwen3:8b (downloads ~5 GB the first time, instant after that)...
ollama pull qwen3:8b
ollama create qwen3-fast -f Modelfile.fast >nul 2>&1
if not errorlevel 1 (
  set PANDA_MODEL=qwen3-fast
) else (
  set PANDA_MODEL=qwen3:8b
)

uv run python jan_chat.py
pause

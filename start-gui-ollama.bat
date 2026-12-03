@echo off
title PANDA
cd /d "%~dp0"

rem ---- Point the agent at Ollama instead of Jan ----
set PANDA_BASE_URL=http://localhost:11434/v1
set PANDA_API_KEY=ollama
set PANDA_MODEL=qwen3:8b
set PANDA_CONTEXT_WINDOW=16384

rem ---- Set to 1 to use the uncensored model (huihui_ai/qwen3-abliterated:8b) ----
rem ---- Downloads ~5 GB the first time. Set to 0 for the standard model.     ----
set USE_UNCENSORED=0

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

rem ---- Standard model: make sure it is present, then build the tuned copy ----
echo Checking qwen3:8b (downloads ~5 GB the first time, instant after that)...
ollama pull qwen3:8b
ollama create qwen3-fast -f Modelfile.fast >nul 2>&1
if not errorlevel 1 set PANDA_MODEL=qwen3-fast
if errorlevel 1 set PANDA_MODEL=qwen3:8b

rem ---- Uncensored model: only pulled/built when you asked for it ----
if "%USE_UNCENSORED%"=="0" goto run
echo Checking huihui_ai/qwen3-abliterated:8b (downloads ~5 GB the first time)...
ollama pull huihui_ai/qwen3-abliterated:8b
ollama create qwen3-uncensored-fast -f Modelfile.uncensored >nul 2>&1
if errorlevel 1 echo Could not build qwen3-uncensored-fast - staying on %PANDA_MODEL%.
if not errorlevel 1 set PANDA_MODEL=qwen3-uncensored-fast

:run
echo Using model: %PANDA_MODEL%
uv run python jan_gui.py
pause

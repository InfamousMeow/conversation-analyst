@echo off
title PANDA
cd /d "%~dp0"

rem ============================================================
rem  OpenRouter (cloud) edition - no Ollama, no local model.
rem  Your conversation text IS SENT TO THE INTERNET with this.
rem  For sensitive files use start-gui-ollama.bat instead.
rem
rem  One-time setup:
rem   1. Create an account at https://openrouter.ai
rem   2. Create a key at https://openrouter.ai/keys
rem   3. Save the key as openrouter_key.txt in THIS folder
rem      (the file must contain only the key, nothing else)
rem   4. Pick a model at https://openrouter.ai/models (filter: free)
rem       and save its ID as openrouter_model.txt in THIS folder
rem       (one line, just the ID, e.g. baidu/ernie-5.5-flash-preview:free).
rem       That file survives re-downloads; editing this bat does not.
rem       No model file = "openrouter/free" auto-picks a free one.
rem ============================================================

set PANDA_BASE_URL=https://openrouter.ai/api/v1
set PANDA_API_KEY=
set PANDA_MODEL=openrouter/free
set PANDA_CONTEXT_WINDOW=32768
set PANDA_TURN_SECONDS=300
rem Reasoning models (e.g. radixark/daisyrose-27b) think by default at maximum
rem effort, which is slow and bills extra. "low" keeps them usable. Delete or
rem change this line if a future model dislikes it.
set PANDA_REASONING=low

if not exist openrouter_key.txt goto nokey
set /p PANDA_API_KEY=<openrouter_key.txt

if "%PANDA_API_KEY%"=="" goto nokey

if exist openrouter_model.txt set /p PANDA_MODEL=<openrouter_model.txt
if "%PANDA_MODEL%"=="" set PANDA_MODEL=openrouter/free

echo Using OpenRouter model: %PANDA_MODEL%
uv run python jan_gui.py
pause
exit /b

:nokey
echo.
echo   No API key found.
echo   1. Create a key at https://openrouter.ai/keys
echo   2. Save it as openrouter_key.txt in this folder
echo      (the file must contain only the key, nothing else)
echo   3. Run this file again.
echo.
pause
exit /b

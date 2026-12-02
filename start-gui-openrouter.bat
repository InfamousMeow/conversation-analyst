@echo off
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

set JAN_BASE_URL=https://openrouter.ai/api/v1
set JAN_API_KEY=
set JAN_MODEL=openrouter/free
set JAN_CONTEXT_WINDOW=32768
set JAN_TURN_SECONDS=300

if not exist openrouter_key.txt goto nokey
set /p JAN_API_KEY=<openrouter_key.txt

if "%JAN_API_KEY%"=="" goto nokey

if exist openrouter_model.txt set /p JAN_MODEL=<openrouter_model.txt
if "%JAN_MODEL%"=="" set JAN_MODEL=openrouter/free

echo Using OpenRouter model: %JAN_MODEL%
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

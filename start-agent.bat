@echo off
cd /d "%~dp0"
set JAN_CONTEXT_WINDOW=16384
uv run python jan_chat.py
pause

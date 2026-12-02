@echo off
cd /d "%~dp0"
set JAN_CONTEXT_WINDOW=24576
uv run python jan_chat.py
pause

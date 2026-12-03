@echo off
title PANDA
cd /d "%~dp0"
set PANDA_CONTEXT_WINDOW=16384
uv run python jan_chat.py
pause

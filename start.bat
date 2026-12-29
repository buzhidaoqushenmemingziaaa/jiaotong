@echo off
rem Double-click to start the backend (8017) and the frontend dev server (5173).
rem The real work is in start.ps1; this wrapper only bypasses the execution policy for it.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
if errorlevel 1 pause

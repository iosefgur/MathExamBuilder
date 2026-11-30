@echo off
rem Stop MathExamBuilder (your data is kept)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Stop
ping -n 4 127.0.0.1 >nul

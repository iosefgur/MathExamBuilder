@echo off
rem Stop MathExamBuilder (your data is kept)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Stop
timeout /t 4 >nul

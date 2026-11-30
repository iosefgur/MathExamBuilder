@echo off
rem Start MathExamBuilder (starts Docker Desktop if needed and opens the browser)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 (
  echo.
  echo Something went wrong - see the messages above.
  pause
)

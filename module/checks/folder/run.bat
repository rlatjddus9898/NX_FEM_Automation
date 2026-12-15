@echo off
setlocal
where py.exe >nul 2>&1
if errorlevel 1 goto fallback
py.exe -3 -I -B -X utf8 "%~dp0verify.py"
goto done
:fallback
python.exe -I -B -X utf8 "%~dp0verify.py"
:done
set "result=%errorlevel%"
pause
exit /b %result%

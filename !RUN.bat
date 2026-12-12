@echo off
setlocal
cd /d "%~dp0"
title OnlySnap

rem Start with the same Python interpreter for the server and its installers.
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "ONLYSNAP_PYTHON=py -3"
    goto launch
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "ONLYSNAP_PYTHON=python"
    goto launch
)

echo OnlySnap needs Python 3.10 or newer.
echo Install Python from https://www.python.org/downloads/windows/
echo Enable "Add python.exe to PATH", then open this file again.
echo.
pause
exit /b 1

:launch
echo Starting OnlySnap...
echo Keep this window open while using OnlySnap. Press Ctrl+C to stop.
echo.
%ONLYSNAP_PYTHON% "%~dp0OnlySnap.py" %*
set "ONLYSNAP_EXIT=%ERRORLEVEL%"
if not "%ONLYSNAP_EXIT%"=="0" (
    echo.
    echo OnlySnap could not start or stopped with an error.
    echo Review the message above. Your settings have been kept.
    pause
)
exit /b %ONLYSNAP_EXIT%

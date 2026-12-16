@echo off
rem Launcher of the autopilot CLI for Windows. It finds Python 3.9 or newer and runs the entry
rem file by its own path. It has no override variable.
setlocal
set "HERE=%~dp0"
rem the archive keeps the driver in lib\, a checkout keeps it beside the launcher
set "ENTRY=%HERE%autopilot.py"
if exist "%HERE%lib\autopilot.py" set "ENTRY=%HERE%lib\autopilot.py"

python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if not errorlevel 1 goto :use_python3
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if not errorlevel 1 goto :use_python
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if not errorlevel 1 goto :use_py
echo autopilot needs Python 3.9 or newer. Install it from https://www.python.org/downloads/ and run autopilot again. 1>&2
exit /b 1

:use_python3
python3 "%ENTRY%" %*
exit /b

:use_python
python "%ENTRY%" %*
exit /b

:use_py
py -3 "%ENTRY%" %*
exit /b

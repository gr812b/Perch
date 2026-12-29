@echo off
setlocal
cd /d "%~dp0"
py -3.12 --version || (
  echo Python 3.12 is required. Install it first, then rerun setup.cmd.
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv || exit /b 1
)
set "PYTHON=.venv\Scripts\python.exe"
if not exist "data" mkdir "data"
"%PYTHON%" -m pip install --upgrade pip || exit /b 1
"%PYTHON%" -m pip install torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cu126 || exit /b 1
"%PYTHON%" -m pip install ultralytics==8.3.228 || exit /b 1
"%PYTHON%" -m pip check || exit /b 1
"%PYTHON%" -m pip freeze > "data\environment.txt"
"%PYTHON%" check_device.py || exit /b 1
echo Research environment ready.

@echo off
setlocal
cd /d "%~dp0"
py -3.14 --version >nul 2>&1
if errorlevel 1 (
  echo Python 3.14 was not found. Install it from python.org, then run install.bat again.
  goto :fail
)
if not exist .venv (
  py -3.14 -m venv .venv || goto :fail
)
.venv\Scripts\python -m pip install --upgrade pip || goto :fail
rem RTX 50 series (Blackwell) needs a CUDA 12.8+ build of PyTorch
.venv\Scripts\python -m pip install torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cu130 || goto :fail
.venv\Scripts\python -m pip install -r requirements.txt || goto :fail
echo.
echo Done. Start PIXA with start.bat. The image model is downloaded on first start (FLUX 3 Klein about 15.5 GB from sunjindou.de).
if not "%PIXA_NOPAUSE%"=="1" pause
exit /b 0
:fail
echo.
echo Installation failed. See the messages above.
if not "%PIXA_NOPAUSE%"=="1" pause
exit /b 1

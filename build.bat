@echo off
rem ==========================================================================
rem  PIXA - build the application, the downloads for the website and the installer
rem  Before: install.bat, and FLUX 3 Klein in models\ (PIXA loads it on first use)
rem  Usage:   build.bat [/nopause]
rem  Result:  dist\Pixa\Pixa.exe, Installer\Pixa-<version>-Setup.exe and Downloads\
rem           The contents of Downloads\ belong to https://sunjindou.de/pixa/
rem ==========================================================================
setlocal EnableExtensions
set "PAUSE_AT_END=1"
if /i "%~1"=="/nopause" set "PAUSE_AT_END="
cd /d "%~dp0"
set "VPY=%~dp0.venv\Scripts\python.exe"
set "PYTHONUTF8=1"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"

echo [1/6] Build environment ...
if not exist "%VPY%" set "ERR=.venv is missing - run install.bat first" & goto :fail
"%VPY%" -m pip install --quiet pyinstaller==6.22.3 pyinstaller-hooks-contrib==2026.10
if errorlevel 1 set "ERR=PyInstaller could not be installed" & goto :fail

echo [2/6] Tests ...
"%VPY%" -m unittest discover -s tests -t . 
if errorlevel 1 set "ERR=the tests failed" & goto :fail

echo [3/6] Downloads for the website ...
"%VPY%" tools\downloads.py
if errorlevel 1 set "ERR=the downloads could not be created" & goto :fail

echo [4/6] PyInstaller ...
"%VPY%" -m PyInstaller --noconfirm --clean --log-level WARN pyinstaller.spec
if errorlevel 1 set "ERR=PyInstaller failed - is Pixa still running?" & goto :fail

echo [5/6] Self-test of the finished program ...
set "PIXA_DATA_DIR=%~dp0build\selftest"
dist\Pixa\pixa-cli.exe --selftest
if errorlevel 1 set "ERR=self-test of the finished program failed" & goto :fail

echo [6/6] Installer ...
set "ISCC="
for %%P in ("%ProgramFiles%\Inno Setup 7\ISCC.exe" "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" "%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe") do (
    if not defined ISCC if exist "%%~P" set "ISCC=%%~P"
)
if not defined ISCC set "ERR=Inno Setup 7 is missing - winget install --id JRSoftware.InnoSetup.7 -e" & goto :fail
"%ISCC%" /Qp installer.iss
if errorlevel 1 set "ERR=Inno Setup could not create the installer" & goto :fail

echo.
echo Done:
dir /b Installer\*.exe
if defined PAUSE_AT_END pause
exit /b 0

:fail
echo.
echo ERROR: %ERR%
if defined PAUSE_AT_END pause
exit /b 1

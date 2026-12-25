@echo off
rem Builds dist\luiimu\luiimu.exe. Exit any running luiimu from its tray first.
rem The steps (tests, staging, content checks, deploy with rollback) are in tools\build.py.
setlocal
cd /d "%~dp0"

py -m pip install -r requirements.txt pytest mss numpy psutil
if errorlevel 1 (echo Could not install dependencies. & pause & exit /b 1)

py tools\build.py
if errorlevel 1 (echo. & echo The build failed; dist\luiimu was not changed. & pause & exit /b 1)

echo.
echo Keep the whole dist\luiimu folder together. Logs appear in dist\luiimu\Logs.
echo Add your own pictures to dist\luiimu\Wallpapers, theme packs to dist\luiimu\Themes
echo and music packs to dist\luiimu\Music. Rebuilding keeps them.
pause

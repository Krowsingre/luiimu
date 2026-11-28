@echo off
rem Builds dist\luiimu\luiimu.exe. Exit any running luiimu from its tray first.
setlocal
cd /d "%~dp0"

py -m pip install -r requirements.txt pytest mss numpy
if errorlevel 1 (echo Could not install dependencies. & pause & exit /b 1)

py -m pytest -q tests
if errorlevel 1 (echo Tests failed; not building. & pause & exit /b 1)

rem PyInstaller empties dist\luiimu, so keep pictures you added there.
if exist dist\luiimu\Wallpapers xcopy /E /I /Y /Q dist\luiimu\Wallpapers build\kept-wallpapers >nul
if exist dist\luiimu\Themes xcopy /E /I /Y /Q dist\luiimu\Themes build\kept-themes >nul

py -m PyInstaller --noconfirm --clean --onedir --windowed --name luiimu ^
  --icon assets\icon.ico --add-data "assets;assets" ^
  --collect-submodules winrt run.py
if errorlevel 1 (echo Build failed. & pause & exit /b 1)
xcopy /E /I /Y /Q Wallpapers dist\luiimu\Wallpapers >nul
if exist build\kept-wallpapers xcopy /E /I /Y /Q build\kept-wallpapers dist\luiimu\Wallpapers >nul
xcopy /E /I /Y /Q Themes dist\luiimu\Themes >nul
if exist build\kept-themes xcopy /E /I /Y /Q build\kept-themes dist\luiimu\Themes >nul

echo.
echo Built: dist\luiimu\luiimu.exe
echo Keep the whole dist\luiimu folder together. Logs appear in dist\luiimu\Logs.
echo Add your own pictures to dist\luiimu\Wallpapers and theme packs to dist\luiimu\Themes.
pause

@echo off
setlocal
cd /d "%~dp0"

rem Resolve Python in this order:
rem   1. PYTHON environment variable (path to python.exe)
rem   2. Windows py launcher (py -3)
rem   3. python on PATH
set "PYTHON_EXE="
if defined PYTHON set "PYTHON_EXE=%PYTHON%"
if not defined PYTHON_EXE (
    where py >nul 2>nul
    if not errorlevel 1 (
        for /f "delims=" %%i in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do set "PYTHON_EXE=%%i"
    )
)
if not defined PYTHON_EXE set "PYTHON_EXE=python"

"%PYTHON_EXE%" -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found: %PYTHON_EXE%
    echo         Install Python 3.10+ and add it to PATH, or set PYTHON to python.exe.
    exit /b 1
)

"%PYTHON_EXE%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
    echo [ERROR] PyInstaller is not installed for %PYTHON_EXE%.
    echo         Run: "%PYTHON_EXE%" -m pip install -r requirements-dev.txt
    exit /b 1
)

echo [1/3] Cleaning old build and dist...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"

echo [2/3] Building dist\novel_tool.exe with PyInstaller...
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name novel_tool ^
    --distpath "dist" ^
    --workpath "build" ^
    --specpath "build" ^
    --paths "%CD%" ^
    --add-data "%CD%\config;config" ^
    --hidden-import yaml ^
    --collect-submodules core ^
    --collect-submodules rules ^
    --collect-submodules special_formats ^
    --collect-submodules ui ^
    "ui\app.py"
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    exit /b 1
)

echo [3/3] Copying editable config beside exe...
xcopy "config" "dist\config" /E /I /Y >nul
if errorlevel 1 (
    echo [ERROR] Failed to copy config to dist\config.
    exit /b 1
)

echo.
echo Build succeeded:
echo   dist\novel_tool.exe
echo   dist\config\  (editable copy beside exe; distribute dist folder as a whole)
exit /b 0

@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

set "VENV_DIR=%~dp0.venv"
set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"

if not exist "%VENV_PYTHON%" (
    echo [GeoTrace] Creating local Python virtual environment...
    set "SYS_PYTHON="

    if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
        set "SYS_PYTHON=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    )

    if not defined SYS_PYTHON (
        where py >nul 2>&1
        if !errorlevel! equ 0 (
            py -3 -c "import sys" >nul 2>&1
            if !errorlevel! equ 0 set "SYS_PYTHON=py -3"
        )
    )

    if not defined SYS_PYTHON (
        where python >nul 2>&1
        if !errorlevel! equ 0 (
            python -c "import sys" >nul 2>&1
            if !errorlevel! equ 0 set "SYS_PYTHON=python"
        )
    )

    if not defined SYS_PYTHON (
        echo [GeoTrace] ERROR: No working Python 3 interpreter was found.
        echo Please install Python 3 and re-run launch.bat.
        pause
        exit /b 1
    )

    !SYS_PYTHON! -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo [GeoTrace] ERROR: Failed to create virtual environment.
        pause
        exit /b 1
    )
)

"%VENV_PYTHON%" -c "import streamlit, serial, pandas, folium" >nul 2>&1
if errorlevel 1 (
    echo [GeoTrace] Installing required dependencies...
    "%VENV_PYTHON%" -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 (
        echo [GeoTrace] ERROR: Dependency installation failed.
        pause
        exit /b 1
    )
)

echo [GeoTrace] Starting Streamlit workstation on http://127.0.0.1:8501 ...
"%VENV_PYTHON%" -m streamlit run "%~dp0app.py" ^
    --server.address 127.0.0.1 ^
    --server.port 8501 ^
    --browser.gatherUsageStats false ^
    --theme.base light ^
    --theme.primaryColor "#1f4e79" ^
    --theme.backgroundColor "#ffffff" ^
    --theme.secondaryBackgroundColor "#f7f9fc" ^
    --theme.textColor "#1b2430"

endlocal

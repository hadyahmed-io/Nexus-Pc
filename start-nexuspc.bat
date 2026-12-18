@echo off
setlocal EnableExtensions
title NexusPC - Windows Companion ^& Remote Control Launcher
echo ============================================================================
echo   NexusPC Ultimate PC Remote Control - Windows Companion Launcher
echo ============================================================================
echo.

cd /d "%~dp0"
set "NO_PROXY=127.0.0.1,localhost"
set "no_proxy=127.0.0.1,localhost"

REM ----------------------------------------------------------------------------
REM 1. Detect Python interpreter (python or py -3)
REM ----------------------------------------------------------------------------
set "PY_CMD="
where python >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=python"
    goto :check_deps
)
where py >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py -3"
    goto :check_deps
)

echo [ERROR] Python 3.10+ was not found on PATH.
echo Please install Python 3.10+ from https://www.python.org/downloads/ and check "Add Python to PATH".
echo.
pause
exit /b 1

:check_deps
REM ----------------------------------------------------------------------------
REM 2. Auto-install required Python packages if missing (fresh git clone)
REM ----------------------------------------------------------------------------
%PY_CMD% -c "import fastapi, uvicorn, websockets, psutil, qrcode, PIL, jose" >nul 2>&1
if errorlevel 1 (
    echo [Setup] Installing required Python dependencies from requirements.txt...
    %PY_CMD% -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install Python dependencies.
        pause
        exit /b 1
    )
    echo.
)

REM ----------------------------------------------------------------------------
REM 3. Auto-build Mobile/Web UI bundle if missing (fresh git clone)
REM ----------------------------------------------------------------------------
if exist "%~dp0mobile-app\dist\index.html" goto :check_tray

where npm >nul 2>&1
if errorlevel 1 (
    echo [WARN] Node.js / npm not found. Skipping Web UI build; native Windows window will still launch.
    echo.
    goto :check_tray
)

echo [Setup] First-time run detected: building NexusPC Web/Mobile UI...
pushd "%~dp0mobile-app"
if not exist "node_modules" (
    call npm install
    if errorlevel 1 (
        popd
        echo [WARN] npm install encountered an error. Continuing to launch native Windows window...
        goto :check_tray
    )
)
call npm run build
popd
echo.

:check_tray
REM ----------------------------------------------------------------------------
REM 4. Auto-compile Native Windows Tray & QR Window if missing (fresh git clone)
REM ----------------------------------------------------------------------------
set "TRAY_EXE=%~dp0pc-companion\native-tray\PCCompanionTray.exe"
set "TRAY_CS=%~dp0pc-companion\native-tray\PCCompanionTray.cs"
if exist "%TRAY_EXE%" goto :launch_stack

echo [Setup] First-time run detected: compiling Native Windows Companion Window...
set "CSC_EXE="
if exist "%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" set "CSC_EXE=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if "%CSC_EXE%"=="" if exist "%SystemRoot%\Microsoft.NET\Framework\v4.0.30319\csc.exe" set "CSC_EXE=%SystemRoot%\Microsoft.NET\Framework\v4.0.30319\csc.exe"

if "%CSC_EXE%"=="" (
    echo [ERROR] Built-in Windows .NET compiler ^(csc.exe^) was not found.
    pause
    exit /b 1
)

"%CSC_EXE%" /nologo /debug- /optimize+ /target:winexe /out:"%TRAY_EXE%" /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll "%TRAY_CS%"
if errorlevel 1 (
    echo [ERROR] Failed to compile PCCompanionTray.exe from PCCompanionTray.cs.
    pause
    exit /b 1
)
echo [Setup] Compiled PCCompanionTray.exe successfully!
echo.

:launch_stack
REM ----------------------------------------------------------------------------
REM 5. Stop any previous NexusPC instances to prevent port 8765/8766 conflicts
REM ----------------------------------------------------------------------------
taskkill /f /im PCCompanionTray.exe >nul 2>&1
%PY_CMD% -c "import os, psutil; [p.terminate() for p in psutil.process_iter(['pid','cmdline']) if p.info['pid']!=os.getpid() and p.info['cmdline'] and any(k in ' '.join(p.info['cmdline']).lower() for k in ('pc-companion\\service\\main.py','remote-relay\\relay_server.py'))]" >nul 2>&1
ping 127.0.0.1 -n 2 >nul

REM ----------------------------------------------------------------------------
REM 6. Launch Remote Relay, PC Companion Service, and Native Windows Window
REM ----------------------------------------------------------------------------
echo [1/3] Starting Secure Remote Relay ^& Home WoL Gateway (Port 8766)...
start "NexusPC Relay Server" /min %PY_CMD% "%~dp0remote-relay\relay_server.py"

ping 127.0.0.1 -n 2 >nul

echo [2/3] Starting Windows PC Companion Background Service (Port 8765)...
start "NexusPC Companion Service" /min %PY_CMD% "%~dp0pc-companion\service\main.py"

echo       Waiting for Companion Service on port 8765...
%PY_CMD% -c "import time, socket; [time.sleep(0.3) for _ in range(40) if socket.socket().connect_ex(('127.0.0.1', 8765)) != 0]"

echo [3/3] Launching Native Windows System Tray ^& QR Pairing Window...
start "" "%TRAY_EXE%"

echo.
echo NexusPC Companion is now running!
echo - Native Windows QR ^& Control Console opened automatically.
echo - Local Dashboard URL: http://127.0.0.1:8765
echo - System Tray Icon is active in your Windows notification area.
echo ============================================================================
ping 127.0.0.1 -n 3 >nul

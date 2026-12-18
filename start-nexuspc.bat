@echo off
title NexusPC — Windows Companion & Remote Control Launcher
echo ============================================================================
echo   NexusPC Ultimate PC Remote Control — Starting Windows Companion Stack
echo ============================================================================
echo.

cd /d "%~dp0"

echo [1/3] Starting Secure Remote Relay ^& Home WoL Gateway (Port 8766)...
start "NexusPC Relay Server" /min python "%~dp0remote-relay\relay_server.py"

timeout /t 2 /nobreak >nul

echo [2/3] Starting Windows PC Companion Background Service (Port 8765)...
start "NexusPC Companion Service" /min python "%~dp0pc-companion\service\main.py"

timeout /t 2 /nobreak >nul

echo [3/3] Launching Native Windows System Tray ^& Active Session Overlay...
if exist "%~dp0pc-companion\native-tray\PCCompanionTray.exe" (
    start "" "%~dp0pc-companion\native-tray\PCCompanionTray.exe"
)

echo.
echo NexusPC Companion is now running!
echo - Instant QR Pairing Dashboard (PC): http://127.0.0.1:8765
echo - Scan the QR Code displayed in the System Tray or Dashboard with your phone camera!
echo - System Tray Icon is active in your Windows notification area.
echo ============================================================================

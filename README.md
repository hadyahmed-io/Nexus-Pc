# NexusPC — Ultimate PC Remote Control (Smartphone to Windows PC)

A secure, full-featured smartphone-to-PC remote control system for **Windows 10 and Windows 11**. It transforms your Android or iOS smartphone into a wireless control center for managing PC power states, waking compatible systems via Wake-on-LAN (WoL), streaming and interacting with the live Windows desktop, launching applications, controlling media and CoreAudio volume, monitoring hardware telemetry, and transferring files across explicitly shared folders.

> **Ready-to-Install Downloads (Built Cleanly on GitHub Actions):**
> Download **`NexusPC-Android.apk`** (Native Android App) directly from [**GitHub Releases**](https://github.com/hadyahmed-io/Phone-windows/releases/latest) — no Android Studio required!

---

## 1. Architecture & Project Structure

```text
Phone-Windows/
├── shared/                         # Shared communication protocol schemas & TypeScript definitions
│   ├── protocol.json               # Canonical message types, ports, permissions & security specs
│   └── protocol_types.ts           # Strongly-typed interfaces for mobile & web clients
├── pc-companion/                   # Windows 10/11 Companion Application
│   ├── service/                    # Background Agent Service (FastAPI + WebSockets + Win32 APIs)
│   │   ├── main.py                 # HTTP/WebSocket server (0.0.0.0:8765), static PWA host, IP watcher
│   │   ├── config.py               # Persistent settings, trusted devices, shared folders, audit log
│   │   ├── network_qr.py           # Active NIC detection, LAN IPv4 selection, Private Firewall check
│   │   ├── auth_security.py        # Instant QR URL generator, replay block, JWT + HMAC-SHA256
│   │   ├── discovery.py            # UDP LAN broadcast responder (48555) & WoL test listener (48556)
│   │   ├── power_manager.py        # Genuine Win32 Shutdown/Restart/Sleep/Hibernate/Lock/LogOut
│   │   ├── wol_manager.py          # WMI/NetAdapter hardware diagnostics, Fast Startup check, Magic Packet
│   │   ├── remote_desktop.py       # Real-time desktop capture, cursor overlay, adaptive quality, SendInput
│   │   ├── app_launcher.py         # Start menu & Registry scanner, favorites, safe app launcher
│   │   ├── media_audio.py          # Windows CoreAudio (pycaw) volume/mixer/devices + media transport
│   │   ├── system_monitor.py       # CPU, RAM, Disk, GPU, Network, Battery & Uptime telemetry
│   │   └── file_manager.py         # Sandboxed shared-folder browser, resumable/cancellable transfers
│   └── native-tray/                # Native Windows C# System Tray & Active Session Overlay
│       ├── PCCompanionTray.cs      # C# WinForms System Tray, PC pairing approval modal, session banner
│       └── PCCompanionTray.exe     # Compiled native Windows executable
├── remote-relay/                   # Optional Secure Remote Access Relay & Home WoL Gateway
│   └── relay_server.py             # Authenticated WebSocket tunnel relay (Port 8766)
├── mobile-app/                     # Smartphone Control Application (React 18 + TypeScript + Vite + Capacitor Android)
│   ├── capacitor.config.ts         # Native Android / iOS packaging configuration
│   ├── android/                    # Native Android project (ZXing QR scanner, offline UDP WoL, Wi-Fi discovery, Share Sheet)
│   ├── package.json                # Dependencies & build scripts
│   └── src/                        # Modular mobile screens, HMAC-SHA256 client & components
├── tests/                          # End-to-End Automated Acceptance & Security Suite
│   └── test_all_phases.py          # Verifies all 17 required acceptance scenarios
├── requirements.txt                # Python dependencies for PC Companion & Relay
└── start-nexuspc.bat               # One-click launcher for the complete Windows Companion stack
```

---

## 2. Quick Start & Installation

### Prerequisites (Windows 10 / Windows 11)
- **Python 3.10+** — install dependencies with:
  ```powershell
  pip install -r requirements.txt
  ```
- **Node.js 18+** (for building the Mobile Web UI & Capacitor Android app).
- **Android Studio / Android SDK (API 34) + JDK 17/21** (optional, for compiling the native Android `.apk`).
- **.NET Framework 4.x (`csc.exe`)** (built into Windows 10/11 for compiling `PCCompanionTray.exe`):
  ```powershell
  C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /target:winexe /out:pc-companion\native-tray\PCCompanionTray.exe /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll pc-companion\native-tray\PCCompanionTray.cs
  ```

### Starting the PC Companion Stack
Double-click [`start-nexuspc.bat`](./start-nexuspc.bat) — on a fresh `git clone`, it automatically checks Python dependencies, builds `mobile-app/dist` (if Node.js is installed), compiles `PCCompanionTray.exe` using Windows' built-in `.NET` compiler, starts the background services, and opens the **Native Windows QR & Control Console** automatically. Or run the components directly:

```powershell
# 1. Start the Optional Secure Remote Relay & Home WoL Gateway (Port 8766)
python remote-relay\relay_server.py

# 2. Start the Windows PC Companion Background Service (Port 8765)
python pc-companion\service\main.py

# 3. Launch the Native Windows System Tray & Active Session Banner
.\pc-companion\native-tray\PCCompanionTray.exe
```

### Accessing from Your Smartphone (Instant QR Code Connection System)
1. **Scan QR Code with Your Smartphone Camera (Zero Manual IP Typing)**:
   - When the PC Companion starts, it automatically detects the active LAN network adapter (`Ethernet` or `Wi-Fi`), binds to `0.0.0.0:8765`, and generates a scannable QR code containing the PC's reachable LAN URL (`http://<PC_LAN_IPV4>:8765/?pair=<TEMPORARY_TOKEN>&code=<6_DIGIT_CODE>&pc_id=<PC_ID>`).
   - View the QR code in the **Native Windows System Tray (`PCCompanionTray.exe`)** or the **Instant QR Code Pairing** section of the PC Companion web dashboard (`http://127.0.0.1:8765` -> **Files & Settings** tab).
   - Scan the QR code using your Android or iOS camera: your smartphone browser opens the NexusPC control interface directly, automatically identifies the PC, initiates secure first-time pairing (or auto-reconnects if already trusted), and takes you straight to the control dashboard.
2. **Saved PCs & One-Tap Reconnect**:
   - Paired PCs are saved in your mobile browser (`localStorage`), allowing one-tap **Reconnect**, switching between multiple saved PCs, or forgetting a saved PC.
3. **Native Android App Build via Capacitor**:
   ```powershell
   cd mobile-app
   npm install
   npm run build
   npx cap sync android
   cd android
   .\gradlew.bat assembleDebug
   ```
   Once built, copy `mobile-app\android\app\build\outputs\apk\debug\app-debug.apk` to `NexusPC-Android.apk` in the project root, or open `mobile-app/android` in Android Studio. The PC Companion automatically serves the APK at `http://<PC_LAN_IPV4>:8765/apk` for one-tap Wi-Fi installation.

---

## 3. Pairing & Security Model

1. **QR-Code & 6-Digit Pairing with PC User Approval**:
   - Open `PCCompanionTray.exe` (or the Settings tab on localhost) to view the temporary 6-digit pairing code and QR code (valid for 5 minutes).
   - Scan or enter the code on your smartphone.
   - A native approval dialog appears on the PC showing the requesting smartphone's name, IP address, and 4-digit verification PIN.
   - Once approved on the PC, the smartphone receives a unique `device_id`, `session_token` (JWT), and `device_secret` (256-bit HMAC key).
2. **Cryptographic Request Signing & Replay Protection**:
   - Every authenticated request includes `X-Device-Id`, `Authorization: Bearer <token>`, `X-Timestamp`, `X-Nonce`, and `X-Signature` (HMAC-SHA256 over timestamp, nonce, and endpoint path).
   - Requests outside a ±60-second window or reusing a nonce are immediately blocked (`401 Unauthorized`) and logged in `pc-companion/data/security_audit.jsonl`.
3. **Unmistakable Active-Session Indicator**:
   - Whenever a paired phone connects or streams the desktop, `PCCompanionTray.exe` displays a topmost floating status bar at the top of the PC monitor with one-click **Pause** and **Disconnect** buttons.

---

## 4. Wake-on-LAN (WoL) Setup & Troubleshooting

Use the built-in **7-Step Guided Wake-on-LAN Wizard** in the **Power/WoL** tab:
1. **Adapter Support Check**: Verifies physical wired Ethernet (`802.3`) vs. Wireless (`802.11` Wi-Fi) adapters. Wired Ethernet is strongly recommended because most Wi-Fi cards power down in S5 shutdown.
2. **Motherboard & Fast Startup Check**: Inspects motherboard model (`Win32_BaseBoard`) and Windows Fast Startup (`HiberbootEnabled`). Disabling Windows Fast Startup (`powercfg /h off`) is recommended so Windows cleanly arms the network adapter on shutdown.
3. **Driver Enablement**: Runs `Enable-NetAdapterPowerManagement -Name "<Adapter>" -WakeOnMagicPacket` (requires Administrator elevation to modify driver flags).
4. **BIOS/UEFI Settings**: Ensure **Wake on PCIe/LAN** is `Enabled` and **ErP / EuP Energy Saving** and **Deep Sleep** are `Disabled` in BIOS/UEFI.
5. **Live Magic Packet Verification**: Step 6 transmits a real 102-byte IEEE 802.3 Magic Packet (`6x 0xFF` + `16x MAC`) and verifies reception on the PC Companion's UDP diagnostic listener (port `48556`).
6. **Hardware Limitations & Alternatives**: When hardware does not support Wake-on-LAN (e.g., Wi-Fi-only laptops in S5 state), configure **BIOS/UEFI RTC Alarm Scheduled Power-On** or Intel AMT (on supported vPro systems). Never use a smart plug power-cut cycle as a default shutdown mechanism.

---

## 5. Running the Automated Acceptance Test Suite

With the Companion Service (`8765`) and Relay Server (`8766`) running, execute:

```powershell
python tests\test_all_phases.py
```

This verifies all 17 required acceptance scenarios end-to-end (including Instant QR Code pairing, Disconnect vs. Device Revocation & 1-Tap Reconnect, Interactive-Session Windows Application Discovery/Launching/Closing, and Windows GSMTC Media Center controls).

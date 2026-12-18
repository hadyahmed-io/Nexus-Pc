using System;
using System.IO;
using System.Net;
using System.Text;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Diagnostics;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using System.Collections;
using System.Collections.Generic;

namespace NexusPCCompanion
{
    public class ActiveSessionBanner : Form
    {
        private Label statusLabel;
        private Button pauseBtn;
        private Button disconnectBtn;
        private Button hideBtn;
        private Action onPauseClick;
        private Action onDisconnectClick;
        private Action onHideClick;

        public ActiveSessionBanner(Action onPause, Action onDisconnect, Action onHide)
        {
            this.onPauseClick = onPause;
            this.onDisconnectClick = onDisconnect;
            this.onHideClick = onHide;

            this.FormBorderStyle = FormBorderStyle.None;
            this.TopMost = true;
            this.ShowInTaskbar = false;
            this.StartPosition = FormStartPosition.Manual;
            this.Size = new Size(632, 42);
            this.BackColor = Color.FromArgb(12, 16, 23);
            this.Opacity = 0.96;

            Rectangle screen = Screen.PrimaryScreen.WorkingArea;
            this.Location = new Point((screen.Width - this.Width) / 2, 8);

            statusLabel = new Label();
            statusLabel.AutoSize = false;
            statusLabel.Location = new Point(16, 0);
            statusLabel.Size = new Size(355, 42);
            statusLabel.TextAlign = ContentAlignment.MiddleLeft;
            statusLabel.ForeColor = Color.FromArgb(56, 189, 248);
            statusLabel.Font = new Font("Segoe UI Semibold", 9.5f, FontStyle.Bold);
            statusLabel.Text = "● ACTIVE REMOTE SESSION";

            pauseBtn = new Button();
            pauseBtn.Text = "Pause";
            pauseBtn.Location = new Point(376, 8);
            pauseBtn.Size = new Size(76, 26);
            pauseBtn.FlatStyle = FlatStyle.Flat;
            pauseBtn.FlatAppearance.BorderColor = Color.FromArgb(245, 158, 11);
            pauseBtn.BackColor = Color.FromArgb(28, 36, 52);
            pauseBtn.ForeColor = Color.FromArgb(251, 191, 36);
            pauseBtn.Font = new Font("Segoe UI", 8.5f, FontStyle.Bold);
            pauseBtn.Click += (s, e) => { if (this.onPauseClick != null) this.onPauseClick(); };

            disconnectBtn = new Button();
            disconnectBtn.Text = "Disconnect";
            disconnectBtn.Location = new Point(458, 8);
            disconnectBtn.Size = new Size(86, 26);
            disconnectBtn.FlatStyle = FlatStyle.Flat;
            disconnectBtn.FlatAppearance.BorderColor = Color.FromArgb(239, 68, 68);
            disconnectBtn.BackColor = Color.FromArgb(185, 28, 28);
            disconnectBtn.ForeColor = Color.White;
            disconnectBtn.Font = new Font("Segoe UI", 8.5f, FontStyle.Bold);
            disconnectBtn.Click += (s, e) => { if (this.onDisconnectClick != null) this.onDisconnectClick(); };

            hideBtn = new Button();
            hideBtn.Text = "Hide";
            hideBtn.Location = new Point(550, 8);
            hideBtn.Size = new Size(70, 26);
            hideBtn.FlatStyle = FlatStyle.Flat;
            hideBtn.FlatAppearance.BorderColor = Color.FromArgb(100, 116, 139);
            hideBtn.BackColor = Color.FromArgb(30, 41, 59);
            hideBtn.ForeColor = Color.FromArgb(226, 232, 240);
            hideBtn.Font = new Font("Segoe UI", 8.5f, FontStyle.Bold);
            hideBtn.Click += (s, e) =>
            {
                this.Hide();
                if (this.onHideClick != null) this.onHideClick();
            };

            this.Controls.Add(statusLabel);
            this.Controls.Add(pauseBtn);
            this.Controls.Add(disconnectBtn);
            this.Controls.Add(hideBtn);
        }

        protected override bool ShowWithoutActivation
        {
            get { return true; }
        }

        public void UpdateSessionText(string text)
        {
            if (statusLabel != null)
            {
                statusLabel.Text = text;
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            using (Pen borderPen = new Pen(Color.FromArgb(14, 165, 233), 2))
            {
                e.Graphics.DrawRectangle(borderPen, 1, 1, this.Width - 2, this.Height - 2);
            }
        }
    }

    public class CompanionControlForm : Form
    {
        private NotifyIcon trayIcon;
        private ContextMenuStrip trayMenu;
        private Timer pollTimer;
        private ActiveSessionBanner sessionBanner;
        private HashSet<string> promptedRequests = new HashSet<string>();

        private Label headerLabel;
        private Label subHeaderLabel;
        private Label statusBadge;
        private Label securityBadge;

        // QR & Network Controls
        private PictureBox qrBox;
        private Label urlLabel;
        private Label ifaceLabel;
        private Label pairingCodeLabel;
        private Label approvalIndicatorLabel;
        private Button refreshQrBtn;
        private Button openBrowserBtn;

        // Active Sessions Controls
        private Label activeSessionsHeader;
        private ListBox activeSessionsList;
        private Button disconnectSelectedBtn;
        private Button disconnectAllBtn;

        // Paired Trusted Devices Controls
        private Label trustedDevicesHeader;
        private ListBox trustedDevicesList;
        private Button revokeSelectedBtn;

        // Activity & System Controls
        private ListBox activityLogList;
        private CheckBox pauseCheck;
        private CheckBox hideBannerCheck;
        private CheckBox autoStartCheck;
        private Button restartServiceBtn;

        private List<string> activeSessionDeviceIds = new List<string>();
        private List<string> trustedDeviceIds = new List<string>();
        private string lastActiveSignature = "";
        private string lastTrustedSignature = "";
        private string lastActivitySignature = "";

        private string apiBase = "http://127.0.0.1:8765";
        private string currentLanUrl = "http://127.0.0.1:8765";
        private JavaScriptSerializer json = new JavaScriptSerializer();

        public CompanionControlForm()
        {
            this.Text = "NexusPC Companion — Windows Management & Security Console";
            this.Size = new Size(880, 640);
            this.StartPosition = FormStartPosition.CenterScreen;
            this.BackColor = Color.FromArgb(9, 12, 18);
            this.ForeColor = Color.FromArgb(241, 245, 249);
            this.Font = new Font("Segoe UI", 9.25f, FontStyle.Regular);
            this.FormBorderStyle = FormBorderStyle.FixedSingle;
            this.MaximizeBox = false;
            this.Icon = CreateShieldIcon();

            BuildUI();
            BuildTray();

            sessionBanner = new ActiveSessionBanner(
                () => SendControlCommand("{\"action\":\"toggle_pause\",\"paused\":true}"),
                () => SendControlCommand("{\"action\":\"disconnect_all\"}"),
                () => SendControlCommand("{\"action\":\"toggle_session_banner\",\"hidden\":true}")
            );

            pollTimer = new Timer();
            pollTimer.Interval = 1200;
            pollTimer.Tick += (s, e) => PollBackendState();
            pollTimer.Start();

            PollBackendState();
        }

        private Icon CreateShieldIcon()
        {
            Bitmap bmp = new Bitmap(32, 32);
            using (Graphics g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.Clear(Color.Transparent);
                using (Brush bg = new SolidBrush(Color.FromArgb(14, 165, 233)))
                {
                    g.FillEllipse(bg, 2, 2, 28, 28);
                }
                using (Brush inner = new SolidBrush(Color.FromArgb(9, 12, 18)))
                {
                    g.FillEllipse(inner, 7, 7, 18, 18);
                }
                using (Brush dot = new SolidBrush(Color.FromArgb(16, 185, 129)))
                {
                    g.FillEllipse(dot, 12, 12, 8, 8);
                }
            }
            return Icon.FromHandle(bmp.GetHicon());
        }

        private Button CreateStyledButton(string text, Point loc, Size size, Color bg, Color fg, Color border)
        {
            Button btn = new Button();
            btn.Text = text;
            btn.Location = loc;
            btn.Size = size;
            btn.FlatStyle = FlatStyle.Flat;
            btn.FlatAppearance.BorderColor = border;
            btn.BackColor = bg;
            btn.ForeColor = fg;
            btn.Font = new Font("Segoe UI Semibold", 8.75f, FontStyle.Bold);
            btn.Cursor = Cursors.Hand;
            return btn;
        }

        private void BuildUI()
        {
            // Top Header Bar
            Panel topBar = new Panel();
            topBar.Location = new Point(0, 0);
            topBar.Size = new Size(880, 68);
            topBar.BackColor = Color.FromArgb(14, 19, 28);

            headerLabel = new Label();
            headerLabel.Text = "NexusPC Companion";
            headerLabel.Font = new Font("Segoe UI", 14f, FontStyle.Bold);
            headerLabel.ForeColor = Color.White;
            headerLabel.Location = new Point(22, 10);
            headerLabel.Size = new Size(340, 26);

            subHeaderLabel = new Label();
            subHeaderLabel.Text = "Desktop Management, Instant QR Pairing & Session Security";
            subHeaderLabel.Font = new Font("Segoe UI", 8.75f, FontStyle.Regular);
            subHeaderLabel.ForeColor = Color.FromArgb(148, 163, 184);
            subHeaderLabel.Location = new Point(24, 38);
            subHeaderLabel.Size = new Size(420, 20);

            statusBadge = new Label();
            statusBadge.Text = "● Checking service...";
            statusBadge.Font = new Font("Segoe UI Semibold", 9.25f, FontStyle.Bold);
            statusBadge.ForeColor = Color.FromArgb(16, 185, 129);
            statusBadge.TextAlign = ContentAlignment.MiddleRight;
            statusBadge.Location = new Point(450, 12);
            statusBadge.Size = new Size(395, 22);

            securityBadge = new Label();
            securityBadge.Text = "Security: HMAC-SHA256 + JWT Active  |  Firewall: Private LAN";
            securityBadge.Font = new Font("Segoe UI", 8.25f, FontStyle.Regular);
            securityBadge.ForeColor = Color.FromArgb(148, 163, 184);
            securityBadge.TextAlign = ContentAlignment.MiddleRight;
            securityBadge.Location = new Point(450, 36);
            securityBadge.Size = new Size(395, 20);

            topBar.Controls.Add(headerLabel);
            topBar.Controls.Add(subHeaderLabel);
            topBar.Controls.Add(statusBadge);
            topBar.Controls.Add(securityBadge);

            // Left Column: Instant QR Pairing & Network Card
            GroupBox qrGroup = new GroupBox();
            qrGroup.Text = " Instant Smartphone QR Connection ";
            qrGroup.ForeColor = Color.FromArgb(148, 163, 184);
            qrGroup.Location = new Point(20, 82);
            qrGroup.Size = new Size(330, 502);

            qrBox = new PictureBox();
            qrBox.Location = new Point(45, 28);
            qrBox.Size = new Size(240, 240);
            qrBox.SizeMode = PictureBoxSizeMode.Zoom;
            qrBox.BackColor = Color.FromArgb(15, 21, 32);

            urlLabel = new Label();
            urlLabel.Text = "Detecting LAN IP...";
            urlLabel.Font = new Font("Consolas", 11f, FontStyle.Bold);
            urlLabel.ForeColor = Color.FromArgb(56, 189, 248);
            urlLabel.TextAlign = ContentAlignment.MiddleCenter;
            urlLabel.Location = new Point(12, 278);
            urlLabel.Size = new Size(306, 22);

            ifaceLabel = new Label();
            ifaceLabel.Text = "Adapter: Detecting...";
            ifaceLabel.Font = new Font("Segoe UI", 8.5f, FontStyle.Regular);
            ifaceLabel.ForeColor = Color.FromArgb(148, 163, 184);
            ifaceLabel.TextAlign = ContentAlignment.MiddleCenter;
            ifaceLabel.Location = new Point(12, 302);
            ifaceLabel.Size = new Size(306, 20);

            pairingCodeLabel = new Label();
            pairingCodeLabel.Text = "PIN: ------  |  Expires in ---s";
            pairingCodeLabel.Font = new Font("Consolas", 10.5f, FontStyle.Bold);
            pairingCodeLabel.ForeColor = Color.FromArgb(52, 211, 153);
            pairingCodeLabel.TextAlign = ContentAlignment.MiddleCenter;
            pairingCodeLabel.Location = new Point(12, 326);
            pairingCodeLabel.Size = new Size(306, 22);

            approvalIndicatorLabel = new Label();
            approvalIndicatorLabel.Text = "✓ Ready to Scan with Smartphone Camera";
            approvalIndicatorLabel.Font = new Font("Segoe UI Semibold", 8.5f, FontStyle.Bold);
            approvalIndicatorLabel.ForeColor = Color.FromArgb(52, 211, 153);
            approvalIndicatorLabel.TextAlign = ContentAlignment.MiddleCenter;
            approvalIndicatorLabel.Location = new Point(12, 352);
            approvalIndicatorLabel.Size = new Size(306, 22);

            refreshQrBtn = CreateStyledButton(
                "Refresh QR Code",
                new Point(22, 386),
                new Size(286, 36),
                Color.FromArgb(23, 32, 48),
                Color.White,
                Color.FromArgb(51, 65, 85)
            );
            refreshQrBtn.Click += (s, e) =>
            {
                PostEndpoint("/api/local/pairing/new-qr", "{}");
                PollBackendState();
            };

            openBrowserBtn = CreateStyledButton(
                "Open Web Dashboard in Browser",
                new Point(22, 432),
                new Size(286, 40),
                Color.FromArgb(14, 116, 144),
                Color.White,
                Color.FromArgb(6, 182, 212)
            );
            openBrowserBtn.Click += (s, e) => Process.Start(currentLanUrl);

            qrGroup.Controls.Add(qrBox);
            qrGroup.Controls.Add(urlLabel);
            qrGroup.Controls.Add(ifaceLabel);
            qrGroup.Controls.Add(pairingCodeLabel);
            qrGroup.Controls.Add(approvalIndicatorLabel);
            qrGroup.Controls.Add(refreshQrBtn);
            qrGroup.Controls.Add(openBrowserBtn);

            // Right Column Top: Active Remote Sessions & Paired Devices
            GroupBox sessionsGroup = new GroupBox();
            sessionsGroup.Text = " Active Remote Sessions & Trusted Devices ";
            sessionsGroup.ForeColor = Color.FromArgb(148, 163, 184);
            sessionsGroup.Location = new Point(366, 82);
            sessionsGroup.Size = new Size(480, 310);

            activeSessionsHeader = new Label();
            activeSessionsHeader.Text = "Connected Active Sessions (0):";
            activeSessionsHeader.Font = new Font("Segoe UI Semibold", 9f, FontStyle.Bold);
            activeSessionsHeader.ForeColor = Color.FromArgb(52, 211, 153);
            activeSessionsHeader.Location = new Point(16, 22);
            activeSessionsHeader.Size = new Size(300, 18);

            activeSessionsList = new ListBox();
            activeSessionsList.Location = new Point(16, 44);
            activeSessionsList.Size = new Size(448, 72);
            activeSessionsList.BackColor = Color.FromArgb(15, 21, 32);
            activeSessionsList.ForeColor = Color.FromArgb(226, 232, 240);
            activeSessionsList.BorderStyle = BorderStyle.FixedSingle;
            activeSessionsList.Font = new Font("Consolas", 9f, FontStyle.Regular);

            disconnectSelectedBtn = CreateStyledButton(
                "Disconnect Selected Session",
                new Point(16, 122),
                new Size(218, 32),
                Color.FromArgb(153, 27, 27),
                Color.White,
                Color.FromArgb(239, 68, 68)
            );
            disconnectSelectedBtn.Click += (s, e) =>
            {
                int idx = activeSessionsList.SelectedIndex;
                if (idx >= 0 && idx < activeSessionDeviceIds.Count)
                {
                    string did = activeSessionDeviceIds[idx];
                    SendControlCommand("{\"action\":\"disconnect_device\",\"device_id\":\"" + did + "\"}");
                }
                else if (activeSessionDeviceIds.Count > 0)
                {
                    string did = activeSessionDeviceIds[0];
                    SendControlCommand("{\"action\":\"disconnect_device\",\"device_id\":\"" + did + "\"}");
                }
                else
                {
                    SendControlCommand("{\"action\":\"disconnect_all\"}");
                }
            };

            disconnectAllBtn = CreateStyledButton(
                "Disconnect All Active Sessions",
                new Point(246, 122),
                new Size(218, 32),
                Color.FromArgb(30, 41, 59),
                Color.FromArgb(248, 113, 113),
                Color.FromArgb(127, 29, 29)
            );
            disconnectAllBtn.Click += (s, e) => SendControlCommand("{\"action\":\"disconnect_all\"}");

            trustedDevicesHeader = new Label();
            trustedDevicesHeader.Text = "Paired & Trusted Mobile Devices (Preserved Across Disconnects):";
            trustedDevicesHeader.Font = new Font("Segoe UI Semibold", 9f, FontStyle.Bold);
            trustedDevicesHeader.ForeColor = Color.FromArgb(148, 163, 184);
            trustedDevicesHeader.Location = new Point(16, 164);
            trustedDevicesHeader.Size = new Size(440, 18);

            trustedDevicesList = new ListBox();
            trustedDevicesList.Location = new Point(16, 186);
            trustedDevicesList.Size = new Size(448, 72);
            trustedDevicesList.BackColor = Color.FromArgb(15, 21, 32);
            trustedDevicesList.ForeColor = Color.FromArgb(226, 232, 240);
            trustedDevicesList.BorderStyle = BorderStyle.FixedSingle;
            trustedDevicesList.Font = new Font("Consolas", 9f, FontStyle.Regular);

            Button disconnectTrustedBtn = CreateStyledButton(
                "Disconnect Device Session",
                new Point(16, 264),
                new Size(218, 32),
                Color.FromArgb(23, 32, 48),
                Color.FromArgb(251, 191, 36),
                Color.FromArgb(180, 83, 9)
            );
            disconnectTrustedBtn.Click += (s, e) =>
            {
                int idx = trustedDevicesList.SelectedIndex;
                if (idx >= 0 && idx < trustedDeviceIds.Count)
                {
                    string did = trustedDeviceIds[idx];
                    SendControlCommand("{\"action\":\"disconnect_device\",\"device_id\":\"" + did + "\"}");
                }
            };

            revokeSelectedBtn = CreateStyledButton(
                "Revoke / Forget Paired Device",
                new Point(246, 264),
                new Size(218, 32),
                Color.FromArgb(69, 10, 10),
                Color.FromArgb(252, 165, 165),
                Color.FromArgb(185, 28, 28)
            );
            revokeSelectedBtn.Click += (s, e) =>
            {
                int idx = trustedDevicesList.SelectedIndex;
                if (idx >= 0 && idx < trustedDeviceIds.Count)
                {
                    string did = trustedDeviceIds[idx];
                    SendControlCommand("{\"action\":\"revoke_device\",\"device_id\":\"" + did + "\"}");
                }
            };

            sessionsGroup.Controls.Add(activeSessionsHeader);
            sessionsGroup.Controls.Add(activeSessionsList);
            sessionsGroup.Controls.Add(disconnectSelectedBtn);
            sessionsGroup.Controls.Add(disconnectAllBtn);
            sessionsGroup.Controls.Add(trustedDevicesHeader);
            sessionsGroup.Controls.Add(trustedDevicesList);
            sessionsGroup.Controls.Add(disconnectTrustedBtn);
            sessionsGroup.Controls.Add(revokeSelectedBtn);

            // Right Column Bottom: System Controls & Connection Activity Log
            GroupBox activityGroup = new GroupBox();
            activityGroup.Text = " System Controls & Live Connection Activity ";
            activityGroup.ForeColor = Color.FromArgb(148, 163, 184);
            activityGroup.Location = new Point(366, 402);
            activityGroup.Size = new Size(480, 182);

            pauseCheck = new CheckBox();
            pauseCheck.Text = "Pause Access";
            pauseCheck.Location = new Point(14, 24);
            pauseCheck.Size = new Size(112, 24);
            pauseCheck.ForeColor = Color.FromArgb(251, 191, 36);
            pauseCheck.Click += (s, e) =>
            {
                string val = pauseCheck.Checked ? "true" : "false";
                SendControlCommand("{\"action\":\"toggle_pause\",\"paused\":" + val + "}");
            };

            hideBannerCheck = new CheckBox();
            hideBannerCheck.Text = "Hide Top Banner";
            hideBannerCheck.Location = new Point(128, 24);
            hideBannerCheck.Size = new Size(124, 24);
            hideBannerCheck.ForeColor = Color.FromArgb(147, 197, 253);
            hideBannerCheck.Click += (s, e) =>
            {
                string val = hideBannerCheck.Checked ? "true" : "false";
                SendControlCommand("{\"action\":\"toggle_session_banner\",\"hidden\":" + val + "}");
            };

            autoStartCheck = new CheckBox();
            autoStartCheck.Text = "Auto-Start";
            autoStartCheck.Location = new Point(254, 24);
            autoStartCheck.Size = new Size(94, 24);
            autoStartCheck.ForeColor = Color.FromArgb(203, 213, 225);
            autoStartCheck.Click += (s, e) =>
            {
                string val = autoStartCheck.Checked ? "true" : "false";
                SendControlCommand("{\"action\":\"set_auto_start\",\"enable\":" + val + "}");
            };

            restartServiceBtn = CreateStyledButton(
                "Restart Service",
                new Point(352, 20),
                new Size(112, 28),
                Color.FromArgb(23, 32, 48),
                Color.FromArgb(56, 189, 248),
                Color.FromArgb(14, 165, 233)
            );
            restartServiceBtn.Click += (s, e) => SendControlCommand("{\"action\":\"restart_service\"}");

            activityLogList = new ListBox();
            activityLogList.Location = new Point(16, 56);
            activityLogList.Size = new Size(448, 112);
            activityLogList.BackColor = Color.FromArgb(15, 21, 32);
            activityLogList.ForeColor = Color.FromArgb(148, 163, 184);
            activityLogList.BorderStyle = BorderStyle.FixedSingle;
            activityLogList.Font = new Font("Consolas", 8.25f, FontStyle.Regular);

            activityGroup.Controls.Add(pauseCheck);
            activityGroup.Controls.Add(hideBannerCheck);
            activityGroup.Controls.Add(autoStartCheck);
            activityGroup.Controls.Add(restartServiceBtn);
            activityGroup.Controls.Add(activityLogList);

            this.Controls.Add(topBar);
            this.Controls.Add(qrGroup);
            this.Controls.Add(sessionsGroup);
            this.Controls.Add(activityGroup);

            this.FormClosing += (s, e) =>
            {
                if (e.CloseReason == CloseReason.UserClosing)
                {
                    e.Cancel = true;
                    this.Hide();
                }
            };
        }

        private void BuildTray()
        {
            trayMenu = new ContextMenuStrip();
            trayMenu.Items.Add("Open NexusPC Management Console", null, (s, e) => { this.Show(); this.BringToFront(); });
            trayMenu.Items.Add("Open Web Dashboard in Browser", null, (s, e) => Process.Start(currentLanUrl));
            trayMenu.Items.Add(new ToolStripSeparator());
            trayMenu.Items.Add("Refresh QR Code", null, (s, e) => PostEndpoint("/api/local/pairing/new-qr", "{}"));
            trayMenu.Items.Add("Show / Hide Top Session Banner", null, (s, e) => SendControlCommand("{\"action\":\"toggle_session_banner\"}"));
            trayMenu.Items.Add("Disconnect All Active Sessions", null, (s, e) => SendControlCommand("{\"action\":\"disconnect_all\"}"));
            trayMenu.Items.Add("Pause / Resume Remote Access", null, (s, e) => SendControlCommand("{\"action\":\"toggle_pause\"}"));
            trayMenu.Items.Add("Restart Companion Subsystems", null, (s, e) => SendControlCommand("{\"action\":\"restart_service\"}"));
            trayMenu.Items.Add(new ToolStripSeparator());
            trayMenu.Items.Add("Exit Companion Tray", null, (s, e) =>
            {
                trayIcon.Visible = false;
                if (sessionBanner != null) sessionBanner.Close();
                Application.Exit();
            });

            trayIcon = new NotifyIcon();
            trayIcon.Text = "NexusPC Companion — Management & QR Console";
            trayIcon.Icon = this.Icon;
            trayIcon.ContextMenuStrip = trayMenu;
            trayIcon.Visible = true;
            trayIcon.DoubleClick += (s, e) => { this.Show(); this.BringToFront(); };
        }

        private void SendControlCommand(string jsonBody)
        {
            PostEndpoint("/api/local/control", jsonBody);
            PollBackendState();
        }

        private string PostEndpoint(string path, string jsonBody)
        {
            try
            {
                using (WebClient wc = new WebClient())
                {
                    wc.Proxy = null;
                    wc.Headers[HttpRequestHeader.ContentType] = "application/json";
                    wc.Encoding = Encoding.UTF8;
                    return wc.UploadString(apiBase + path, "POST", jsonBody);
                }
            }
            catch
            {
                return null;
            }
        }

        private void PollBackendState()
        {
            try
            {
                string raw;
                using (WebClient wc = new WebClient())
                {
                    wc.Proxy = null;
                    wc.Encoding = Encoding.UTF8;
                    raw = wc.DownloadString(apiBase + "/api/local/dashboard");
                }

                Dictionary<string, object> data = json.Deserialize<Dictionary<string, object>>(raw);
                string pcName = Convert.ToString(data["pc_name"]);
                string lanIp = Convert.ToString(data["lan_ip"]);
                int port = Convert.ToInt32(data["http_port"]);
                bool paused = Convert.ToBoolean(data["remote_access_paused"]);
                bool hideBanner = data.ContainsKey("hide_session_banner") && Convert.ToBoolean(data["hide_session_banner"]);
                bool autoStart = Convert.ToBoolean(data["auto_start_windows"]);

                currentLanUrl = "http://" + lanIp + ":" + port;
                urlLabel.Text = currentLanUrl;

                if (data.ContainsKey("active_interface") && data["active_interface"] is Dictionary<string, object>)
                {
                    var iface = (Dictionary<string, object>)data["active_interface"];
                    string iname = Convert.ToString(iface["name"]);
                    string itype = Convert.ToString(iface["adapter_type"]);
                    ifaceLabel.Text = "Adapter: " + iname + " (" + itype + " • " + lanIp + ")";
                }

                pauseCheck.Checked = paused;
                hideBannerCheck.Checked = hideBanner;
                autoStartCheck.Checked = autoStart;

                // Update QR & Pairing Code
                if (data.ContainsKey("pairing_session") && data["pairing_session"] is Dictionary<string, object>)
                {
                    var ps = (Dictionary<string, object>)data["pairing_session"];
                    string code = Convert.ToString(ps["pairing_code"]);
                    int ttl = Convert.ToInt32(ps["ttl_seconds"]);
                    pairingCodeLabel.Text = "PIN: " + code + "  |  Expires in " + ttl + "s";

                    if (ps.ContainsKey("qr_image_base64"))
                    {
                        string b64 = Convert.ToString(ps["qr_image_base64"]);
                        int comma = b64.IndexOf(",");
                        if (comma >= 0) b64 = b64.Substring(comma + 1);
                        byte[] imgBytes = Convert.FromBase64String(b64);
                        using (MemoryStream ms = new MemoryStream(imgBytes))
                        {
                            qrBox.Image = Image.FromStream(ms);
                        }
                    }
                }

                // Update Active Sessions List
                int activeCount = 0;
                if (data.ContainsKey("active_sessions") && data["active_sessions"] is ArrayList)
                {
                    ArrayList act = (ArrayList)data["active_sessions"];
                    activeCount = act.Count;
                    activeSessionsHeader.Text = "Connected Active Sessions (" + activeCount + "):";

                    StringBuilder sigBuilder = new StringBuilder();
                    foreach (object item in act)
                    {
                        var s = (Dictionary<string, object>)item;
                        sigBuilder.Append(Convert.ToString(s["device_id"])).Append(":");
                        sigBuilder.Append(Convert.ToString(s["streaming_desktop"])).Append("|");
                    }
                    string newSig = sigBuilder.ToString();
                    if (newSig != lastActiveSignature)
                    {
                        lastActiveSignature = newSig;
                        activeSessionsList.Items.Clear();
                        activeSessionDeviceIds.Clear();
                        if (act.Count == 0)
                        {
                            activeSessionsList.Items.Add("No active mobile sessions. Waiting for connection...");
                        }
                        else
                        {
                            foreach (object item in act)
                            {
                                var s = (Dictionary<string, object>)item;
                                string did = Convert.ToString(s["device_id"]);
                                string dname = Convert.ToString(s["device_name"]);
                                string mode = Convert.ToString(s["connection_mode"]);
                                string ip = Convert.ToString(s["ip_address"]);
                                bool streaming = s.ContainsKey("streaming_desktop") && Convert.ToBoolean(s["streaming_desktop"]);
                                activeSessionDeviceIds.Add(did);
                                activeSessionsList.Items.Add(
                                    "● " + dname + " [" + mode + " • " + ip + "]" + (streaming ? " (Streaming)" : "")
                                );
                            }
                        }
                    }

                    if (act.Count > 0 && !paused && !hideBanner)
                    {
                        var first = (Dictionary<string, object>)act[0];
                        string dname = Convert.ToString(first["device_name"]);
                        string mode = Convert.ToString(first["connection_mode"]);
                        sessionBanner.UpdateSessionText("● ACTIVE REMOTE SESSION: " + dname + " (" + mode + ")");
                        if (!sessionBanner.Visible) sessionBanner.Show();
                    }
                    else
                    {
                        if (sessionBanner.Visible) sessionBanner.Hide();
                    }
                }

                if (paused)
                {
                    statusBadge.Text = "⏸ PAUSED — " + pcName + " (" + lanIp + ":" + port + ")";
                    statusBadge.ForeColor = Color.FromArgb(251, 191, 36);
                }
                else
                {
                    statusBadge.Text = "● ONLINE — " + pcName + "  |  " + activeCount + " Active Session(s)";
                    statusBadge.ForeColor = Color.FromArgb(16, 185, 129);
                }

                // Update Trusted Devices List (reflecting CONNECTED vs DISCONNECTED state)
                if (data.ContainsKey("trusted_devices") && data["trusted_devices"] is ArrayList)
                {
                    ArrayList devs = (ArrayList)data["trusted_devices"];
                    StringBuilder tSig = new StringBuilder();
                    foreach (object item in devs)
                    {
                        var d = (Dictionary<string, object>)item;
                        bool online = d.ContainsKey("is_online") && Convert.ToBoolean(d["is_online"]);
                        bool sessAct = d.ContainsKey("session_active") && Convert.ToBoolean(d["session_active"]);
                        tSig.Append(Convert.ToString(d["device_id"])).Append(":").Append(online).Append(":").Append(sessAct).Append("|");
                    }
                    string newTSig = tSig.ToString();
                    if (newTSig != lastTrustedSignature)
                    {
                        lastTrustedSignature = newTSig;
                        int prevSelected = trustedDevicesList.SelectedIndex;
                        trustedDevicesList.Items.Clear();
                        trustedDeviceIds.Clear();
                        foreach (object item in devs)
                        {
                            var d = (Dictionary<string, object>)item;
                            string did = Convert.ToString(d["device_id"]);
                            string dname = Convert.ToString(d["device_name"]);
                            string plat = Convert.ToString(d["platform"]);
                            bool online = d.ContainsKey("is_online") && Convert.ToBoolean(d["is_online"]);
                            string stateTag = online ? "[CONNECTED]" : "[PAIRED • DISCONNECTED]";
                            trustedDeviceIds.Add(did);
                            trustedDevicesList.Items.Add(stateTag + " " + dname + " (" + plat + ")");
                        }
                        if (prevSelected >= 0 && prevSelected < trustedDevicesList.Items.Count)
                        {
                            trustedDevicesList.SelectedIndex = prevSelected;
                        }
                    }
                }

                // Update Recent Audit / Connection Activity Log
                if (data.ContainsKey("recent_audit_logs") && data["recent_audit_logs"] is ArrayList)
                {
                    ArrayList logs = (ArrayList)data["recent_audit_logs"];
                    string topTs = logs.Count > 0 ? Convert.ToString(((Dictionary<string, object>)logs[0])["timestamp"]) : "";
                    if (topTs != lastActivitySignature)
                    {
                        lastActivitySignature = topTs;
                        activityLogList.Items.Clear();
                        int maxItems = Math.Min(logs.Count, 12);
                        for (int i = 0; i < maxItems; i++)
                        {
                            var lg = (Dictionary<string, object>)logs[i];
                            string op = Convert.ToString(lg["operation"]);
                            string st = Convert.ToString(lg["status"]);
                            string det = Convert.ToString(lg["details"]);
                            activityLogList.Items.Add("[" + st + "] " + op + " — " + det);
                        }
                    }
                }

                // Check Pending Pairing Approvals and prompt PC user
                if (data.ContainsKey("pending_approvals") && data["pending_approvals"] is ArrayList)
                {
                    ArrayList pending = (ArrayList)data["pending_approvals"];
                    if (pending.Count > 0)
                    {
                        var firstReq = (Dictionary<string, object>)pending[0];
                        approvalIndicatorLabel.Text = "⚠ AWAITING APPROVAL: " + Convert.ToString(firstReq["device_name"]) + " (PIN " + Convert.ToString(firstReq["verification_pin"]) + ")";
                        approvalIndicatorLabel.ForeColor = Color.FromArgb(251, 191, 36);
                    }
                    else
                    {
                        approvalIndicatorLabel.Text = "✓ Ready to Scan with Smartphone Camera";
                        approvalIndicatorLabel.ForeColor = Color.FromArgb(52, 211, 153);
                    }

                    foreach (object item in pending)
                    {
                        var req = (Dictionary<string, object>)item;
                        string reqId = Convert.ToString(req["request_id"]);
                        if (!promptedRequests.Contains(reqId))
                        {
                            promptedRequests.Add(reqId);
                            string dname = Convert.ToString(req["device_name"]);
                            string plat = Convert.ToString(req["platform"]);
                            string ip = Convert.ToString(req["ip_address"]);
                            string pin = Convert.ToString(req["verification_pin"]);

                            DialogResult dr = MessageBox.Show(
                                "A smartphone scanned your QR code and is requesting permission to pair:\n\n" +
                                "Device: " + dname + " (" + plat + ")\n" +
                                "IP Address: " + ip + "\n" +
                                "Verification PIN: " + pin + "\n\n" +
                                "Do you want to APPROVE remote control access for this device?",
                                "NexusPC Companion — Approve QR Smartphone Pairing?",
                                MessageBoxButtons.YesNo,
                                MessageBoxIcon.Warning,
                                MessageBoxDefaultButton.Button1,
                                MessageBoxOptions.DefaultDesktopOnly
                            );

                            string approveBool = (dr == DialogResult.Yes) ? "true" : "false";
                            PostEndpoint(
                                "/api/local/pairing/resolve",
                                "{\"request_id\":\"" + reqId + "\",\"approve\":" + approveBool + "}"
                            );
                        }
                    }
                }
            }
            catch
            {
                statusBadge.Text = "● Companion Service Offline — Reconnecting...";
                statusBadge.ForeColor = Color.FromArgb(239, 68, 68);
                if (sessionBanner != null && sessionBanner.Visible) sessionBanner.Hide();
            }
        }
    }

    static class Program
    {
        [STAThread]
        static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            CompanionControlForm form = new CompanionControlForm();
            bool minimized = false;
            foreach (string a in args)
            {
                if (a == "--minimized" || a == "-m") minimized = true;
            }
            if (!minimized)
            {
                form.Show();
            }
            Application.Run();
        }
    }
}

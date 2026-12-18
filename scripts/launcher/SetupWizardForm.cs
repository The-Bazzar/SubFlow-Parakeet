using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

namespace SubFlowParakeetLauncher
{
    internal sealed class SetupWizardForm : Form
    {
        private readonly string _projectRoot;
        private readonly string _selfExePath;
        private readonly bool _alreadyInstalled;

        // Palette (M3 Light matching SubFlow Parakeet Desktop Workbench)
        private static readonly Color BgCanvas = Color.FromArgb(245, 247, 251);
        private static readonly Color BgCard = Color.White;
        private static readonly Color BgCardSelected = Color.FromArgb(232, 240, 254);
        private static readonly Color BgCardHover = Color.FromArgb(240, 244, 250);
        private static readonly Color BorderSubtle = Color.FromArgb(218, 223, 232);
        private static readonly Color AccentBlue = Color.FromArgb(26, 115, 232);
        private static readonly Color AccentBlueHover = Color.FromArgb(21, 93, 194);
        private static readonly Color AccentOk = Color.FromArgb(24, 128, 56);
        private static readonly Color AccentOkBg = Color.FromArgb(230, 244, 234);
        private static readonly Color AccentWarn = Color.FromArgb(180, 83, 9);
        private static readonly Color AccentDanger = Color.FromArgb(197, 34, 31);
        private static readonly Color TextPrimary = Color.FromArgb(31, 35, 41);
        private static readonly Color TextSecondary = Color.FromArgb(95, 99, 104);
        private static readonly Color ConsoleBg = Color.FromArgb(24, 28, 36);
        private static readonly Color ConsoleFg = Color.FromArgb(226, 232, 240);

        private static readonly Regex AnsiRe = new Regex(@"\x1B\[[0-9;?]*[A-Za-z]", RegexOptions.Compiled);
        private static readonly Regex StepRe = new Regex(@">>>\s*(\d+)/(\d+)\s*(.+)$", RegexOptions.Compiled);
        private static readonly Regex CudaRe = new Regex(@"CUDA(?:\s+[A-Z0-9_-]+)?\s+Version:\s*(\d+)\.(\d+)", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private string _selectedProfile = "recommended";
        private readonly Dictionary<string, Panel> _profileCards = new Dictionary<string, Panel>();
        private readonly Dictionary<string, Label> _profileTitles = new Dictionary<string, Label>();
        private readonly Dictionary<string, Label> _profileBadges = new Dictionary<string, Label>();

        private Label _hwBannerLabel;
        private Panel _hwBannerPanel;
        private Panel _optionsPanel;
        private CheckBox _chkMirrorCn;
        private CheckBox _chkShortcut;
        private CheckBox _chkMpv;
        private CheckBox _chkMfa;

        private Panel _progressPanel;
        private Label _stageLabel;
        private Label _percentLabel;
        private FlatProgressBar _progressBar;
        private TextBox _logBox;

        private Button _btnPrimary;
        private Button _btnSecondary;
        private Button _btnCopyLog;

        private Process _runningProc;
        private volatile bool _isInstalling;
        private volatile bool _installSucceeded;
        private volatile bool _cancelRequested;
        private readonly StringBuilder _logBuffer = new StringBuilder();

        public bool LaunchAppAfterClose { get; private set; }

        [DllImport("dwmapi.dll", PreserveSig = true)]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        public SetupWizardForm(string projectRoot, string selfExePath, bool alreadyInstalled)
        {
            _projectRoot = projectRoot;
            _selfExePath = selfExePath;
            _alreadyInstalled = alreadyInstalled;

            SuspendLayout();
            DoubleBuffered = true;
            Text = "SubFlow Parakeet · 烤肉工作台 安装向导";
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            BackColor = BgCanvas;
            ForeColor = TextPrimary;
            Font = new Font("Microsoft YaHei UI", 9.5F, FontStyle.Regular, GraphicsUnit.Point);

            TryLoadIcon();
            BuildUi();

            AutoScaleDimensions = new SizeF(96F, 96F);
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(760, 620);
            ResumeLayout(false);
            PerformLayout();

            Shown += OnWizardShown;
            FormClosing += OnWizardClosing;
        }

        private void TryLoadIcon()
        {
            try
            {
                string icoPath = Path.Combine(_projectRoot, "assets", "app.ico");
                if (File.Exists(icoPath))
                {
                    Icon = new Icon(icoPath);
                    return;
                }
                if (File.Exists(_selfExePath))
                {
                    Icon = Icon.ExtractAssociatedIcon(_selfExePath);
                }
            }
            catch
            {
                // Ignore icon load failures.
            }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            try
            {
                int lightMode = 0;
                DwmSetWindowAttribute(Handle, 20, ref lightMode, sizeof(int));
                int captionColor = (BgCanvas.B << 16) | (BgCanvas.G << 8) | BgCanvas.R;
                DwmSetWindowAttribute(Handle, 35, ref captionColor, sizeof(int));
            }
            catch
            {
                // Best-effort on Windows 11.
            }
        }

        private void BuildUi()
        {
            // ── Header ──
            var headerPanel = new Panel
            {
                Location = new Point(28, 20),
                Size = new Size(704, 62),
                BackColor = BgCanvas,
            };

            var iconBox = new PictureBox
            {
                Location = new Point(0, 6),
                Size = new Size(44, 44),
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.Transparent,
            };
            if (Icon != null)
            {
                iconBox.Image = Icon.ToBitmap();
            }

            var titleLbl = new Label
            {
                Text = "SubFlow Parakeet · 烤肉工作台",
                Font = new Font("Microsoft YaHei UI", 14.5F, FontStyle.Bold),
                ForeColor = TextPrimary,
                AutoSize = true,
                Location = new Point(56, 4),
            };

            var subLbl = new Label
            {
                Text = _alreadyInstalled
                    ? "重新配置或修复本机运行环境（不会覆盖已有 .env 密钥与工作区数据）"
                    : "首次运行初始化 — 自动匹配本机显卡与系统环境，全程图形化完成安装",
                Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Regular),
                ForeColor = TextSecondary,
                AutoSize = true,
                Location = new Point(58, 34),
            };

            headerPanel.Controls.Add(iconBox);
            headerPanel.Controls.Add(titleLbl);
            headerPanel.Controls.Add(subLbl);
            Controls.Add(headerPanel);

            // ── Hardware Detection Banner ──
            _hwBannerPanel = new Panel
            {
                Location = new Point(28, 88),
                Size = new Size(704, 40),
                BackColor = BgCardSelected,
            };
            _hwBannerPanel.Paint += (s, ev) => DrawBorder(ev.Graphics, _hwBannerPanel.ClientRectangle, Color.FromArgb(196, 218, 250), 1);

            _hwBannerLabel = new Label
            {
                Text = "正在探测本机硬件（GPU / CUDA 驱动 / CPU / 内存）…",
                Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Regular),
                ForeColor = Color.FromArgb(23, 78, 166),
                Location = new Point(14, 10),
                Size = new Size(676, 22),
            };
            _hwBannerPanel.Controls.Add(_hwBannerLabel);
            Controls.Add(_hwBannerPanel);

            // ── Options Area (Profile Cards + Checkboxes) ──
            _optionsPanel = new Panel
            {
                Location = new Point(28, 140),
                Size = new Size(704, 396),
                BackColor = BgCanvas,
            };

            var sec1 = new Label
            {
                Text = "1. 选择安装档位",
                Font = new Font("Microsoft YaHei UI", 10F, FontStyle.Bold),
                ForeColor = TextPrimary,
                AutoSize = true,
                Location = new Point(0, 0),
            };
            _optionsPanel.Controls.Add(sec1);

            var profiles = new[]
            {
                new { Key = "recommended", Title = "推荐标准版", Badge = "推荐", Desc = "原生桌面工作台 + Parakeet ONNX（自动匹配 GPU/CPU）+ FFmpeg / yt-dlp", X = 0, Y = 28 },
                new { Key = "lite", Title = "轻量极速版", Badge = "约 600 MB", Desc = "桌面工作台 + Parakeet CPU int8 量化，跳过 4 GB PyTorch，轻薄本秒装", X = 358, Y = 28 },
                new { Key = "full", Title = "完整全能版", Badge = "全功能", Desc = "桌面 + Parakeet + WhisperX/PyTorch（按驱动选 CUDA）+ 英文 MFA 对轴", X = 0, Y = 128 },
                new { Key = "headless", Title = "纯命令行 / 后台版", Badge = "无界面", Desc = "仅安装 CLI 与后台流水线，跳过 PySide6 桌面组件，适合服务器环境", X = 358, Y = 128 },
            };

            foreach (var p in profiles)
            {
                Panel card = CreateProfileCard(p.Key, p.Title, p.Badge, p.Desc, new Point(p.X, p.Y), new Size(346, 90));
                _optionsPanel.Controls.Add(card);
            }

            var sec2 = new Label
            {
                Text = "2. 网络与附加组件",
                Font = new Font("Microsoft YaHei UI", 10F, FontStyle.Bold),
                ForeColor = TextPrimary,
                AutoSize = true,
                Location = new Point(0, 234),
            };
            _optionsPanel.Controls.Add(sec2);

            var checkCard = new Panel
            {
                Location = new Point(0, 262),
                Size = new Size(704, 122),
                BackColor = BgCard,
            };
            checkCard.Paint += (s, ev) => DrawBorder(ev.Graphics, checkCard.ClientRectangle, BorderSubtle, 1);

            _chkMirrorCn = new CheckBox
            {
                Text = "启用国内下载加速镜像（清华 PyPI + hf-mirror，国内网络推荐勾选）",
                Checked = true,
                AutoSize = true,
                Location = new Point(16, 14),
                ForeColor = TextPrimary,
            };
            _chkShortcut = new CheckBox
            {
                Text = "创建桌面快捷方式（烤肉工作台 (Parakeet)）",
                Checked = true,
                AutoSize = true,
                Location = new Point(16, 42),
                ForeColor = TextPrimary,
            };
            _chkMpv = new CheckBox
            {
                Text = "同时安装 mpv 播放器（用于在字幕审校页双击时间轴定位起播）",
                Checked = false,
                AutoSize = true,
                Location = new Point(16, 70),
                ForeColor = TextPrimary,
            };
            _chkMfa = new CheckBox
            {
                Text = "同时安装英文 MFA 声学对轴运行时（需额外下载，可稍后在应用内安装）",
                Checked = false,
                AutoSize = true,
                Location = new Point(16, 96),
                ForeColor = TextSecondary,
            };

            checkCard.Controls.Add(_chkMirrorCn);
            checkCard.Controls.Add(_chkShortcut);
            checkCard.Controls.Add(_chkMpv);
            checkCard.Controls.Add(_chkMfa);
            _optionsPanel.Controls.Add(checkCard);

            Controls.Add(_optionsPanel);

            // ── Progress & Live Log Panel (hidden until install starts) ──
            _progressPanel = new Panel
            {
                Location = new Point(28, 140),
                Size = new Size(704, 396),
                BackColor = BgCanvas,
                Visible = false,
            };

            _stageLabel = new Label
            {
                Text = "正在准备安装环境…",
                Font = new Font("Microsoft YaHei UI", 10F, FontStyle.Bold),
                ForeColor = TextPrimary,
                Location = new Point(0, 2),
                Size = new Size(610, 24),
            };
            _percentLabel = new Label
            {
                Text = "0%",
                Font = new Font("Consolas", 10F, FontStyle.Bold),
                ForeColor = AccentBlue,
                TextAlign = ContentAlignment.MiddleRight,
                Location = new Point(620, 2),
                Size = new Size(84, 24),
            };

            _progressBar = new FlatProgressBar
            {
                Location = new Point(0, 34),
                Size = new Size(704, 12),
                Value = 5,
            };

            var logCard = new Panel
            {
                Location = new Point(0, 58),
                Size = new Size(704, 336),
                BackColor = ConsoleBg,
                Padding = new Padding(10),
            };
            _logBox = new TextBox
            {
                Dock = DockStyle.Fill,
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                BorderStyle = BorderStyle.None,
                BackColor = ConsoleBg,
                ForeColor = ConsoleFg,
                Font = new Font("Consolas", 9F, FontStyle.Regular),
                WordWrap = true,
            };
            logCard.Controls.Add(_logBox);

            _progressPanel.Controls.Add(_stageLabel);
            _progressPanel.Controls.Add(_percentLabel);
            _progressPanel.Controls.Add(_progressBar);
            _progressPanel.Controls.Add(logCard);
            Controls.Add(_progressPanel);

            // ── Bottom Action Bar ──
            var divider = new Panel
            {
                Location = new Point(0, 550),
                Size = new Size(760, 1),
                BackColor = BorderSubtle,
            };
            Controls.Add(divider);

            var pathHint = new Label
            {
                Text = "安装目录：" + _projectRoot,
                Font = new Font("Microsoft YaHei UI", 8.5F, FontStyle.Regular),
                ForeColor = TextSecondary,
                Location = new Point(28, 574),
                Size = new Size(340, 22),
                AutoEllipsis = true,
            };
            Controls.Add(pathHint);

            _btnCopyLog = CreateFlatButton("复制日志", false);
            _btnCopyLog.Location = new Point(378, 566);
            _btnCopyLog.Size = new Size(92, 36);
            _btnCopyLog.Visible = false;
            _btnCopyLog.Click += (s, ev) =>
            {
                try
                {
                    Clipboard.SetText(_logBuffer.ToString());
                    _btnCopyLog.Text = "已复制";
                }
                catch
                {
                    // Ignore clipboard lock errors.
                }
            };
            Controls.Add(_btnCopyLog);

            _btnSecondary = CreateFlatButton("取消", false);
            _btnSecondary.Location = new Point(480, 566);
            _btnSecondary.Size = new Size(92, 36);
            _btnSecondary.Click += OnSecondaryClick;
            Controls.Add(_btnSecondary);

            _btnPrimary = CreateFlatButton("开始一键安装", true);
            _btnPrimary.Location = new Point(582, 566);
            _btnPrimary.Size = new Size(150, 36);
            _btnPrimary.Click += OnPrimaryClick;
            Controls.Add(_btnPrimary);

            SelectProfile("recommended");
        }

        private Panel CreateProfileCard(string key, string title, string badge, string desc, Point loc, Size size)
        {
            var card = new Panel
            {
                Location = loc,
                Size = size,
                BackColor = BgCard,
                Cursor = Cursors.Hand,
                Tag = key,
            };

            card.Paint += (s, ev) =>
            {
                bool active = string.Equals(_selectedProfile, key, StringComparison.Ordinal);
                DrawBorder(ev.Graphics, card.ClientRectangle, active ? AccentBlue : BorderSubtle, active ? 2 : 1);
            };

            var lblTitle = new Label
            {
                Text = title,
                Font = new Font("Microsoft YaHei UI", 10F, FontStyle.Bold),
                ForeColor = TextPrimary,
                AutoSize = true,
                Location = new Point(14, 12),
                BackColor = Color.Transparent,
                Cursor = Cursors.Hand,
            };

            var lblBadge = new Label
            {
                Text = badge,
                Font = new Font("Microsoft YaHei UI", 8F, FontStyle.Bold),
                ForeColor = AccentBlue,
                BackColor = BgCardSelected,
                AutoSize = false,
                TextAlign = ContentAlignment.MiddleCenter,
                Size = new Size(72, 22),
                Location = new Point(260, 11),
                Cursor = Cursors.Hand,
            };

            var lblDesc = new Label
            {
                Text = desc,
                Font = new Font("Microsoft YaHei UI", 8.5F, FontStyle.Regular),
                ForeColor = TextSecondary,
                Location = new Point(14, 40),
                Size = new Size(318, 42),
                BackColor = Color.Transparent,
                Cursor = Cursors.Hand,
            };

            EventHandler clickHandler = (s, ev) => SelectProfile(key);
            card.Click += clickHandler;
            lblTitle.Click += clickHandler;
            lblBadge.Click += clickHandler;
            lblDesc.Click += clickHandler;

            card.MouseEnter += (s, ev) =>
            {
                if (!string.Equals(_selectedProfile, key, StringComparison.Ordinal))
                {
                    card.BackColor = BgCardHover;
                }
            };
            card.MouseLeave += (s, ev) =>
            {
                if (!string.Equals(_selectedProfile, key, StringComparison.Ordinal))
                {
                    card.BackColor = BgCard;
                }
            };

            card.Controls.Add(lblTitle);
            card.Controls.Add(lblBadge);
            card.Controls.Add(lblDesc);

            _profileCards[key] = card;
            _profileTitles[key] = lblTitle;
            _profileBadges[key] = lblBadge;
            return card;
        }

        private void SelectProfile(string key)
        {
            _selectedProfile = key;
            foreach (var kv in _profileCards)
            {
                bool active = string.Equals(kv.Key, key, StringComparison.Ordinal);
                kv.Value.BackColor = active ? BgCardSelected : BgCard;
                kv.Value.Invalidate();
                _profileTitles[kv.Key].ForeColor = active ? Color.FromArgb(23, 78, 166) : TextPrimary;
            }
            if (key == "full")
            {
                _chkMfa.Checked = true;
            }
            else if (key == "lite")
            {
                _chkMfa.Checked = false;
            }
            _chkShortcut.Enabled = key != "headless";
        }

        private Button CreateFlatButton(string text, bool primary)
        {
            var btn = new Button
            {
                Text = text,
                FlatStyle = FlatStyle.Flat,
                Cursor = Cursors.Hand,
                Font = new Font("Microsoft YaHei UI", 9.5F, primary ? FontStyle.Bold : FontStyle.Regular),
                BackColor = primary ? AccentBlue : BgCard,
                ForeColor = primary ? Color.White : TextPrimary,
            };
            btn.FlatAppearance.BorderSize = primary ? 0 : 1;
            btn.FlatAppearance.BorderColor = BorderSubtle;
            btn.FlatAppearance.MouseOverBackColor = primary ? AccentBlueHover : BgCardHover;
            return btn;
        }

        private static void DrawBorder(Graphics g, Rectangle rect, Color color, int width)
        {
            using (var pen = new Pen(color, width))
            {
                int half = width / 2;
                g.DrawRectangle(pen, half, half, rect.Width - width, rect.Height - width);
            }
        }

        private void OnWizardShown(object sender, EventArgs e)
        {
            ThreadPool.QueueUserWorkItem(_ => DetectHardwareAsync());
        }

        private void DetectHardwareAsync()
        {
            string gpuName = string.Empty;
            string cudaVer = string.Empty;
            int vramMb = 0;
            bool hasNvidia = false;

            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = "nvidia-smi",
                    Arguments = "--query-gpu=name,memory.total --format=csv,noheader,nounits",
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                };
                using (Process proc = Process.Start(psi))
                {
                    if (proc != null)
                    {
                        string outText = proc.StandardOutput.ReadToEnd().Trim();
                        proc.WaitForExit(3500);
                        if (proc.ExitCode == 0 && !string.IsNullOrEmpty(outText))
                        {
                            string[] parts = outText.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)[0].Split(',');
                            if (parts.Length >= 1)
                            {
                                gpuName = parts[0].Trim();
                                hasNvidia = !string.IsNullOrEmpty(gpuName);
                            }
                            if (parts.Length >= 2)
                            {
                                double parsed;
                                if (double.TryParse(parts[1].Trim(), out parsed))
                                {
                                    vramMb = (int)Math.Round(parsed);
                                }
                            }
                        }
                    }
                }

                if (hasNvidia)
                {
                    var psi2 = new ProcessStartInfo
                    {
                        FileName = "nvidia-smi",
                        UseShellExecute = false,
                        CreateNoWindow = true,
                        RedirectStandardOutput = true,
                        RedirectStandardError = true,
                    };
                    using (Process proc2 = Process.Start(psi2))
                    {
                        if (proc2 != null)
                        {
                            string header = proc2.StandardOutput.ReadToEnd();
                            proc2.WaitForExit(3500);
                            Match m = CudaRe.Match(header);
                            if (m.Success)
                            {
                                cudaVer = m.Groups[1].Value + "." + m.Groups[2].Value;
                            }
                        }
                    }
                }
            }
            catch
            {
                // nvidia-smi not installed -> CPU mode.
            }

            int cores = Environment.ProcessorCount;
            string summary;
            string recommendedKey;
            if (hasNvidia)
            {
                string vramPart = vramMb > 0 ? string.Format(" ({0:0.#} GB)", vramMb / 1024.0) : "";
                string cudaPart = !string.IsNullOrEmpty(cudaVer) ? " · CUDA " + cudaVer : "";
                summary = "已检测到硬件：" + gpuName + vramPart + cudaPart + " — 自动推荐「推荐标准版」GPU 加速";
                recommendedKey = "recommended";
            }
            else
            {
                summary = string.Format("已检测到硬件：CPU {0} 核（未发现 NVIDIA 显卡）— 自动推荐「轻量极速版」ONNX int8", cores);
                recommendedKey = "lite";
            }

            RunOnUi(() =>
            {
                _hwBannerLabel.Text = summary;
                if (!_isInstalling && !_installSucceeded)
                {
                    SelectProfile(recommendedKey);
                    if (_profileBadges.ContainsKey("recommended") && _profileBadges.ContainsKey("lite"))
                    {
                        _profileBadges["recommended"].Text = hasNvidia ? "本机推荐" : "标准版";
                        _profileBadges["lite"].Text = hasNvidia ? "约 600 MB" : "本机推荐";
                    }
                }
            });
        }

        private void OnPrimaryClick(object sender, EventArgs e)
        {
            if (_installSucceeded)
            {
                LaunchAppAfterClose = true;
                DialogResult = DialogResult.OK;
                Close();
                return;
            }

            if (_isInstalling)
            {
                return;
            }

            StartInstallation();
        }

        private void OnSecondaryClick(object sender, EventArgs e)
        {
            if (_isInstalling)
            {
                DialogResult ans = MessageBox.Show(
                    this,
                    "正在安装运行环境，确定要中止当前安装吗？",
                    "确认中止安装",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning
                );
                if (ans == DialogResult.Yes)
                {
                    _cancelRequested = true;
                    TryKillRunningProcess();
                }
                return;
            }

            LaunchAppAfterClose = false;
            DialogResult = DialogResult.Cancel;
            Close();
        }

        private void OnWizardClosing(object sender, FormClosingEventArgs e)
        {
            if (_isInstalling)
            {
                DialogResult ans = MessageBox.Show(
                    this,
                    "正在安装中，确定中止并关闭向导吗？",
                    "确认关闭",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning
                );
                if (ans != DialogResult.Yes)
                {
                    e.Cancel = true;
                    return;
                }
                _cancelRequested = true;
                TryKillRunningProcess();
            }
        }

        private void StartInstallation()
        {
            string setupPs1 = Path.Combine(_projectRoot, "scripts", "setup.ps1");
            if (!File.Exists(setupPs1))
            {
                MessageBox.Show(this, "未找到安装脚本：" + setupPs1, "无法安装", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            _isInstalling = true;
            _installSucceeded = false;
            _cancelRequested = false;
            _logBuffer.Clear();
            _logBox.Clear();

            _optionsPanel.Visible = false;
            _progressPanel.Visible = true;
            _btnCopyLog.Visible = true;
            _btnCopyLog.Text = "复制日志";
            _btnPrimary.Enabled = false;
            _btnPrimary.Text = "正在安装…";
            _btnSecondary.Text = "中止安装";
            _stageLabel.ForeColor = TextPrimary;
            _stageLabel.Text = "正在启动自适应安装脚本…";
            _progressBar.BarColor = AccentBlue;
            _progressBar.Value = 6;
            _percentLabel.Text = "6%";

            string profile = _selectedProfile;
            string mirror = _chkMirrorCn.Checked ? "cn" : "default";
            bool createShortcut = _chkShortcut.Checked && _chkShortcut.Enabled;
            bool installMpv = _chkMpv.Checked;
            bool installMfa = _chkMfa.Checked;

            ThreadPool.QueueUserWorkItem(_ => RunSetupWorker(setupPs1, profile, mirror, createShortcut, installMpv, installMfa));
        }

        private string ResolvePowerShellExe()
        {
            string[] candidates =
            {
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "PowerShell", "7", "pwsh.exe"),
                "pwsh.exe",
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "WindowsPowerShell", "v1.0", "powershell.exe"),
                "powershell.exe",
            };
            foreach (string c in candidates)
            {
                try
                {
                    if (Path.IsPathRooted(c))
                    {
                        if (File.Exists(c)) return c;
                    }
                    else
                    {
                        var probe = new ProcessStartInfo
                        {
                            FileName = "where",
                            Arguments = c,
                            UseShellExecute = false,
                            CreateNoWindow = true,
                            RedirectStandardOutput = true,
                        };
                        using (Process p = Process.Start(probe))
                        {
                            if (p != null)
                            {
                                string found = p.StandardOutput.ReadToEnd().Trim();
                                p.WaitForExit(2000);
                                if (p.ExitCode == 0 && !string.IsNullOrEmpty(found))
                                {
                                    return found.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)[0].Trim();
                                }
                            }
                        }
                    }
                }
                catch
                {
                    // Try next candidate.
                }
            }
            return "powershell.exe";
        }

        private void RunSetupWorker(string setupPs1, string profile, string mirror, bool createShortcut, bool installMpv, bool installMfa)
        {
            var args = new List<string>
            {
                "-NoProfile",
                "-ExecutionPolicy", "Bypass",
                "-File", setupPs1,
                "-Profile", profile,
                "-Mirror", mirror,
                "-NonInteractive",
                "-SkipLauncherBuild",
            };
            if (!createShortcut)
            {
                args.Add("-NoShortcut");
            }
            if (installMpv)
            {
                args.Add("-InstallMpv");
            }
            if (installMfa)
            {
                args.Add("-InstallMfa");
            }

            string psExe = ResolvePowerShellExe();
            AppendLog("[Wizard] PowerShell: " + psExe);
            AppendLog("[Wizard] 档位=" + profile + " | 镜像=" + mirror + " | 快捷方式=" + (createShortcut ? "是" : "否"));
            AppendLog("");

            int exitCode = -1;
            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = psExe,
                    Arguments = Program.JoinWindowsArgs(args),
                    WorkingDirectory = _projectRoot,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = new UTF8Encoding(false),
                    StandardErrorEncoding = new UTF8Encoding(false),
                };
                psi.EnvironmentVariables["PYTHONUTF8"] = "1";
                psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
                psi.EnvironmentVariables["NO_COLOR"] = "1";
                psi.EnvironmentVariables["CLICOLOR"] = "0";
                psi.EnvironmentVariables["SUBFLOW_LAUNCHER_EXE"] = _selfExePath;

                using (Process proc = new Process { StartInfo = psi })
                {
                    proc.OutputDataReceived += (s, ev) =>
                    {
                        if (ev.Data != null) HandleProcessLine(ev.Data);
                    };
                    proc.ErrorDataReceived += (s, ev) =>
                    {
                        if (ev.Data != null) HandleProcessLine(ev.Data);
                    };

                    _runningProc = proc;
                    proc.Start();
                    proc.BeginOutputReadLine();
                    proc.BeginErrorReadLine();
                    proc.WaitForExit();
                    exitCode = proc.ExitCode;
                }
            }
            catch (Exception ex)
            {
                AppendLog("[ERROR] 启动安装进程失败: " + ex.Message);
                exitCode = 1;
            }
            finally
            {
                _runningProc = null;
            }

            bool ok = (exitCode == 0) && !_cancelRequested;
            RunOnUi(() =>
            {
                _isInstalling = false;
                if (ok)
                {
                    _installSucceeded = true;
                    _progressBar.BarColor = AccentOk;
                    _progressBar.Value = 100;
                    _percentLabel.ForeColor = AccentOk;
                    _percentLabel.Text = "100%";
                    _stageLabel.ForeColor = AccentOk;
                    _stageLabel.Text = "安装完成！环境与语音引擎已就绪。";
                    _hwBannerPanel.BackColor = AccentOkBg;
                    _hwBannerLabel.ForeColor = AccentOk;
                    _hwBannerLabel.Text = "初始化成功 — 点击右下角按钮即可进入烤肉工作台（之后双击本程序将直接启动）";
                    _btnPrimary.Enabled = true;
                    _btnPrimary.Text = profile == "headless" ? "完成" : "立即启动烤肉工作台";
                    _btnSecondary.Text = "关闭";
                }
                else
                {
                    _installSucceeded = false;
                    _progressBar.BarColor = _cancelRequested ? AccentWarn : AccentDanger;
                    _stageLabel.ForeColor = _cancelRequested ? AccentWarn : AccentDanger;
                    _stageLabel.Text = _cancelRequested
                        ? "已中止安装，可调整选项后重新开始。"
                        : "安装未完成（退出码 " + exitCode + "），请查看下方日志或点击重试。";
                    _btnPrimary.Enabled = true;
                    _btnPrimary.Text = "返回重试";
                    _btnPrimary.Click -= OnPrimaryClick;
                    _btnPrimary.Click += OnRetryBackClick;
                    _btnSecondary.Text = "关闭";
                }
            });
        }

        private void OnRetryBackClick(object sender, EventArgs e)
        {
            _btnPrimary.Click -= OnRetryBackClick;
            _btnPrimary.Click += OnPrimaryClick;
            _progressPanel.Visible = false;
            _optionsPanel.Visible = true;
            _btnCopyLog.Visible = false;
            _btnPrimary.Text = "开始一键安装";
            _btnSecondary.Text = "取消";
        }

        private void HandleProcessLine(string rawLine)
        {
            string clean = AnsiRe.Replace(rawLine ?? string.Empty, string.Empty).TrimEnd();
            AppendLog(clean);

            Match stepMatch = StepRe.Match(clean);
            if (stepMatch.Success)
            {
                int cur, total;
                if (int.TryParse(stepMatch.Groups[1].Value, out cur) && int.TryParse(stepMatch.Groups[2].Value, out total) && total > 0)
                {
                    int pct = Math.Min(94, Math.Max(10, (int)Math.Round(((cur - 1) + 0.35) / total * 92.0)));
                    string desc = stepMatch.Groups[3].Value.Trim();
                    RunOnUi(() =>
                    {
                        _stageLabel.Text = string.Format("步骤 {0}/{1}：{2}", cur, total, desc);
                        _progressBar.Value = pct;
                        _percentLabel.Text = pct + "%";
                    });
                }
            }
            else if (clean.IndexOf("SubFlow Parakeet Doctor", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                RunOnUi(() =>
                {
                    _stageLabel.Text = "正在执行收尾硬件与环境体检 (doctor)…";
                    _progressBar.Value = 96;
                    _percentLabel.Text = "96%";
                });
            }
        }

        private void AppendLog(string line)
        {
            _logBuffer.AppendLine(line);
            RunOnUi(() =>
            {
                if (_logBox.TextLength > 60000)
                {
                    _logBox.Text = _logBox.Text.Substring(_logBox.TextLength - 30000);
                }
                _logBox.AppendText(line + Environment.NewLine);
                _logBox.SelectionStart = _logBox.TextLength;
                _logBox.ScrollToCaret();
            });
        }

        private void TryKillRunningProcess()
        {
            try
            {
                Process p = _runningProc;
                if (p != null && !p.HasExited)
                {
                    var killer = new ProcessStartInfo
                    {
                        FileName = "taskkill.exe",
                        Arguments = "/PID " + p.Id + " /T /F",
                        UseShellExecute = false,
                        CreateNoWindow = true,
                    };
                    Process.Start(killer);
                }
            }
            catch
            {
                // Ignore race conditions on exit.
            }
        }

        private void RunOnUi(Action action)
        {
            if (IsDisposed || !IsHandleCreated) return;
            try
            {
                if (InvokeRequired)
                {
                    BeginInvoke(action);
                }
                else
                {
                    action();
                }
            }
            catch
            {
                // Form closed during async callback.
            }
        }
    }

    internal sealed class FlatProgressBar : Control
    {
        private int _value;
        public Color TrackColor { get; set; }
        public Color BarColor { get; set; }

        public int Value
        {
            get { return _value; }
            set
            {
                int clamped = Math.Max(0, Math.Min(100, value));
                if (clamped != _value)
                {
                    _value = clamped;
                    Invalidate();
                }
            }
        }

        public FlatProgressBar()
        {
            DoubleBuffered = true;
            TrackColor = Color.FromArgb(224, 230, 240);
            BarColor = Color.FromArgb(26, 115, 232);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            int h = Math.Max(4, Height);
            int w = Math.Max(4, Width);

            using (var trackBrush = new SolidBrush(TrackColor))
            {
                e.Graphics.FillRectangle(trackBrush, 0, 0, w, h);
            }
            int fillW = (int)Math.Round(w * (_value / 100.0));
            if (fillW > 0)
            {
                using (var barBrush = new SolidBrush(BarColor))
                {
                    e.Graphics.FillRectangle(barBrush, 0, 0, fillW, h);
                }
            }
        }
    }
}

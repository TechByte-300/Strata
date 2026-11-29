using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("Strata Setup")]
[assembly: AssemblyDescription("Strata — P2P Distributed LLM Swarm & Dev Studio Installer")]
[assembly: AssemblyCompany("Strata Contributors")]
[assembly: AssemblyProduct("Strata Desktop")]
[assembly: AssemblyCopyright("Copyright (c) Strata Contributors (MIT License)")]
[assembly: AssemblyVersion("1.0.13.0")]
[assembly: AssemblyFileVersion("1.0.13.0")]

namespace StrataInstaller
{
    public class InstallerForm : Form
    {
        private TextBox _eulaBox;
        private CheckBox _eulaChk;
        private TextBox _pathBox;
        private Button _browseBtn;
        private CheckBox _desktopChk;
        private CheckBox _launchChk;
        private Button _installBtn;
        private Button _cancelBtn;
        private ProgressBar _progress;
        private TextBox _logBox;
        private Label _statusLbl;
        private bool _installed = false;
        private bool _installing = false;

        // Strata Logo Palette: Deep Obsidian #161412, Warm Cream #F3EFE6, Terracotta #E05A3A
        private static readonly Color BgDark = Color.FromArgb(18, 16, 14);
        private static readonly Color BgHeader = Color.FromArgb(24, 21, 18);
        private static readonly Color BgInput = Color.FromArgb(30, 26, 23);
        private static readonly Color BorderWarm = Color.FromArgb(56, 49, 43);
        private static readonly Color TextCream = Color.FromArgb(243, 239, 230);
        private static readonly Color TextMuted = Color.FromArgb(164, 154, 142);
        private static readonly Color AccentTerra = Color.FromArgb(224, 90, 58);

        public InstallerForm()
        {
            Text = "Strata 1.0.13 Setup";
            try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch { }
            ClientSize = new Size(560, 540);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = BgDark;
            ForeColor = TextCream;
            Font = new Font("Segoe UI", 9.5f);

            // Branded Header with Strata Logo
            var headerPanel = new Panel
            {
                Location = new Point(0, 0),
                Size = new Size(560, 86),
                BackColor = BgHeader
            };

            var logoBox = new PictureBox
            {
                Location = new Point(22, 17),
                Size = new Size(52, 52),
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.Transparent
            };
            try
            {
                var asm = Assembly.GetExecutingAssembly();
                using (var logoStream = asm.GetManifestResourceStream("strata-icon.png"))
                {
                    if (logoStream != null)
                    {
                        using (var srcImg = Image.FromStream(logoStream))
                        {
                            var bmp = new Bitmap(104, 104);
                            using (var g = Graphics.FromImage(bmp))
                            {
                                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                                g.SmoothingMode = SmoothingMode.HighQuality;
                                g.DrawImage(srcImg, 0, 0, 104, 104);
                            }
                            logoBox.Image = bmp;
                        }
                    }
                }
            }
            catch { }

            var title = new Label
            {
                Text = "Install Strata",
                Font = new Font("Segoe UI Semibold", 15.5f),
                Location = new Point(88, 17),
                AutoSize = true,
                ForeColor = TextCream
            };

            var subtitle = new Label
            {
                Text = "P2P Distributed LLM Swarm & Dev Studio (v1.0.13)",
                Font = new Font("Segoe UI", 9f),
                Location = new Point(90, 48),
                AutoSize = true,
                ForeColor = TextMuted
            };

            var accentBar = new Panel
            {
                Location = new Point(0, 84),
                Size = new Size(560, 2),
                BackColor = AccentTerra
            };
            headerPanel.Controls.AddRange(new Control[] { logoBox, title, subtitle, accentBar });

            // EULA Section
            var eulaLbl = new Label
            {
                Text = "End-User License Agreement (EULA):",
                Location = new Point(24, 98),
                AutoSize = true,
                ForeColor = TextMuted
            };

            _eulaBox = new TextBox
            {
                Location = new Point(24, 118),
                Size = new Size(512, 118),
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                BackColor = BgInput,
                ForeColor = Color.FromArgb(215, 208, 198),
                BorderStyle = BorderStyle.FixedSingle,
                Font = new Font("Segoe UI", 8.5f),
                Text = LoadEmbeddedEula()
            };

            _eulaChk = new CheckBox
            {
                Text = "I accept the terms of the License Agreement (EULA)",
                Checked = false,
                Location = new Point(24, 242),
                AutoSize = true,
                ForeColor = TextCream,
                Font = new Font("Segoe UI Semibold", 9f)
            };
            _eulaChk.CheckedChanged += (s, e) => SyncInstallButton();

            // Installation Path Section
            var pathLbl = new Label
            {
                Text = "Installation folder:",
                Location = new Point(24, 274),
                AutoSize = true,
                ForeColor = TextMuted
            };

            _pathBox = new TextBox
            {
                Text = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Strata"),
                Location = new Point(24, 294),
                Size = new Size(424, 26),
                BackColor = BgInput,
                ForeColor = TextCream,
                BorderStyle = BorderStyle.FixedSingle
            };

            _browseBtn = new Button
            {
                Text = "Browse...",
                Location = new Point(456, 293),
                Size = new Size(80, 26),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(38, 33, 29),
                ForeColor = TextCream
            };
            _browseBtn.FlatAppearance.BorderColor = BorderWarm;
            _browseBtn.Click += (s, e) =>
            {
                using (var dlg = new FolderBrowserDialog())
                {
                    dlg.SelectedPath = _pathBox.Text;
                    if (dlg.ShowDialog() == DialogResult.OK)
                        _pathBox.Text = dlg.SelectedPath;
                }
            };

            _desktopChk = new CheckBox
            {
                Text = "Create Desktop shortcut",
                Checked = true,
                Location = new Point(24, 328),
                AutoSize = true,
                ForeColor = TextCream
            };

            _launchChk = new CheckBox
            {
                Text = "Launch Strata after installation",
                Checked = true,
                Location = new Point(236, 328),
                AutoSize = true,
                ForeColor = TextCream
            };

            _statusLbl = new Label
            {
                Text = "Please review and accept the EULA to continue.",
                Location = new Point(24, 360),
                Size = new Size(512, 20),
                ForeColor = TextMuted
            };

            _progress = new ProgressBar
            {
                Location = new Point(24, 384),
                Size = new Size(512, 10),
                Style = ProgressBarStyle.Continuous,
                Minimum = 0,
                Maximum = 100
            };

            _logBox = new TextBox
            {
                Location = new Point(24, 402),
                Size = new Size(512, 78),
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                BackColor = Color.FromArgb(13, 11, 10),
                ForeColor = TextMuted,
                BorderStyle = BorderStyle.FixedSingle,
                Font = new Font("Consolas", 8.2f)
            };

            _cancelBtn = new Button
            {
                Text = "Cancel",
                Location = new Point(348, 492),
                Size = new Size(90, 34),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(34, 30, 26),
                ForeColor = TextCream
            };
            _cancelBtn.FlatAppearance.BorderColor = BorderWarm;
            _cancelBtn.Click += (s, e) => Close();

            _installBtn = new Button
            {
                Text = "Install",
                Location = new Point(446, 492),
                Size = new Size(90, 34),
                FlatStyle = FlatStyle.Flat,
                BackColor = AccentTerra,
                ForeColor = Color.White,
                Font = new Font("Segoe UI Semibold", 9.5f),
                Enabled = false
            };
            _installBtn.FlatAppearance.BorderSize = 0;
            _installBtn.Click += OnInstallClick;

            Controls.AddRange(new Control[]
            {
                headerPanel, eulaLbl, _eulaBox, _eulaChk,
                pathLbl, _pathBox, _browseBtn, _desktopChk, _launchChk,
                _statusLbl, _progress, _logBox, _cancelBtn, _installBtn
            });
            SyncInstallButton();
        }

        private void SyncInstallButton()
        {
            if (_installed)
            {
                _installBtn.Enabled = true;
                _installBtn.BackColor = AccentTerra;
                return;
            }
            bool canInstall = !_installing && _eulaChk.Checked;
            _installBtn.Enabled = canInstall;
            _installBtn.BackColor = canInstall ? AccentTerra : Color.FromArgb(72, 54, 48);
            if (!_installing)
            {
                _statusLbl.Text = _eulaChk.Checked
                    ? "Ready to install. No administrator privileges required."
                    : "Please review and accept the EULA to continue.";
            }
        }

        private static string LoadEmbeddedEula()
        {
            try
            {
                var asm = Assembly.GetExecutingAssembly();
                using (var s = asm.GetManifestResourceStream("EULA.txt"))
                {
                    if (s != null)
                    {
                        using (var sr = new StreamReader(s))
                        {
                            return sr.ReadToEnd().Replace("\r\n", "\n").Replace("\n", Environment.NewLine);
                        }
                    }
                }
            }
            catch { }
            return "Strata Desktop is open-source software licensed under the MIT License and provided AS IS without warranty.";
        }

        private void AppendLog(string line)
        {
            if (InvokeRequired)
            {
                BeginInvoke(new Action<string>(AppendLog), line);
                return;
            }
            _logBox.AppendText(line + Environment.NewLine);
        }

        private void SetStatus(string text, int pct)
        {
            if (InvokeRequired)
            {
                BeginInvoke(new Action<string, int>(SetStatus), text, pct);
                return;
            }
            _statusLbl.Text = text;
            _progress.Value = Math.Max(0, Math.Min(100, pct));
        }

        private async void OnInstallClick(object sender, EventArgs e)
        {
            if (_installed)
            {
                Close();
                return;
            }
            if (!_eulaChk.Checked) return;

            string targetDir = _pathBox.Text.Trim();
            if (string.IsNullOrEmpty(targetDir)) return;

            _installing = true;
            _installBtn.Enabled = false;
            _eulaChk.Enabled = false;
            _pathBox.Enabled = false;
            _browseBtn.Enabled = false;
            _desktopChk.Enabled = false;

            try
            {
                await Task.Run(() => RunInstallation(targetDir, _desktopChk.Checked, _launchChk.Checked));
                _installed = true;
                _installing = false;
                SetStatus("Installation complete!", 100);
                _installBtn.Text = "Finish";
                _cancelBtn.Visible = false;
                SyncInstallButton();
            }
            catch (Exception ex)
            {
                _installing = false;
                SetStatus("Installation failed.", 0);
                AppendLog("ERROR: " + ex.Message);
                MessageBox.Show(ex.Message, "Strata Setup Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                _eulaChk.Enabled = true;
                _pathBox.Enabled = true;
                _browseBtn.Enabled = true;
                _desktopChk.Enabled = true;
                SyncInstallButton();
            }
        }

        private void RunInstallation(string targetDir, bool desktopShortcut, bool launchAfter)
        {
            if (targetDir.IndexOfAny(new[] { '"', '&', '|', ';', '`', '\r', '\n' }) >= 0)
                throw new ArgumentException("Installation path contains invalid shell characters.");
            string fullTargetDir = Path.GetFullPath(targetDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            if (fullTargetDir.StartsWith(@"\\", StringComparison.Ordinal))
                throw new ArgumentException("Network UNC installation paths are not supported.");

            SetStatus("Extracting Strata files...", 15);
            Directory.CreateDirectory(fullTargetDir);
            string targetPrefix = fullTargetDir + Path.DirectorySeparatorChar;

            var asm = Assembly.GetExecutingAssembly();
            using (var resStream = asm.GetManifestResourceStream("strata_payload.zip"))
            {
                if (resStream == null)
                    throw new InvalidOperationException("Embedded payload strata_payload.zip not found.");

                using (var archive = new ZipArchive(resStream, ZipArchiveMode.Read))
                {
                    foreach (var entry in archive.Entries)
                    {
                        if (string.IsNullOrEmpty(entry.Name)) continue;
                        string destPath = Path.GetFullPath(Path.Combine(fullTargetDir, entry.FullName.Replace('/', Path.DirectorySeparatorChar)));
                        // Zip Slip protection: ensure extracted file remains strictly inside targetDir
                        if (!destPath.StartsWith(targetPrefix, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidOperationException("Blocked unsafe archive entry (Zip Slip): " + entry.FullName);
                        string dir = Path.GetDirectoryName(destPath);
                        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                        entry.ExtractToFile(destPath, true);
                    }
                }
            }
            AppendLog("Extracted payload to " + fullTargetDir);
            SetStatus("Setting up Python environment and shortcuts...", 45);

            string psScript = Path.Combine(fullTargetDir, "installer", "install_strata.ps1");
            string deskFlag = desktopShortcut ? "" : "-NoDesktopShortcut";
            string skipFlag = launchAfter ? "" : "-SkipLaunch";

            var psi = new ProcessStartInfo
            {
                FileName = "powershell.exe",
                Arguments = string.Format(
                    "-NoProfile -ExecutionPolicy Bypass -File \"{0}\" -InstallDir \"{1}\" -SourceDir \"{1}\" {2} {3}",
                    psScript, fullTargetDir, deskFlag, skipFlag
                ),
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true
            };

            using (var proc = Process.Start(psi))
            {
                proc.OutputDataReceived += (s, ev) => { if (!string.IsNullOrEmpty(ev.Data)) AppendLog(ev.Data); };
                proc.ErrorDataReceived += (s, ev) => { if (!string.IsNullOrEmpty(ev.Data)) AppendLog("[stderr] " + ev.Data); };
                proc.BeginOutputReadLine();
                proc.BeginErrorReadLine();
                proc.WaitForExit();

                if (proc.ExitCode != 0)
                    throw new Exception("Installer script exited with code " + proc.ExitCode);
            }
        }

        [STAThread]
        public static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new InstallerForm());
        }
    }
}

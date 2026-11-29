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
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace StrataInstaller
{
    public class InstallerForm : Form
    {
        private TextBox _pathBox;
        private CheckBox _desktopChk;
        private CheckBox _launchChk;
        private Button _installBtn;
        private Button _cancelBtn;
        private ProgressBar _progress;
        private TextBox _logBox;
        private Label _statusLbl;
        private bool _installed = false;

        public InstallerForm()
        {
            Text = "Strata 1.0.0 Setup";
            try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch { }
            ClientSize = new Size(540, 420);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(17, 18, 22);
            ForeColor = Color.FromArgb(236, 238, 242);
            Font = new Font("Segoe UI", 9.5f);

            // Branded Header Panel with Strata Logo
            var headerPanel = new Panel
            {
                Location = new Point(0, 0),
                Size = new Size(540, 88),
                BackColor = Color.FromArgb(22, 24, 29)
            };

            var logoBox = new PictureBox
            {
                Location = new Point(22, 18),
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
                Location = new Point(88, 18),
                AutoSize = true,
                ForeColor = Color.White
            };

            var subtitle = new Label
            {
                Text = "P2P Distributed LLM Swarm & Dev Studio (v1.0.0)",
                Font = new Font("Segoe UI", 9f),
                Location = new Point(90, 49),
                AutoSize = true,
                ForeColor = Color.FromArgb(150, 158, 172)
            };

            var accentBar = new Panel
            {
                Location = new Point(0, 86),
                Size = new Size(540, 2),
                BackColor = Color.FromArgb(224, 90, 58)
            };

            headerPanel.Controls.AddRange(new Control[] { logoBox, title, subtitle, accentBar });

            var pathLbl = new Label
            {
                Text = "Installation folder:",
                Location = new Point(24, 106),
                AutoSize = true,
                ForeColor = Color.FromArgb(170, 178, 190)
            };

            _pathBox = new TextBox
            {
                Text = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Strata"),
                Location = new Point(24, 128),
                Size = new Size(406, 26),
                BackColor = Color.FromArgb(26, 29, 36),
                ForeColor = Color.White,
                BorderStyle = BorderStyle.FixedSingle
            };

            var browseBtn = new Button
            {
                Text = "Browse...",
                Location = new Point(438, 127),
                Size = new Size(78, 26),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(35, 39, 48),
                ForeColor = Color.White
            };
            browseBtn.FlatAppearance.BorderColor = Color.FromArgb(60, 67, 82);
            browseBtn.Click += (s, e) =>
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
                Location = new Point(24, 164),
                AutoSize = true,
                ForeColor = Color.FromArgb(215, 222, 232)
            };

            _launchChk = new CheckBox
            {
                Text = "Launch Strata after installation",
                Checked = true,
                Location = new Point(226, 164),
                AutoSize = true,
                ForeColor = Color.FromArgb(215, 222, 232)
            };

            _statusLbl = new Label
            {
                Text = "Ready to install. No administrator privileges required.",
                Location = new Point(24, 200),
                Size = new Size(492, 20),
                ForeColor = Color.FromArgb(150, 158, 172)
            };

            _progress = new ProgressBar
            {
                Location = new Point(24, 224),
                Size = new Size(492, 10),
                Style = ProgressBarStyle.Continuous,
                Minimum = 0,
                Maximum = 100
            };

            _logBox = new TextBox
            {
                Location = new Point(24, 244),
                Size = new Size(492, 110),
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                BackColor = Color.FromArgb(12, 14, 18),
                ForeColor = Color.FromArgb(165, 175, 190),
                BorderStyle = BorderStyle.FixedSingle,
                Font = new Font("Consolas", 8.5f)
            };

            _cancelBtn = new Button
            {
                Text = "Cancel",
                Location = new Point(332, 370),
                Size = new Size(88, 32),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(30, 34, 42),
                ForeColor = Color.FromArgb(210, 216, 226)
            };
            _cancelBtn.FlatAppearance.BorderColor = Color.FromArgb(60, 67, 82);
            _cancelBtn.Click += (s, e) => Close();

            _installBtn = new Button
            {
                Text = "Install",
                Location = new Point(428, 370),
                Size = new Size(88, 32),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(236, 238, 242),
                ForeColor = Color.FromArgb(17, 18, 22),
                Font = new Font("Segoe UI Semibold", 9.5f)
            };
            _installBtn.FlatAppearance.BorderSize = 0;
            _installBtn.Click += OnInstallClick;

            Controls.AddRange(new Control[]
            {
                headerPanel, pathLbl, _pathBox, browseBtn,
                _desktopChk, _launchChk, _statusLbl, _progress, _logBox,
                _cancelBtn, _installBtn
            });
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

            string targetDir = _pathBox.Text.Trim();
            if (string.IsNullOrEmpty(targetDir)) return;

            _installBtn.Enabled = false;
            _pathBox.Enabled = false;
            _desktopChk.Enabled = false;

            try
            {
                await Task.Run(() => RunInstallation(targetDir, _desktopChk.Checked, _launchChk.Checked));
                _installed = true;
                SetStatus("Installation complete!", 100);
                _installBtn.Text = "Finish";
                _installBtn.Enabled = true;
                _cancelBtn.Visible = false;
            }
            catch (Exception ex)
            {
                SetStatus("Installation failed.", 0);
                AppendLog("ERROR: " + ex.Message);
                MessageBox.Show(ex.Message, "Strata Setup Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                _installBtn.Enabled = true;
                _pathBox.Enabled = true;
                _desktopChk.Enabled = true;
            }
        }

        private void RunInstallation(string targetDir, bool desktopShortcut, bool launchAfter)
        {
            SetStatus("Extracting Strata files...", 15);
            Directory.CreateDirectory(targetDir);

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
                        string destPath = Path.Combine(targetDir, entry.FullName.Replace('/', Path.DirectorySeparatorChar));
                        string dir = Path.GetDirectoryName(destPath);
                        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                        entry.ExtractToFile(destPath, true);
                    }
                }
            }
            AppendLog("Extracted payload to " + targetDir);
            SetStatus("Setting up Python environment and shortcuts...", 45);

            string psScript = Path.Combine(targetDir, "installer", "install_strata.ps1");
            string deskFlag = desktopShortcut ? "" : "-NoDesktopShortcut";
            string skipFlag = launchAfter ? "" : "-SkipLaunch";

            var psi = new ProcessStartInfo
            {
                FileName = "powershell.exe",
                Arguments = string.Format(
                    "-NoProfile -ExecutionPolicy Bypass -File \"{0}\" -InstallDir \"{1}\" -SourceDir \"{1}\" {2} {3}",
                    psScript, targetDir, deskFlag, skipFlag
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

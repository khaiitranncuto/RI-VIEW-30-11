using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

class DesktopHost : Form {
    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    static extern int SetCurrentProcessExplicitAppUserModelID(string appId);
    [DllImport("shell32.dll")]
    static extern int GetCurrentProcessExplicitAppUserModelID(out IntPtr appId);
    [DllImport("user32.dll")]
    static extern IntPtr SendMessage(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);

    const string AppId = "RiView.Desktop.App";
    readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    readonly Label status = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, Text = "Đang mở RÌ VIEW…" };
    readonly Button open = new Button { Dock = DockStyle.Bottom, Height = 42, Text = "Mở RÌ VIEW", Enabled = false };
    Process server;
    string url;
    bool closing;

    DesktopHost() {
        Text = "RÌ VIEW";
        Icon = new Icon(Path.Combine(root, "static", "brand", "ri-view.ico"));
        ShowInTaskbar = true;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(440, 160);
        MinimumSize = new Size(380, 180);
        Font = new Font("Segoe UI", 10);
        Controls.Add(status);
        Controls.Add(open);
        open.Click += delegate { OpenBrowser(); };
    }

    void OpenBrowser() {
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
        catch (Exception error) { MessageBox.Show(this, error.Message, "RÌ VIEW"); }
    }

    void StartServer() {
        Directory.CreateDirectory(Path.Combine(root, "logs"));
        server = new Process { StartInfo = new ProcessStartInfo(
            Path.Combine(root, "runtime", "python.exe"), "-u \"" + Path.Combine(root, "desktop.py") + "\" --server") {
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true
            }, EnableRaisingEvents = true };
        server.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) {
            if (e.Data == null || !e.Data.StartsWith("RI_VIEW_READY ")) return;
            if (closing || IsDisposed) return;
            BeginInvoke((Action)delegate {
                if (closing) return;
                url = e.Data.Substring("RI_VIEW_READY ".Length);
                status.Text = "RÌ VIEW đang chạy.\nGiữ cửa sổ này mở khi xử lý video.";
                open.Enabled = true;
                OpenBrowser();
            });
        };
        server.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) {
            if (e.Data != null) File.AppendAllText(Path.Combine(root, "logs", "desktop-host.log"), e.Data + Environment.NewLine);
        };
        server.Exited += delegate {
            if (closing || IsDisposed) return;
            BeginInvoke((Action)delegate {
                open.Enabled = false;
                status.Text = "Ứng dụng đã dừng.\nXem chi tiết trong thư mục logs.";
            });
        };
        server.Start();
        server.BeginOutputReadLine();
        server.BeginErrorReadLine();
    }

    protected override void OnFormClosing(FormClosingEventArgs e) {
        closing = true;
        if (server != null) {
            try {
                if (!server.HasExited) {
                    server.StandardInput.WriteLine("stop");
                    server.StandardInput.Flush();
                    if (!server.WaitForExit(5000)) server.Kill();
                }
            } catch (InvalidOperationException) { }
            catch (IOException) { }
            finally { server.Dispose(); }
        }
        base.OnFormClosing(e);
    }

    [STAThread]
    static void Main(string[] args) {
        try {
            Marshal.ThrowExceptionForHR(SetCurrentProcessExplicitAppUserModelID(AppId));
            Application.EnableVisualStyles();
            using (var window = new DesktopHost()) {
                window.Shown += delegate {
                    if (args.Length == 2 && args[0] == "--verify-icon") {
                        IntPtr id;
                        Marshal.ThrowExceptionForHR(GetCurrentProcessExplicitAppUserModelID(out id));
                        try {
                            bool valid = window.ShowInTaskbar && Marshal.PtrToStringUni(id) == AppId
                                && SendMessage(window.Handle, 0x7F, new IntPtr(1), IntPtr.Zero) != IntPtr.Zero
                                && SendMessage(window.Handle, 0x7F, IntPtr.Zero, IntPtr.Zero) != IntPtr.Zero;
                            File.WriteAllText(args[1], valid ? "PASS: RÌ VIEW taskbar identity and large/small window icons" : "FAIL");
                        } finally { Marshal.FreeCoTaskMem(id); }
                        window.Close();
                    } else {
                        try { window.StartServer(); }
                        catch (Exception error) { window.status.Text = error.Message; }
                    }
                };
                Application.Run(window);
            }
        } catch (Exception error) { MessageBox.Show(error.ToString(), "RÌ VIEW"); }
    }
}

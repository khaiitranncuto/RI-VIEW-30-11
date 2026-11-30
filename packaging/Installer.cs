using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

class Installer {
    [STAThread]
    static void Main(string[] args) {
        try {
            Application.EnableVisualStyles();
            var progress = new Form { Text = "RÌ VIEW", Width = 460, Height = 130, StartPosition = FormStartPosition.CenterScreen, ControlBox = false };
            progress.Icon = System.Drawing.Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
            progress.Controls.Add(new Label { Text = "Đang cài RÌ VIEW và các thành phần đi kèm…", Dock = DockStyle.Fill, TextAlign = System.Drawing.ContentAlignment.MiddleCenter });
            bool verify = args.Length == 2 && args[0] == "--verify";
            if (!verify) progress.Show();
            Application.DoEvents();
            string home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "RiView");
            string version = Guid.NewGuid().ToString("N");
            string stage = verify ? Path.GetFullPath(args[1]) : Path.Combine(home, "versions", version);
            Directory.CreateDirectory(stage);
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
            using (var archive = new ZipArchive(stream)) {
                foreach (var entry in archive.Entries) {
                    string target = Path.GetFullPath(Path.Combine(stage, entry.FullName));
                    if (!target.StartsWith(stage + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) throw new Exception("Invalid archive path");
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    entry.ExtractToFile(target);
                    Application.DoEvents();
                }
            }
            if (verify) { progress.Dispose(); return; }
            string previousFile = Path.Combine(home, "current.txt");
            if (File.Exists(previousFile)) {
                string previous = File.ReadAllText(previousFile);
                foreach (string name in new [] { "app_settings.json" }) {
                    string source = Path.Combine(previous, name);
                    if (File.Exists(source)) File.Copy(source, Path.Combine(stage, name), true);
                }
            }
            string launcher = Path.Combine(stage, "RiView.exe");
            Type type = Type.GetTypeFromProgID("WScript.Shell");
            dynamic shell = Activator.CreateInstance(type);
            dynamic shortcut = shell.CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "RÌ VIEW.lnk"));
            shortcut.TargetPath = launcher;
            shortcut.Arguments = "";
            shortcut.WorkingDirectory = stage;
            shortcut.IconLocation = Path.Combine(stage, "static", "brand", "ri-view.ico");
            shortcut.Save();
            File.WriteAllText(previousFile, stage);
            progress.Close();
            Process.Start(new ProcessStartInfo(launcher) { WorkingDirectory = stage });
        } catch (Exception error) {
            MessageBox.Show(error.ToString(), "RÌ VIEW - Cài đặt thất bại");
        }
    }
}

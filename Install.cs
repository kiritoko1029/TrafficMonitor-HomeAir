using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Windows.Forms;

internal static class Install
{
    const string Title = "米家环境 · HomeAir 1.0";
    static readonly string Folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "TrafficMonitor");
    static readonly string Plugins = Path.Combine(Folder, "plugins");
    static readonly string[] Files = { "HomeAir.exe", "HomeAir.dll" };

    static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }

    static bool Matches(string folder, string name)
    {
        string path = Path.Combine(folder, name);
        if (!File.Exists(path)) return false;
        using (var disk = File.OpenRead(path))
        using (var embedded = Resource(name))
        using (var hash = SHA256.Create())
            return Convert.ToBase64String(hash.ComputeHash(disk)) == Convert.ToBase64String(hash.ComputeHash(embedded));
    }

    static void CopyPlugin(string folder)
    {
        if ((File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("请使用实际插件目录，不支持重定向。 ");
        foreach (string name in Files)
            if (File.Exists(Path.Combine(folder, name)) && !Matches(folder, name))
                throw new IOException(name + " 已存在且版本不同，请退出 TrafficMonitor 并备份旧文件后再试。");
        foreach (string name in Files)
        {
            if (Matches(folder, name)) continue;
            string temporary = Path.Combine(folder, "HomeAir-" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                using (var input = Resource(name))
                using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    input.CopyTo(output);
                File.Move(temporary, Path.Combine(folder, name));
            }
            finally
            {
                if (File.Exists(temporary)) File.Delete(temporary);
            }
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        try
        {
            Application.EnableVisualStyles();
            if (!File.Exists(Path.Combine(Folder, "TrafficMonitor.exe")) || !Directory.Exists(Plugins))
                throw new IOException("未找到目标 TrafficMonitor：" + Plugins);
            bool admin = new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator);
            if (args.Length == 1 && args[0] == "--copy")
            {
                if (!admin) return 1;
                CopyPlugin(Plugins);
                return 0;
            }
            bool installed = Matches(Plugins, Files[0]) && Matches(Plugins, Files[1]);
            string question = installed ? "已安装此版本。现在打开传感器设置吗？" :
                "将插件安装到 TrafficMonitor 1.86 x64 并打开设置？\n\n" + Plugins +
                "\n只添加 HomeAir.dll 和 HomeAir.exe，不更改现有配置。\n\n安装需要 Windows 管理员确认。请在安装后自行重启 TrafficMonitor。";
            if (MessageBox.Show(question, Title, MessageBoxButtons.YesNo, MessageBoxIcon.Information) != DialogResult.Yes)
                return 0;
            if (!installed)
            {
                if (admin) CopyPlugin(Plugins);
                else
                {
                    var start = new ProcessStartInfo(Application.ExecutablePath, "--copy");
                    start.UseShellExecute = true;
                    start.Verb = "runas";
                    using (var process = Process.Start(start))
                    {
                        process.WaitForExit();
                        if (process.ExitCode != 0) return 1;
                    }
                }
            }
            foreach (string name in Files)
                if (!Matches(Plugins, name)) throw new IOException("安装文件校验失败：" + name);
            if (!admin)
                Process.Start(new ProcessStartInfo(Path.Combine(Plugins, Files[0])) { WorkingDirectory = Plugins, UseShellExecute = false });
            else
                MessageBox.Show("已安装。请以普通用户重启 TrafficMonitor，在插件管理中打开米家环境的选项。", Title);
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }
}

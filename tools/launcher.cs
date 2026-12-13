// WAI Studio.exe – kleines Startprogramm (Quelltext). Bauen: tools\build_launcher.bat
// Ist WAI Studio eingerichtet, startet es das Programm direkt (ohne Konsolenfenster). Sonst – oder mit
// „konsole“/„install“ – übernimmt start.bat in einem sichtbaren Fenster (Einrichtung, Fehlersuche).
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("WAI Studio")]
[assembly: AssemblyProduct("WAI Studio")]
[assembly: AssemblyDescription("Startet WAI Studio")]
[assembly: AssemblyVersion("1.0.0.0")]

static class Launcher
{
    static string Quote(string s)
    {
        return s.IndexOfAny(new[] { ' ', '"', '\t' }) < 0 && s.Length > 0 ? s : "\"" + s.Replace("\"", "\\\"") + "\"";
    }

    static bool Works(string py, string dir, string code, int ms)
    {
        try
        {
            var psi = new ProcessStartInfo(py, "-c \"" + code + "\"")
            { WorkingDirectory = dir, UseShellExecute = false, CreateNoWindow = true };
            using (var p = Process.Start(psi))
            {
                return p.WaitForExit(ms) && p.ExitCode == 0;
            }
        }
        catch { return false; }
    }

    [STAThread]
    static int Main(string[] args)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        var rest = new StringBuilder();
        bool viaBat = false;
        foreach (string a in args)
        {
            if (a.Equals("konsole", StringComparison.OrdinalIgnoreCase) || a.Equals("install", StringComparison.OrdinalIgnoreCase))
                viaBat = true;
            rest.Append(' ').Append(Quote(a));
        }
        string venv = Path.Combine(dir, ".venv\\Scripts");
        string pyw = Path.Combine(venv, "pythonw.exe");
        try
        {
            string py = Path.Combine(venv, "python.exe");
            string marker = Path.Combine(dir, ".venv\\.wai-installiert");
            if (!viaBat && File.Exists(pyw) && !File.Exists(marker)
                && Works(py, dir, "import torch, fastapi, webview, diffusers", 120000))
            {
                // Installation von vor 1.5.55 (ohne Merker): einmal unsichtbar geprüft – alles da
                try { File.WriteAllText(marker, "ok\r\n"); } catch { }
            }
            if (!viaBat && File.Exists(pyw) && File.Exists(marker) && Works(py, dir, "import sys", 20000))
            {
                Process.Start(new ProcessStartInfo(pyw, "run.py --window" + rest) { WorkingDirectory = dir, UseShellExecute = false });
                return 0;
            }
            string bat = Path.Combine(dir, "start.bat");
            if (!File.Exists(bat))
            {
                MessageBox.Show("start.bat fehlt im Ordner\n" + dir + "\n\nBitte WAI Studio neu herunterladen.",
                                "WAI Studio", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            // Einrichtung bzw. Fehlersuche im sichtbaren Konsolenfenster
            Process.Start(new ProcessStartInfo("cmd.exe", "/c \"\"" + bat + "\"" + rest + "\"") { WorkingDirectory = dir, UseShellExecute = true });
            return 0;
        }
        catch (Exception e)
        {
            MessageBox.Show("WAI Studio konnte nicht gestartet werden:\n\n" + e.Message, "WAI Studio",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}

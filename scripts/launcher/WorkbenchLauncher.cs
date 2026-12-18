using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("烤肉工作台 · SubFlow Parakeet")]
[assembly: AssemblyDescription("SubFlow Parakeet Native Qt Quick Desktop Workbench & Graphical Setup Launcher")]
[assembly: AssemblyProduct("SubFlow Parakeet")]
[assembly: AssemblyCompany("SubFlow Parakeet Contributors")]
[assembly: AssemblyVersion("3.0.0.0")]
[assembly: AssemblyFileVersion("3.0.0.0")]

namespace SubFlowParakeetLauncher
{
    internal static class Program
    {
        private const string AppUserModelId = "SubFlow.Parakeet.Workbench";
        private const string DefaultProjectRoot = @"__DEFAULT_PROJECT_ROOT__";
        private const uint AttachParentProcess = 0xFFFFFFFF;

        [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [DllImport("user32.dll")]
        private static extern bool SetProcessDpiAwarenessContext(IntPtr dpiContext);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AttachConsole(uint dwProcessId);

        [STAThread]
        private static int Main(string[] args)
        {
            EnableHighDpi();
            try
            {
                SetCurrentProcessExplicitAppUserModelID(AppUserModelId);
            }
            catch
            {
                // Best-effort on older Windows shells.
            }

            bool isCliMode = HasCliMaintenanceFlag(args);
            bool forceSetup = HasFlag(args, "--setup");

            string projectRoot = ResolveProjectRoot();
            if (string.IsNullOrEmpty(projectRoot))
            {
                ShowError(
                    "未找到烤肉工作台项目目录（缺少 scripts\\desktop.pyw）。\n\n" +
                    "请确保 SubFlowParakeet.exe 位于项目根目录或 dist 目录中，或设置环境变量 SUBTITLE_TRANSLATION_PROJECT_DIR。",
                    isCliMode
                );
                return 2;
            }

            string selfExePath = Assembly.GetExecutingAssembly().Location;
            string launcherScript = Path.Combine(projectRoot, "scripts", "desktop.pyw");
            string pythonExe = ResolvePythonExecutable(projectRoot, isCliMode);

            if (!isCliMode && (forceSetup || string.IsNullOrEmpty(pythonExe)))
            {
                string setupPs1 = Path.Combine(projectRoot, "scripts", "setup.ps1");
                if (!File.Exists(setupPs1))
                {
                    ShowError(
                        "未检测到运行环境 (.venv) 且缺少安装脚本 scripts\\setup.ps1。\n\n项目目录：" + projectRoot,
                        false
                    );
                    return 127;
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                using (var wizard = new SetupWizardForm(projectRoot, selfExePath, !string.IsNullOrEmpty(pythonExe)))
                {
                    Application.Run(wizard);
                    if (!wizard.LaunchAppAfterClose)
                    {
                        return 0;
                    }
                }

                // Re-resolve freshly created .venv python and launch the workbench immediately
                pythonExe = ResolvePythonExecutable(projectRoot, false);
                if (string.IsNullOrEmpty(pythonExe))
                {
                    return 0;
                }
                var freshArgs = new List<string> { launcherScript };
                return RunGuiMode(pythonExe, projectRoot, freshArgs);
            }

            if (string.IsNullOrEmpty(pythonExe))
            {
                ShowError(
                    "未检测到项目虚拟环境 (.venv\\Scripts\\pythonw.exe)。\n\n" +
                    "项目目录：" + projectRoot + "\n" +
                    "请直接双击 SubFlowParakeet.exe 打开图形化安装向导，或执行 scripts\\setup.ps1。",
                    isCliMode
                );
                return 127;
            }

            var argList = new List<string> { launcherScript };
            if (args != null && args.Length > 0)
            {
                foreach (string a in args)
                {
                    if (!string.Equals(a, "--setup", StringComparison.OrdinalIgnoreCase))
                    {
                        argList.Add(a);
                    }
                }
            }

            if (isCliMode)
            {
                return RunCliMode(pythonExe, projectRoot, argList);
            }

            return RunGuiMode(pythonExe, projectRoot, argList);
        }

        private static void EnableHighDpi()
        {
            try
            {
                // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
                if (!SetProcessDpiAwarenessContext(new IntPtr(-4)))
                {
                    SetProcessDPIAware();
                }
            }
            catch
            {
                try
                {
                    SetProcessDPIAware();
                }
                catch
                {
                    // Ignore on unsupported OS.
                }
            }
        }

        private static bool HasFlag(string[] args, string flag)
        {
            if (args == null) return false;
            foreach (string raw in args)
            {
                if (string.Equals((raw ?? string.Empty).Trim(), flag, StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }
            return false;
        }

        private static bool HasCliMaintenanceFlag(string[] args)
        {
            if (args == null)
            {
                return false;
            }
            foreach (string raw in args)
            {
                string a = (raw ?? string.Empty).Trim().ToLowerInvariant();
                if (a == "--info" || a == "--version" || a == "--check" ||
                    a == "--doctor" || a == "--reset-ui" || a == "--export-diag" ||
                    a == "--help" || a == "-h")
                {
                    return true;
                }
            }
            return false;
        }

        private static string ResolveProjectRoot()
        {
            var candidates = new List<string>();
            string envDir = Environment.GetEnvironmentVariable("SUBTITLE_TRANSLATION_PROJECT_DIR");
            if (!string.IsNullOrWhiteSpace(envDir))
            {
                candidates.Add(envDir.Trim());
            }

            string exeDir = AppDomain.CurrentDomain.BaseDirectory;
            if (!string.IsNullOrWhiteSpace(exeDir))
            {
                string cleanExeDir = exeDir.TrimEnd('\\', '/');
                candidates.Add(cleanExeDir);
                DirectoryInfo parent = Directory.GetParent(cleanExeDir);
                if (parent != null)
                {
                    candidates.Add(parent.FullName);
                }
            }

            if (!string.IsNullOrWhiteSpace(DefaultProjectRoot) &&
                !DefaultProjectRoot.StartsWith("__DEFAULT_", StringComparison.Ordinal))
            {
                candidates.Add(DefaultProjectRoot);
            }

            foreach (string candidate in candidates)
            {
                try
                {
                    if (Directory.Exists(candidate) &&
                        File.Exists(Path.Combine(candidate, "scripts", "desktop.pyw")))
                    {
                        return Path.GetFullPath(candidate);
                    }
                }
                catch
                {
                    // Skip invalid candidate paths.
                }
            }

            return string.Empty;
        }

        private static string ResolvePythonExecutable(string projectRoot, bool preferConsolePython)
        {
            string venvScripts = Path.Combine(projectRoot, ".venv", "Scripts");
            string primary = Path.Combine(venvScripts, preferConsolePython ? "python.exe" : "pythonw.exe");
            string fallback = Path.Combine(venvScripts, preferConsolePython ? "pythonw.exe" : "python.exe");
            if (File.Exists(primary))
            {
                return primary;
            }
            if (File.Exists(fallback))
            {
                return fallback;
            }
            return string.Empty;
        }

        private static int RunGuiMode(string pythonExe, string projectRoot, List<string> argList)
        {
            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = pythonExe,
                    Arguments = JoinWindowsArgs(argList),
                    WorkingDirectory = projectRoot,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                psi.EnvironmentVariables["SUBTITLE_TRANSLATION_PROJECT_DIR"] = projectRoot;
                Process.Start(psi);
                return 0;
            }
            catch (Exception ex)
            {
                ShowError("启动烤肉工作台进程失败：\n" + ex.Message, false);
                return 1;
            }
        }

        private static int RunCliMode(string pythonExe, string projectRoot, List<string> argList)
        {
            bool redirectedOut = Console.IsOutputRedirected;
            bool redirectedErr = Console.IsErrorRedirected;
            if (!redirectedOut && !redirectedErr)
            {
                AttachConsole(AttachParentProcess);
            }
            try
            {
                Console.OutputEncoding = new UTF8Encoding(false);
            }
            catch
            {
                // Ignore if no console handle is attached.
            }

            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = pythonExe,
                    Arguments = JoinWindowsArgs(argList),
                    WorkingDirectory = projectRoot,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = new UTF8Encoding(false),
                    StandardErrorEncoding = new UTF8Encoding(false),
                };
                psi.EnvironmentVariables["SUBTITLE_TRANSLATION_PROJECT_DIR"] = projectRoot;
                psi.EnvironmentVariables["PYTHONUTF8"] = "1";
                psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";

                using (Process proc = Process.Start(psi))
                {
                    if (proc == null)
                    {
                        return 1;
                    }
                    string stdout = proc.StandardOutput.ReadToEnd();
                    string stderr = proc.StandardError.ReadToEnd();
                    proc.WaitForExit();
                    if (!string.IsNullOrEmpty(stdout))
                    {
                        byte[] outBytes = new UTF8Encoding(false).GetBytes(stdout);
                        using (Stream outStream = Console.OpenStandardOutput())
                        {
                            outStream.Write(outBytes, 0, outBytes.Length);
                            outStream.Flush();
                        }
                    }
                    if (!string.IsNullOrEmpty(stderr))
                    {
                        byte[] errBytes = new UTF8Encoding(false).GetBytes(stderr);
                        using (Stream errStream = Console.OpenStandardError())
                        {
                            errStream.Write(errBytes, 0, errBytes.Length);
                            errStream.Flush();
                        }
                    }
                    return proc.ExitCode;
                }
            }
            catch (Exception ex)
            {
                ShowError("执行维护命令失败：" + ex.Message, true);
                return 1;
            }
        }

        internal static string JoinWindowsArgs(IEnumerable<string> args)
        {
            var parts = new List<string>();
            foreach (string arg in args)
            {
                parts.Add(QuoteWindowsArg(arg ?? string.Empty));
            }
            return string.Join(" ", parts);
        }

        private static string QuoteWindowsArg(string arg)
        {
            if (arg.Length == 0)
            {
                return "\"\"";
            }
            bool needsQuotes = false;
            foreach (char c in arg)
            {
                if (c == ' ' || c == '\t' || c == '"')
                {
                    needsQuotes = true;
                    break;
                }
            }
            if (!needsQuotes)
            {
                return arg;
            }
            var sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            foreach (char c in arg)
            {
                if (c == '\\')
                {
                    backslashes++;
                }
                else if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0)
                    {
                        sb.Append('\\', backslashes);
                        backslashes = 0;
                    }
                    sb.Append(c);
                }
            }
            if (backslashes > 0)
            {
                sb.Append('\\', backslashes * 2);
            }
            sb.Append('"');
            return sb.ToString();
        }

        private static void ShowError(string message, bool cliMode)
        {
            if (cliMode)
            {
                if (!Console.IsErrorRedirected)
                {
                    AttachConsole(AttachParentProcess);
                }
                Console.Error.WriteLine(message);
                return;
            }
            MessageBoxW(IntPtr.Zero, message, "烤肉工作台 启动失败", 0x10);
        }
    }
}

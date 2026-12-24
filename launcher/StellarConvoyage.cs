using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

[assembly: AssemblyTitle("StellarConvoyage")]
[assembly: AssemblyDescription("StellarConvoyage local server launcher")]
[assembly: AssemblyProduct("StellarConvoyage")]
[assembly: AssemblyCompany("StellarConvoyage")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace StellarConvoyageLauncher
{
    internal sealed class PythonInfo
    {
        public string Path;
        public string Prefix;
    }

    internal static class Program
    {
        private const string AppName = "StellarConvoyage";
        private const int DefaultPort = 6880;
        private static string _root;
        private static string _logPath;
        private static readonly object LogLock = new object();
        private static IntPtr _jobHandle = IntPtr.Zero;

        [STAThread]
        private static int Main(string[] args)
        {
            try
            {
                Console.OutputEncoding = Encoding.UTF8;
                Console.Title = "StellarConvoyage";
                int port = DefaultPort;
                string envPort = Environment.GetEnvironmentVariable("VMS_PORT");
                if (!string.IsNullOrEmpty(envPort))
                {
                    int parsedEnvPort;
                    if (int.TryParse(envPort, out parsedEnvPort) && parsedEnvPort > 0 && parsedEnvPort < 65536)
                    {
                        port = parsedEnvPort;
                    }
                }
                bool openBrowser = false;
                bool noSync = false;
                for (int i = 0; i < args.Length; i++)
                {
                    switch (args[i])
                    {
                        case "--port":
                            if (i + 1 < args.Length)
                            {
                                int parsed;
                                if (int.TryParse(args[++i], out parsed) && parsed > 0 && parsed < 65536)
                                {
                                    port = parsed;
                                }
                            }
                            break;
                        case "--browser":
                            openBrowser = true;
                            break;
                        case "--no-browser":
                            openBrowser = false;
                            break;
                        case "--no-sync":
                            noSync = true;
                            break;
                        case "--help":
                        case "-h":
                            ShowHelp();
                            return 0;
                    }
                }

                _root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                string logDir = Path.Combine(_root, "logs");
                Directory.CreateDirectory(logDir);
                _logPath = Path.Combine(logDir, "launcher.log");
                Log("launcher start; root=" + _root + "; port=" + port);

                string runPy = Path.Combine(_root, "backend", "run.py");
                if (!File.Exists(runPy))
                {
                    Fail("找不到 backend\\run.py。\n请将 StellarConvoyage.exe 放在项目根目录。");
                    return 2;
                }
                string dist = Path.Combine(_root, "frontend", "dist", "index.html");
                if (!File.Exists(dist))
                {
                    Fail("前端资源未构建：frontend\\dist\\index.html 不存在。\n请先运行 start.cmd 或 npm run build。");
                    return 2;
                }

                string url = "http://127.0.0.1:" + port + "/";
                if (IsHealthy(port))
                {
                    Log("server already healthy at " + url);
                    if (openBrowser)
                    {
                        OpenBrowser(url);
                    }
                    return 0;
                }

                PythonInfo python = FindPython();
                if (python == null)
                {
                    Fail("未找到 Python 3.10+。\n请安装 Python 并确保 pythonw.exe 或 python.exe 在 PATH 中。");
                    return 2;
                }

                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = python.Path;
                startInfo.Arguments = python.Prefix + Quote(runPy) + " --port " + port + (noSync ? " --no-sync" : "");
                startInfo.WorkingDirectory = _root;
                startInfo.UseShellExecute = false;
                startInfo.CreateNoWindow = true;
                startInfo.RedirectStandardOutput = true;
                startInfo.RedirectStandardError = true;
                startInfo.EnvironmentVariables["PYTHONPATH"] = Path.Combine(_root, "backend");
                startInfo.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";

                Process child = new Process();
                child.StartInfo = startInfo;
                child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
                {
                    if (e.Data != null) Log("OUT " + e.Data);
                };
                child.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
                {
                    if (e.Data != null) Log("ERR " + e.Data);
                };
                AppDomain.CurrentDomain.ProcessExit += delegate
                {
                    try
                    {
                        if (!child.HasExited) child.Kill();
                    }
                    catch { }
                };

                try
                {
                    if (!child.Start())
                    {
                        Fail("无法启动 Python 进程。");
                        return 3;
                    }
                }
                catch (Exception ex)
                {
                    Fail("启动 Python 失败：" + ex.Message + "\n\nPython：" + python.Path);
                    return 3;
                }

                AttachKillOnCloseJob(child);
                child.BeginOutputReadLine();
                child.BeginErrorReadLine();

                bool ready = false;
                for (int i = 0; i < 60; i++)
                {
                    if (child.HasExited) break;
                    if (IsHealthy(port))
                    {
                        ready = true;
                        break;
                    }
                    Thread.Sleep(500);
                }

                if (!ready)
                {
                    string detail = child.HasExited ? "Python 已退出，退出码 " + child.ExitCode : "等待 30 秒仍未就绪";
                    Fail("StellarConvoyage 启动失败：" + detail + "\n\n日志：" + _logPath + "\n\n" + TailLog());
                    try
                    {
                        if (!child.HasExited) child.Kill();
                    }
                    catch { }
                    return 4;
                }

                Log("server ready at " + url);
                if (openBrowser)
                {
                    OpenBrowser(url);
                }
                else
                {
                    Log("browser not opened (default); use --browser to open it");
                }

                child.WaitForExit();
                Log("python exited with code " + child.ExitCode);
                return child.ExitCode;
            }
            catch (Exception ex)
            {
                Fail("StellarConvoyage 启动异常：" + ex.Message);
                return 1;
            }
        }

        private static string Quote(string value)
        {
            return "\"" + value.Replace("\"", "\\\"") + "\"";
        }

        private static PythonInfo FindPython()
        {
            string configured = Environment.GetEnvironmentVariable("VMS_PYTHON");
            if (!string.IsNullOrEmpty(configured) && File.Exists(configured))
            {
                return MakePythonInfo(configured);
            }

            string path = Environment.GetEnvironmentVariable("PATH") ?? "";
            string[] parts = path.Split(new char[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
            for (int pass = 0; pass < 2; pass++)
            {
                string name = pass == 0 ? "pythonw.exe" : "python.exe";
                for (int i = 0; i < parts.Length; i++)
                {
                    try
                    {
                        string candidate = Path.Combine(parts[i].Trim(), name);
                        if (File.Exists(candidate)) return MakePythonInfo(candidate);
                    }
                    catch { }
                }
            }

            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string programFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
            string[] candidates = new string[]
            {
                Path.Combine(local, "Programs", "Python", "Python311", "pythonw.exe"),
                Path.Combine(local, "Programs", "Python", "Python310", "pythonw.exe"),
                Path.Combine(programFiles, "Python311", "pythonw.exe"),
                Path.Combine(programFiles, "Python310", "pythonw.exe")
            };
            for (int i = 0; i < candidates.Length; i++)
            {
                if (File.Exists(candidates[i])) return MakePythonInfo(candidates[i]);
            }

            string pyw = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "pyw.exe");
            if (File.Exists(pyw))
            {
                PythonInfo info = new PythonInfo();
                info.Path = pyw;
                info.Prefix = "-3 ";
                return info;
            }
            return null;
        }

        private static PythonInfo MakePythonInfo(string path)
        {
            PythonInfo info = new PythonInfo();
            info.Path = path;
            string name = Path.GetFileName(path).ToLowerInvariant();
            info.Prefix = (name == "py.exe" || name == "pyw.exe") ? "-3 " : "";
            return info;
        }

        private static bool IsHealthy(int port)
        {
            try
            {
                HttpWebRequest request = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + port + "/api/health");
                request.Method = "GET";
                request.Timeout = 700;
                request.ReadWriteTimeout = 700;
                request.Proxy = null;
                using (HttpWebResponse response = (HttpWebResponse)request.GetResponse())
                using (StreamReader reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                {
                    string text = reader.ReadToEnd();
                    return text.IndexOf("\"ok\":true", StringComparison.Ordinal) >= 0;
                }
            }
            catch
            {
                return false;
            }
        }

        private static void OpenBrowser(string url)
        {
            try
            {
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            }
            catch (Exception ex)
            {
                Log("open browser failed: " + ex.Message);
            }
        }

        private static void Fail(string message)
        {
            Log("ERROR " + message.Replace("\r", " ").Replace("\n", " | "));
            Console.Error.WriteLine();
            Console.Error.WriteLine("[StellarConvoyage] " + message);
            Console.Error.WriteLine("日志：" + _logPath);
        }

        private static void Log(string message)
        {
            try
            {
                Console.WriteLine(DateTime.Now.ToString("HH:mm:ss") + " " + message);
            }
            catch { }
            try
            {
                if (string.IsNullOrEmpty(_logPath)) return;
                lock (LogLock)
                {
                    File.AppendAllText(_logPath, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + message + Environment.NewLine, Encoding.UTF8);
                }
            }
            catch { }
        }

        private static string TailLog()
        {
            try
            {
                if (!File.Exists(_logPath)) return "";
                string text = File.ReadAllText(_logPath, Encoding.UTF8);
                return text.Length <= 2000 ? text : text.Substring(text.Length - 2000);
            }
            catch
            {
                return "";
            }
        }

        private static void ShowHelp()
        {
            Console.WriteLine(
                "StellarConvoyage.exe [--port 6880] [--browser] [--no-sync]\n\n" +
                "默认启动本地服务，不自动打开浏览器。\n" +
                "--port       指定端口，默认 6880\n" +
                "--browser    启动后打开浏览器\n" +
                "--no-browser 兼容旧参数（默认即不打开）\n" +
                "--no-sync    启动时不自动同步数据\n\n" +
                "环境变量 VMS_PYTHON 可指定 python.exe/pythonw.exe 路径。\n" +
                "日志：logs\\launcher.log");
        }

        // ------------------------------------------------------------------
        // Job object：父进程被结束（任务管理器）时一并结束 Python 子进程
        // ------------------------------------------------------------------
        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
        {
            public long PerProcessUserTimeLimit;
            public long PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize;
            public UIntPtr MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass;
            public uint SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct IO_COUNTERS
        {
            public ulong ReadOperationCount;
            public ulong WriteOperationCount;
            public ulong OtherOperationCount;
            public ulong ReadTransferCount;
            public ulong WriteTransferCount;
            public ulong OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        {
            public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
            public IO_COUNTERS IoInfo;
            public UIntPtr ProcessMemoryLimit;
            public UIntPtr JobMemoryLimit;
            public UIntPtr PeakProcessMemoryUsed;
            public UIntPtr PeakJobMemoryUsed;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string lpName);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetInformationJobObject(IntPtr hJob, int infoType, IntPtr lpJobObjectInfo, uint cbJobObjectInfoLength);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr hObject);

        private const int JobObjectExtendedLimitInformation = 9;
        private const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000;

        private static void AttachKillOnCloseJob(Process child)
        {
            try
            {
                _jobHandle = CreateJobObject(IntPtr.Zero, null);
                if (_jobHandle == IntPtr.Zero)
                {
                    Log("CreateJobObject failed; fallback to ProcessExit kill");
                    return;
                }
                JOBOBJECT_EXTENDED_LIMIT_INFORMATION info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                int length = Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
                IntPtr pointer = Marshal.AllocHGlobal(length);
                try
                {
                    Marshal.StructureToPtr(info, pointer, false);
                    bool configured = SetInformationJobObject(_jobHandle, JobObjectExtendedLimitInformation, pointer, (uint)length);
                    bool assigned = AssignProcessToJobObject(_jobHandle, child.Handle);
                    Log("job object configured=" + configured + "; assigned=" + assigned);
                    if (!configured || !assigned)
                    {
                        CloseHandle(_jobHandle);
                        _jobHandle = IntPtr.Zero;
                    }
                }
                finally
                {
                    Marshal.FreeHGlobal(pointer);
                }
            }
            catch (Exception ex)
            {
                Log("job object failed: " + ex.Message);
                if (_jobHandle != IntPtr.Zero)
                {
                    CloseHandle(_jobHandle);
                    _jobHandle = IntPtr.Zero;
                }
            }
        }
    }
}

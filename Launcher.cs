using System;
using System.IO;
using System.Drawing;
using System.Diagnostics;
using System.Windows.Forms;
using System.Threading.Tasks;

class Unitra : Form {
    readonly Label message = new Label { Left=22, Top=58, Width=470, Height=50 };
    readonly ProgressBar bar = new ProgressBar { Left=22, Top=115, Width=460, Style=ProgressBarStyle.Marquee };
    readonly Button start = new Button { Left=260, Top=158, Width=220, Height=36, Text="Установить и запустить" };
    readonly string folder = AppDomain.CurrentDomain.BaseDirectory;
    readonly object logLock = new object();
    string stage = "Подготовка";
    bool installing;
    bool portable;

    Unitra() {
        Text = "Unitra  •  Игровой переводчик";
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(506, 214);
        Font = new Font("Segoe UI", 10);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        Controls.Add(new Label {Left=20, Top=14, Width=440, Height=36,
            Font=new Font("Segoe UI",16,FontStyle.Bold), Text="Unitra • Перевод на русский"});
        Controls.AddRange(new Control[]{message,bar,start});
        portable = File.Exists(Path.Combine(folder, "Data", "app.py"));
        if (portable) folder = Path.Combine(folder, "Data");
        Directory.SetCurrentDirectory(folder);
        bar.Visible = false;
        message.Text = "Для установки нужны интернет и 6 ГБ свободного места. После установки перевод работает без сети.";
        start.Click += delegate { Install(); };
        Shown += delegate {
            if (portable || File.Exists(@".runtime\installed")) Launch();
        };
        FormClosing += (s, e) => { if (installing) { e.Cancel = true; WindowState = FormWindowState.Minimized; } };
        var timer = new Timer { Interval=900 };
        timer.Tick += delegate {
            if (!installing) return;
            long mb = 0;
            if (Directory.Exists("models"))
                foreach (string f in Directory.GetFiles("models","*.part",SearchOption.AllDirectories)) {
                    try {mb += new FileInfo(f).Length/1048576;} catch(IOException){}
                }
            message.Text = stage + (mb>0 ? "   •   " + mb + " МБ" : "") +
                "\nУстановка может занять несколько минут. Окно можно свернуть.";
        };
        timer.Start();
    }

    void Output(object sender, DataReceivedEventArgs e) {
        if (e.Data == null) return;
        switch (e.Data.Trim()) {
            case "UNITRA_PYTHON": stage="1/4  •  Загружаем Python"; break;
            case "UNITRA_PACKAGES": stage="2/4  •  Устанавливаем компоненты"; break;
            case "UNITRA_MODELS": stage="3/4  •  Загружаем языковые модели"; break;
            case "UNITRA_NVIDIA": stage="4/4  •  Настраиваем ускорение NVIDIA"; break;
        }
        lock(logLock) {
            try {File.AppendAllText("install.log", e.Data + Environment.NewLine);}
            catch (IOException) {}
        }
    }

    async void Install() {
        start.Enabled=false;
        installing=bar.Visible=true;
        try {
            File.WriteAllText("install.log", "");
            int code = await Task.Run(() => {
                var info = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
                    "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File setup.ps1") {
                    WorkingDirectory=folder, UseShellExecute=false, CreateNoWindow=true,
                    RedirectStandardError=true, RedirectStandardOutput=true
                };
                using (var p = new Process {StartInfo=info}) {
                    p.OutputDataReceived+=Output;
                    p.ErrorDataReceived+=Output;
                    p.Start();
                    p.BeginOutputReadLine();
                    p.BeginErrorReadLine();
                    p.WaitForExit();
                    return p.ExitCode;
                }
            });
            if (code!=0) throw new Exception("Проверьте интернет и свободное место. Подробности в install.log.");
            installing=false;
            Launch();
        } catch(Exception ex) {
            installing=bar.Visible=false;
            start.Enabled=true;
            start.Text="Повторить";
            message.Text="Ошибка установки. " + ex.Message;
            WindowState=FormWindowState.Normal;
        }
    }

    void Launch() {
        try {
            if (!File.Exists(Path.Combine(Environment.SystemDirectory,"msvcp140.dll"))) {
                if (MessageBox.Show("Для запуска нужен Microsoft Visual C++ x64. Открыть загрузку с сайта Microsoft? После установки запустите Unitra снова.",
                    "Unitra", MessageBoxButtons.YesNo) == DialogResult.Yes)
                    Process.Start("https://aka.ms/vs/17/release/vc_redist.x64.exe");
                Close();
                return;
            }
            Process.Start(new ProcessStartInfo(Path.Combine(folder,@".runtime\pythonw.exe"),"app.py") {
                WorkingDirectory=folder, UseShellExecute=false
            });
            Close();
        } catch(Exception ex) {
            MessageBox.Show("Распакуйте архив целиком в папку с правом записи.\n"+ex.Message, "Unitra");
            Close();
        }
    }

    [STAThread] static void Main() {
        Application.EnableVisualStyles();
        Application.Run(new Unitra());
    }
}

using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Windows.Forms;
using System.Security.Cryptography;
using System.Reflection;

class RoundSnipDesktop {
    static string root = AppDomain.CurrentDomain.BaseDirectory;
    static string Title = "RoundSnip 3.0";
    static string Digest(string path) {
        using (var f = File.OpenRead(path))
        using (var h = SHA256.Create())
            return BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant();
    }
    static void CopyBundle(string folder) {
        var manifest = Path.Combine(root,"bundle.sha256");
        foreach (var line in File.ReadLines(manifest,Encoding.UTF8)) {
            string rel=line.Substring(66);
            if (Path.IsPathRooted(rel) || rel.Contains("..") || rel.Contains(":"))
                throw new IOException("Invalid package path.");
            string src=Path.Combine(root,rel);
            string target=Path.Combine(folder,rel);
            if (!Path.GetFullPath(target).StartsWith(folder+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
                throw new IOException("Invalid destination.");
            if (Digest(src)!=line.Substring(0,64)) throw new IOException("Package file changed: "+rel);
            Directory.CreateDirectory(Path.GetDirectoryName(target));
            File.Copy(src,target,false);
        }
        File.Copy(manifest,Path.Combine(folder,"bundle.sha256"),false);
    }
    static void Shortcut(string folder, string dest) {
        dynamic ws=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        string name=Path.Combine(dest,Title+".lnk");
        if(File.Exists(name)) return;
        dynamic link=ws.CreateShortcut(name);
        link.TargetPath=Path.Combine(folder,"RoundSnip.exe");
        link.IconLocation=Path.Combine(folder,"RoundSnip.ico");
        link.WorkingDirectory=folder;
        link.Save();
    }
    [STAThread]
    static int Main(string[] args) {
        bool check=args.Length==1 && args[0]=="--check";
        try {
#if SETUP
            string dest=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","RoundSnip","3.0.0");
            if(check) {
                foreach (var line in File.ReadLines(Path.Combine(root,"bundle.sha256"),Encoding.UTF8))
                    if(Digest(Path.Combine(root,line.Substring(66)))!=line.Substring(0,64))return 2;
                return 0;
            }
            if(Directory.Exists(dest))throw new IOException("Version 3.0 is already installed in "+dest+". Open RoundSnip.exe there or use the portable copy.");
            if(MessageBox.Show("Install for this user in "+dest+" and add Desktop and Start menu shortcuts?",Title,
               MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes)return 0;
            string stage=dest+"-"+Guid.NewGuid().ToString("N");
            Directory.CreateDirectory(stage);
            CopyBundle(stage);
            Directory.Move(stage,dest);
            Shortcut(dest,Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory));
            Shortcut(dest,Environment.GetFolderPath(Environment.SpecialFolder.Programs));
            Process.Start(Path.Combine(dest,"RoundSnip.exe"));
            return 0;
#else
            string exe=Path.Combine(root,"runtime","pythonw.exe");
            string script=Path.Combine(root,check?"verify_bundle.py":"roundsnip.py");
            var start=new ProcessStartInfo(exe,"-B \""+script+"\"");
            start.WorkingDirectory=root;
            start.UseShellExecute=false;
            start.CreateNoWindow=true;
            foreach(var key in new[]{"PYTHONPATH","PYTHONHOME","ADITOR_ENGINE","ADITOR_FFMPEG","ADITOR_FFPROBE","QT_PLUGIN_PATH","QT_QPA_PLATFORM_PLUGIN_PATH"})
                start.EnvironmentVariables.Remove(key);
            if(check) {
                start.EnvironmentVariables["QT_QPA_PLATFORM"]="offscreen";
                start.EnvironmentVariables["PATH"]=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"System32");
            }
            if(!check && args.Length>0 && File.Exists(args[0]))start.Arguments+=" \""+Path.GetFullPath(args[0])+"\"";
            using(var proc=Process.Start(start)) {
                proc.WaitForExit();
                if(proc.ExitCode!=0 && !check)MessageBox.Show("RoundSnip exited unexpectedly. Extract the entire ZIP to a writable folder and try again.",Title);
                return proc.ExitCode;
            }
#endif
        } catch(Exception e) {
            if(!check)MessageBox.Show(e.Message,Title,MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        }
    }
}

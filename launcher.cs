using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Windows.Forms;
using System.Security.Cryptography;
using System.Reflection;

class RoundSnipDesktop {
    static string root = AppDomain.CurrentDomain.BaseDirectory;
    static string Title = "RoundSnip 13.0";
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
    static void CompressBundle(string folder) {
        var compact=Path.Combine(Environment.SystemDirectory,"compact.exe");
        if(!File.Exists(compact)) return;
        foreach(var line in File.ReadLines(Path.Combine(folder,"bundle.sha256"),Encoding.UTF8)) {
            string rel=line.Substring(66);
            string f=Path.Combine(folder,rel);
            string ext=Path.GetExtension(f).ToLowerInvariant();
            if((ext!=".exe" && ext!=".dll" && ext!=".pyd") || new FileInfo(f).Length<=2000000)continue;
            var info=new ProcessStartInfo(compact,"/C /I /Q /EXE:LZX \""+f+"\"");
            info.CreateNoWindow=true;
            info.UseShellExecute=false;
            using(var proc=Process.Start(info))proc.WaitForExit();
            if(Digest(f)!=line.Substring(0,64))throw new IOException("Storage check failed for "+rel);
        }
    }
    static bool ValidRuntime(string dir,string manifest) {
        if(!Path.IsPathRooted(dir) || dir.StartsWith(@"\\") || dir.Contains(";"))return false;
        if(!File.Exists(Path.Combine(dir,"pythonw.exe")))return false;
        int n=0;
        foreach(var line in File.ReadLines(manifest,Encoding.UTF8)) {
            string rel=line.Substring(66);
            if(Path.IsPathRooted(rel)||rel.Contains(":")||rel.Contains(".."))return false;
            string path=Path.Combine(dir,rel);
            if(!File.Exists(path)||Digest(path)!=line.Substring(0,64))return false;
            n++;
        }
        return n>500;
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
            string dest=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","RoundSnip","13.0.0");
            if(check) {
                foreach (var line in File.ReadLines(Path.Combine(root,"bundle.sha256"),Encoding.UTF8))
                    if(Digest(Path.Combine(root,line.Substring(66)))!=line.Substring(0,64))return 2;
                return 0;
            }
            if(Directory.Exists(dest))throw new IOException("Version 13.0 is already installed in "+dest+". Open RoundSnip.exe there or use the portable copy.");
            if(MessageBox.Show("Install for this user in "+dest+" and add Desktop and Start menu shortcuts?",Title,
               MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes)return 0;
            string stage=dest+"-"+Guid.NewGuid().ToString("N");
            Directory.CreateDirectory(stage);
            bool small=MessageBox.Show("Reduce space on disk using Windows LZX compression? This takes extra time during setup. Only the new copy is affected. On unsupported volumes files may remain uncompressed.",Title,MessageBoxButtons.YesNo,MessageBoxIcon.Question)==DialogResult.Yes;
            CopyBundle(stage);
            if(small)CompressBundle(stage);
            Directory.Move(stage,dest);
            Shortcut(dest,Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory));
            Shortcut(dest,Environment.GetFolderPath(Environment.SpecialFolder.Programs));
            Process.Start(Path.Combine(dest,"RoundSnip.exe"));
            return 0;
#else
            string exe=Path.Combine(root,"runtime","pythonw.exe");
            string script=Path.Combine(root,check?"verify_bundle.py":"roundsnip.py");
            string proof=Path.Combine(root,"runtime.sha256");
            bool minimal=File.Exists(proof);
            if(minimal) {
                string cfg=Path.Combine(root,".runtime","shared-runtime.txt");
                string dir=File.Exists(cfg)?File.ReadAllText(cfg).Trim():"";
                while(!ValidRuntime(dir,proof)) {
                    if(check)return 5;
                    using(var pick=new FolderBrowserDialog()) {
                        pick.Description="Minimal edition needs a trusted RoundSnip 10, 12 or 13 Full or Lite runtime folder. Select the existing runtime directory.";
                        pick.ShowNewFolderButton=false;
                        if(pick.ShowDialog()!=DialogResult.OK)return 0;
                        dir=pick.SelectedPath;
                        if(Directory.Exists(Path.Combine(dir,"runtime")))dir=Path.Combine(dir,"runtime");
                    }
                }
                if(!check)File.WriteAllText(cfg,dir);
                exe=Path.Combine(dir,"pythonw.exe");
                script=Path.Combine(root,"dev_boot.py");
            }
            var start=new ProcessStartInfo(exe,"-B \""+script+"\""+(minimal && check?" --verify-bundle":""));
            start.WorkingDirectory=root;
            start.UseShellExecute=false;
            start.CreateNoWindow=true;
            foreach(var key in new[]{"PYTHONPATH","PYTHONHOME","ADITOR_ENGINE","ADITOR_FFMPEG","ADITOR_FFPROBE","QT_PLUGIN_PATH","QT_QPA_PLATFORM_PLUGIN_PATH"})
                start.EnvironmentVariables.Remove(key);
            if(check) {
                start.EnvironmentVariables["QT_QPA_PLATFORM"]="offscreen";
                start.EnvironmentVariables["PATH"]=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"System32");
            }
            if(!File.Exists(Path.Combine(root,"tools","ffmpeg.exe"))) {
                string config=Path.Combine(root,".runtime","media-folder.txt");
                string tools=File.Exists(config)?File.ReadAllText(config).Trim():"";
                for(;;) {
                    string ff=Path.Combine(tools,"ffmpeg.exe"),probe=Path.Combine(tools,"ffprobe.exe");
                    if(Path.IsPathRooted(tools) && !tools.StartsWith(@"\\") && !tools.Contains(";") &&
                       File.Exists(ff) && File.Exists(probe) &&
                       Digest(ff)=="c4b2d657f5199828cf319186211f3e705efb5304c8578de1f61a54d337fb33de" &&
                       Digest(probe)=="8bad771f1e2858af41a378e0662d3abb8822c9ec292e42245625ec1908e7ac41") {
                        start.EnvironmentVariables["ADITOR_FFMPEG"]=ff;
                        start.EnvironmentVariables["ADITOR_FFPROBE"]=probe;
                        start.EnvironmentVariables["PATH"]=tools+";"+start.EnvironmentVariables["PATH"];
                        if(!check)File.WriteAllText(config,tools);
                        break;
                    }
                    if(check)return 4;
                    using(var folder=new FolderBrowserDialog()){
                        folder.Description="RoundSnip Lite requires the matching FFmpeg and FFprobe. Select the tools folder inside RoundSnip Dev or a compatible full 8.0, 9.0, 10.0, 12.0 or 13.0 copy.";
                        folder.ShowNewFolderButton=false;
                        if(folder.ShowDialog()!=DialogResult.OK)return 0;
                        tools=folder.SelectedPath;
                        if(!File.Exists(Path.Combine(tools,"ffmpeg.exe")))tools=Path.Combine(tools,"tools");
                    }
                }
            }
            if(!check && args.Length>0 && File.Exists(args[0]))start.Arguments+=" \""+Path.GetFullPath(args[0])+"\"";
            using(var proc=Process.Start(start)) {
                proc.WaitForExit();
                if(proc.ExitCode!=0 && !check)MessageBox.Show("RoundSnip exited unexpectedly. Extract the entire archive to a writable folder and try again.",Title);
                return proc.ExitCode;
            }
#endif
        } catch(Exception e) {
            if(!check)MessageBox.Show(e.Message,Title,MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        }
    }
}


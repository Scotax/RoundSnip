"""Assemble only explicit clean inputs. Never archive a working .runtime or user media."""
import hashlib,os,sys,shutil,subprocess as sp,zipfile,uuid
from pathlib import Path
from updater import VERSION
root=Path(__file__).resolve().parent
dist=root/"outputs"/"Windows"
name=f"RoundSnip-{VERSION}-Windows-x64"
# Build into a new directory so a running portable copy never blocks a rebuild
# or contributes cached analysis or recordings to the release.
bundle=dist/("RoundSnip "+VERSION)
if bundle.exists():bundle=dist/("RoundSnip "+VERSION+"-"+uuid.uuid4().hex[:8])
python=Path(sys.base_prefix)
site=Path(sys.prefix)/"Lib"/"site-packages"
scripts="""acceleration automation batch clipper editing facecam feed_timing link_import live_capture
replay_hud review_player roundsnip signals_hud studio_media studio_preview updater verify_bundle""".split()
static="""RoundSnip.ico up.svg chevron.svg studio.qss START-HERE.txt launcher.cs requirements-studio.txt""".split()

def copy(src,dst):
    if not src.is_file():raise FileNotFoundError(src)
    dst.parent.mkdir(exist_ok=True,parents=True)
    if not dst.exists() or src.stat().st_mtime_ns!=dst.stat().st_mtime_ns or src.stat().st_size!=dst.stat().st_size:
        shutil.copy2(src,dst)

def tree(src,dest,exclude=()):
    if not src.is_dir():raise FileNotFoundError(src)
    for p in src.rglob("*"):
        rel=p.relative_to(src)
        if p.is_dir() or "__pycache__" in rel.parts or p.suffix in (".pyc",".pyo",".pdb") or set(rel.parts)&set(exclude):continue
        copy(p,dest/rel)

def prepare():
    dist.mkdir(exist_ok=True,parents=True)
    for n in [s+".py" for s in scripts]+static+[".runtime/aditor.exe",".runtime/deno.exe",
              "tools/ffmpeg.exe","tools/ffprobe.exe","tools/yt-dlp.exe",
              "models/yunet.onnx","models/LICENSE-YuNet.txt","models/ggml-tiny.bin","models/LICENSE-Whisper.txt"]:
        copy(root/n,bundle/n)
    upstream=Path("upstream/Aditor")
    for rel in ("LICENSE","THIRD_PARTY_NOTICES.md","engine/Cargo.lock","engine/Cargo.toml","engine/README.md"):
        copy(root/upstream/rel,bundle/upstream/rel)
    for rel in ("templates","engine/src"):
        tree(root/upstream/rel,bundle/upstream/rel)
    runtime=bundle/"runtime"
    for n in ("python.exe","pythonw.exe","python314.dll","python3.dll","vcruntime140.dll","vcruntime140_1.dll","LICENSE.txt"):
        copy(python/n,runtime/n)
    for p in (python/"DLLs").iterdir():
        if p.suffix in (".pyd",".dll") and not p.name.startswith(("_test","_tkinter","tcl","tk8","_ctypes_test")):
            copy(p,runtime/"DLLs"/p.name)
    tree(python/"Lib",runtime/"Lib",("site-packages","idlelib","test","tests","venv","ensurepip","tkinter","turtledemo"))
    (runtime/"python314._pth").write_text("..\n.\nDLLs\nLib\nLib/site-packages\n",encoding="ascii")
    target=runtime/"Lib"/"site-packages"
    for lib in ("cv2","numpy","numpy.libs","shiboken6"):
        tree(site/lib,target/lib,("tests","test"))
    for lib in site.glob("*.dist-info"):
        if lib.name.startswith("pip"):continue
        for p in lib.rglob("*"):
            if p.is_file() and ("licenses" in p.parts or p.name.startswith(("LICENSE","COPYING"))):
                copy(p,target/p.relative_to(site))
    qt=site/"PySide6"
    dest=target/"PySide6"
    modules="Core Gui Widgets Network Multimedia OpenGL Svg Test Concurrent Xml DBus Qml QmlModels Quick OpenGLWidgets PrintSupport ShaderTools".split()
    for p in qt.iterdir():
        if p.is_file() and (p.suffix==".py" or p.name in ["Qt6"+m+".dll" for m in modules]
          or (p.suffix==".dll" and not p.name.startswith("Qt6"))
          or (p.suffix==".pyd" and any(p.name.startswith("Qt"+m+".") for m in modules))):
            copy(p,dest/p.name)
    for n in ("platforms","imageformats","styles","iconengines","multimedia","tls","networkinformation"):
        tree(qt/"plugins"/n,dest/"plugins"/n)
    compiler=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    for title in ("RoundSnip","Setup"):
        args=[str(compiler),"/nologo","/target:winexe","/platform:x64","/optimize+","/reference:Microsoft.CSharp.dll",
              "/reference:System.Windows.Forms.dll","/win32icon:RoundSnip.ico","/out:"+str(bundle/(title+".exe"))]
        if title=="Setup":args+=["/define:SETUP"]
        sp.run(args+["launcher.cs"],cwd=root,check=True)
    notices="""Components in the Windows package

Python runtime and license in runtime/LICENSE.txt
PySide6, Qt and Shiboken libraries in runtime/Lib/site-packages under their applicable open source licenses.
https://code.qt.io/cgit/pyside/pyside-setup.git/
https://download.qt.io/official_releases/qt/
NumPy and OpenCV packages include notices under runtime/Lib/site-packages.
YuNet and OpenAI Whisper Tiny licenses in models.
Whisper weights https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-tiny.bin
Aditor engine v0.4.11, templates, engine source and notices in upstream/Aditor.
https://github.com/ShiQu1218/Aditor/tree/v0.4.11
RoundSnip uses a separate FFmpeg build. The FFmpeg section of Aditor's notices describes upstream Aditor only.
https://github.com/FFmpeg/FFmpeg/tree/33b215d155
https://github.com/BtbN/FFmpeg-Builds
https://github.com/yt-dlp/yt-dlp/releases/tag/2026.12.12
https://github.com/denoland/deno/tree/v2.9.9
https://github.com/denoland/deno/blob/v2.9.9/LICENSE.md

"""
    for cmd in (["tools/ffmpeg.exe","-version"],["tools/ffmpeg.exe","-L"],[".runtime/deno.exe","--version"]):
        notices+=sp.check_output(cmd,cwd=root,stderr=sp.STDOUT).decode(errors="replace")+"\n"
    (bundle/"THIRD-PARTY.txt").write_text(notices,encoding="utf8")
    for file in (root/"notices").glob("*.txt"):copy(file,bundle/"notices"/file.name)
    manifest=bundle/"bundle.sha256"
    entries=[]
    for p in sorted(bundle.rglob("*")):
        if not p.is_file() or p==manifest:continue
        rel=p.relative_to(bundle)
        if rel.parts[:2]==("runtime","Lib") and p.name=="mypy.ini":continue
        if (rel.parts[0] in ("Shorts","Recordings","outputs","__pycache__") or
            p.suffix.lower() in (".mp4",".mov",".mkv",".webm",".lnk",".pyc",".ini",".srt")
            or "__pycache__" in rel.parts or
            (rel.parts[0]==".runtime" and str(rel) not in (r".runtime\aditor.exe",r".runtime\deno.exe"))):
            raise ValueError(f"Unexpected private or generated file: {rel}")
        with p.open("rb") as f:entries.append(hashlib.file_digest(f,"sha256").hexdigest()+"  "+str(rel))
    manifest.write_text("\n".join(entries)+"\n",encoding="utf8")
    print("Bundle",bundle,len(entries),"files",flush=True)

def check():
    flags=sp.CREATE_NO_WINDOW
    for n in ("Setup.exe","RoundSnip.exe"):
        result=sp.run([str(bundle/n),"--check"],cwd=bundle,timeout=125,creationflags=flags)
        print(n,"check",result.returncode,flush=True)
        if result.returncode:raise RuntimeError(n+" validation failed")

def archive():
    target=dist/(name+".zip")
    tmp=dist/(name+"-"+uuid.uuid4().hex+".part")
    with zipfile.ZipFile(tmp,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=2) as z:
        for line in (bundle/"bundle.sha256").read_text(encoding="utf8").splitlines():
            rel=line[66:]
            z.write(bundle/rel,name+"/"+rel)
        z.write(bundle/"bundle.sha256",name+"/bundle.sha256")
    with zipfile.ZipFile(tmp) as z:
        bad=z.testzip()
        if bad:raise RuntimeError(bad)
    tmp.replace(target)
    with target.open("rb") as f:sha=hashlib.file_digest(f,"sha256").hexdigest()
    target.with_suffix(".zip.sha256").write_text(sha+"  "+target.name+"\n")
    print(target,target.stat().st_size,sha,flush=True)
if __name__=="__main__":
    prepare()
    check()
    if "--check-only" not in sys.argv:archive()

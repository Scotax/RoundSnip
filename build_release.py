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
replay_hud review_player roundsnip signals_hud studio_media studio_preview updater verify_bundle creator extensions insights workspace director finishing games game_lab intake workbench scout soundtrack tracks7 publish youtube_api precision studio8 intelligence selective control9 creator9 engine10 topics10 autopilot local12 library12 studio12 edit12 games12 cloud12 cut13 lab13 creator13 dev_boot""".split()
static="""RoundSnip.ico up.svg chevron.svg check.svg studio.qss START-HERE.txt PRIVACY.md RELEASE.md launcher.cs requirements-studio.txt""".split()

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

def trimmed(relative):
    rel=relative.as_posix()
    return (rel.startswith(tuple("Lib/"+d+"/" for d in ["__phello__","sqlite3","pydoc_data","curses","dbm","wsgiref","xmlrpc","site-packages/numpy/f2py","site-packages/numpy/distutils"]))
            or relative.parent==Path("Lib") and relative.name in ["turtle.py","turtledemo.py","antigravity.py","this.py","pstats.py","profile.py","cProfile.py","pickletools.py","tabnanny.py","trace.py","zipapp.py","mailbox.py","ftplib.py","imaplib.py","poplib.py","smtplib.py","nntplib.py","netrc.py","telnetlib.py","smtpd.py"])

def prepare():
    dist.mkdir(exist_ok=True,parents=True)
    for n in [s+".py" for s in scripts]+static+[".runtime/aditor.exe",
              "tools/ffmpeg.exe","tools/ffprobe.exe",
              "models/yunet.onnx","models/LICENSE-YuNet.txt","models/LICENSE-Whisper.txt"]:
        copy(root/n,bundle/n)
    upstream=Path("upstream/Aditor")
    for rel in ("LICENSE","THIRD_PARTY_NOTICES.md","engine/Cargo.lock","engine/Cargo.toml","engine/README.md"):
        copy(root/upstream/rel,bundle/upstream/rel)
    from release_tools import upstream_files
    for item in upstream_files(root):
        copy(root/item,bundle/item)
    runtime=bundle/"runtime"
    # A portable 3.x runtime also works on PCs without a system Python.
    base=root/"runtime"
    if not (base/"python314.dll").exists():base=dist/"RoundSnip 3.0.0"/"runtime"
    if not (base/"python314.dll").exists():
        raise RuntimeError("Provide the RoundSnip Python 3.14 runtime in runtime/ or the 3.0.0 build directory.")
    # Build from reviewed dependencies only. Extra site packages and working state stay behind.
    from release_tools import dependencies,checked
    for rel,digest in dependencies(root):
        src=base/Path(*rel.parts[1:]) if rel.parts[0]=="runtime" else root/rel
        checked(src,digest)
        copy(src,bundle/rel)
        checked(bundle/rel,digest)
    compiler=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    for title in ("RoundSnip","Setup"):
        args=[str(compiler),"/nologo","/target:winexe","/platform:x64","/optimize+","/reference:Microsoft.CSharp.dll",
              "/reference:System.Windows.Forms.dll","/win32icon:RoundSnip.ico","/out:"+str(bundle/(title+".exe"))]
        if title=="Setup":args+=["/define:SETUP"]
        sp.run(args+["launcher.cs"],cwd=root,check=True)
    notices="""Components in the Windows package

The separate Links pack provides yt-dlp and Deno. Captions supplies Whisper weights.\nPython runtime and license in runtime/LICENSE.txt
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
    for cmd in (["tools/ffmpeg.exe","-version"],["tools/ffmpeg.exe","-L"]):
        notices+=sp.check_output(cmd,cwd=root,stderr=sp.STDOUT).decode(errors="replace")+"\n"
    (bundle/"THIRD-PARTY.txt").write_text(notices,encoding="utf8")
    for filename in ("Deno.txt","FFmpeg-GPL.txt","LGPL.txt","yt-dlp.txt"):
        copy(root/"notices"/filename,bundle/"notices"/filename)
    manifest=bundle/"bundle.sha256"
    entries=[]
    for p in sorted(bundle.rglob("*")):
        if not p.is_file() or p==manifest:continue
        rel=p.relative_to(bundle)
        allowed_ini=rel.as_posix() in {"runtime/Lib/tomllib/mypy.ini","runtime/Lib/_pyrepl/mypy.ini"}
        if (rel.parts[0] in ("Shorts","Recordings","outputs","__pycache__") or
            not allowed_ini and p.suffix.lower() in (".mp4",".mov",".mkv",".webm",".lnk",".pyc",".ini",".srt")
            or "__pycache__" in rel.parts or
            (rel.parts[0]==".runtime" and str(rel) not in (r".runtime\aditor.exe",r".runtime\deno.exe"))):
            raise ValueError(f"Unexpected private or generated file: {rel}")
        with p.open("rb") as f:entries.append(hashlib.file_digest(f,"sha256").hexdigest()+"  "+str(rel))
    manifest.write_text("\n".join(entries)+"\n",encoding="utf8")
    print("Bundle",bundle,len(entries),"files",flush=True)

def lite_bundle(source,destination,minimal=False):
    # Reuse the full build's reviewed file list. Lite asks for a verified media tools folder.
    if destination.exists():raise FileExistsError(destination)
    entries=[]
    runtime_rows=[]
    for row in (source/"bundle.sha256").read_text(encoding="utf-8").splitlines():
        rel=Path(row[66:])
        if rel.as_posix() in ("tools/ffmpeg.exe","tools/ffprobe.exe"):continue
        if rel.is_absolute() or ".." in rel.parts:raise ValueError("Invalid manifest entry")
        if minimal and rel.parts[0]=="runtime":
            runtime_rows.append(row[:66]+str(Path(*rel.parts[1:])))
            continue
        copy(source/rel,destination/rel)
        entries.append(row)
    if minimal:
        proof=destination/"runtime.sha256"
        proof.write_text("\n".join(runtime_rows)+"\n",encoding="utf8")
        entries.append(hashlib.sha256(proof.read_bytes()).hexdigest()+"  runtime.sha256")
    (destination/"bundle.sha256").write_text("\n".join(entries)+"\n",encoding="utf8")
    return destination

def check():
    flags=sp.CREATE_NO_WINDOW
    for n in ("Setup.exe","RoundSnip.exe"):
        result=sp.run([str(bundle/n),"--check"],cwd=bundle,timeout=225,creationflags=flags)
        print(n,"check",result.returncode,flush=True)
        if result.returncode:raise RuntimeError(n+" validation failed")

def packs():
    dist.mkdir(exist_ok=True,parents=True)
    from extensions import PACKS
    for name,files in PACKS.items():
        if not all((root/f).exists() for f in files):continue
        target=dist/f"RoundSnip-{VERSION}-{name}.zip"
        with zipfile.ZipFile(target,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=7) as z:
            for rel,digest in files.items():
                with (root/rel).open("rb") as f:
                    if hashlib.file_digest(f,"sha256").hexdigest()!=digest:
                        raise ValueError("Unrecognized optional pack file: "+rel)
                z.write(root/rel,rel)
            for n in ("notices/Deno.txt","notices/yt-dlp.txt") if name=="Links" else ("models/LICENSE-Whisper.txt",):
                z.write(root/n,n)
        checksum(target)

def checksum(target):
    with target.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
    target.with_suffix(target.suffix+".sha256").write_text(digest+"  "+target.name+"\n")
    print(target,target.stat().st_size,flush=True)

def archive():
    # Keep both media executables in one solid block so their common code compresses once.
    seven=shutil.which("7z") or str(Path(os.environ["ProgramFiles"])/"7-Zip/7z.exe")
    target=dist/(name+".7z")
    tmp=dist/(uuid.uuid4().hex+".7z")
    sp.run([seven,"a",str(tmp),"-mx=9","-md=256m","-mfb=160","-mmt=2","-myx=9","-ms=on","tools"],cwd=bundle,check=True)
    sp.run([seven,"a",str(tmp),"-mx=9","-md=128m","-mfb=160","-mmt=2","-myx=9","-ms=on","-x!tools","*"],cwd=bundle,check=True)
    sp.run([seven,"t",str(tmp)],check=True)
    tmp.replace(target)
    checksum(target)
if __name__=="__main__":
    if "--packs" in sys.argv:packs()
    else:
        prepare()
        check()
        if "--check-only" not in sys.argv:
            if "--lite" in sys.argv or "--minimal" in sys.argv:
                minimal="--minimal" in sys.argv
                kind="Minimal" if minimal else "Lite"
                bundle=lite_bundle(bundle,bundle.with_name(bundle.name+" "+kind),minimal)
                name+="-"+kind
                seven=shutil.which("7z") or str(Path(os.environ["ProgramFiles"])/"7-Zip/7z.exe")
                target=dist/(name+".7z")
                if target.exists():raise FileExistsError(target)
                sp.run([seven,"a",str(target),"-mx=9","-md=128m","-mfb=160","-mmt=2","-myx=9","-ms=on","*"],cwd=bundle,check=True)
                checksum(target)
            else:archive()
            packs()

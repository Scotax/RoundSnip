"""Make a data-only overlay for an earlier portable bundle. Never read user projects."""
from pathlib import Path
import argparse,hashlib,re,zipfile
from build_release import VERSION,checksum

def manifest(folder):
    rows={}
    for line in (folder/"bundle.sha256").read_text(encoding="utf-8").splitlines():
        path=Path(line[66:])
        if (not re.fullmatch("[a-f0-9]{64}  ",line[:66]) or not path.parts or path.anchor or
            ".." in path.parts or ":" in str(path) or path in rows):
            raise ValueError("Invalid bundle manifest")
        rows[path]=line[:64]
    return rows

def make(previous,current,old_version):
    previous=Path(previous).resolve()
    current=Path(current).resolve()
    if not re.fullmatch(r"\d+\.\d+\.\d+",old_version):raise ValueError("Use a three-part version")
    old=manifest(previous)
    new=manifest(current)
    retired=old.keys()-new.keys()
    retired9={Path(f) for f in ["runtime/Lib/pydoc_data/topics.py","runtime/DLLs/sqlite3.dll","runtime/DLLs/_sqlite3.pyd","runtime/DLLs/winsound.pyd",
        *("runtime/Lib/site-packages/PySide6/plugins/imageformats/"+k for k in ("qicns.dll","qtga.dll","qtiff.dll","qwbmp.dll","qwebp.dll")),
        *("runtime/Lib/site-packages/PySide6/plugins/platforms/"+k for k in ("qdirect2d.dll","qminimal.dll"))]}
    retired-=retired9
    from build_release import trimmed
    retired={f for f in retired if not (f.parts[0]=="runtime" and trimmed(Path(*f.parts[1:])))}
    retired={f for f in retired if not (f.parts[0]=="runtime" and f.suffix.lower() in (".pyi",".h",".lib",".pxd",".cmake",".typed",".c",".pyx",".ctypes",".ini"))}
    if any(f.name not in {"Qt6Quick.dll","Qt6QmlModels.dll","Qt6Qml.dll","pyside6qml.abi3.dll","Qt6ShaderTools.dll","Qt6DBus.dll","Qt6Xml.dll","Qt6PrintSupport.dll","Qt6OpenGLWidgets.dll","Qt6Concurrent.dll","Qt6Test.dll","opengl32sw.dll","qpdf.dll"} or f.parts[:4]!=("runtime","Lib","site-packages","PySide6") for f in retired):
        raise ValueError("Removed files require a clean install.")
    changed=[f for f,v in new.items() if old.get(f)!=v]
    if not changed:raise ValueError("No changes.")
    for f in changed:
        if not (current/f).resolve().is_relative_to(current):raise ValueError("Unexpected bundle link")
        with (current/f).open("rb") as src:
            if hashlib.file_digest(src,"sha256").hexdigest()!=new[f]:raise ValueError("File changed: "+str(f))
    archive=current.parent/f"RoundSnip-{old_version}-to-{VERSION}-patch.zip"
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for f in changed+[Path("bundle.sha256")]:z.write(current/f,f)
    checksum(archive)
    return archive

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous",type=Path)
    parser.add_argument("current",type=Path)
    parser.add_argument("old_version")
    args=parser.parse_args()
    make(args.previous,args.current,args.old_version)

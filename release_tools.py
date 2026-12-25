"""Reproduce the dependency set and create a clean developer archive."""
import hashlib,os,zipfile,re
from pathlib import Path

def checked(path,digest):
    if path.is_symlink() or not path.is_file():raise ValueError(f"Missing or redirected dependency {path}")
    with path.open("rb") as f:
        if hashlib.file_digest(f,"sha256").hexdigest()!=digest:raise ValueError(f"Dependency differs from the release list {path}")

def dependencies(root):
    rows=[]
    for line in (root/"dependencies.sha256").read_text(encoding="ascii").splitlines():
        rel=Path(line[66:])
        if (not re.fullmatch(r"[0-9a-f]{64}  ",line[:66]) or rel.anchor or not rel.parts or ".." in rel.parts or ":" in str(rel)
            or (rel.parts[0]!="runtime" and rel.as_posix() not in (".runtime/aditor.exe","tools/ffmpeg.exe","tools/ffprobe.exe","models/yunet.onnx"))):
            raise ValueError("Invalid dependency manifest")
        rows.append((rel,line[:64]))
    if len({x for x,_ in rows})!=829 or len(rows)!=829:raise ValueError("Incomplete dependency manifest")
    return rows

def upstream_files(root):
    for row in (root/"upstream.sha256").read_text(encoding="utf8").splitlines():
        rel=Path(row[66:])
        if rel.parts[:2]!=("upstream","Aditor") or ".." in rel.parts or ":" in str(rel):raise ValueError("Invalid upstream entry")
        if not (root/rel).resolve().is_relative_to(root.resolve()):raise ValueError("Unexpected redirect")
        checked(root/rel,row[:64])
        yield rel

def source(root,dist):
    import build_release as b
    names=[s+".py" for s in b.scripts]+b.static
    names+="""README.md UPGRADE.md CONTRIBUTING.md .gitignore .gitattributes dependencies.sha256 upstream.sha256
    Start_RoundSnip.cmd Clip_Video.cmd setup-engine.ps1 run-checks.ps1 bootstrap.ps1 release_tools.py
    make_patch.py build_release.py quickstart.py examples/moments.json models/LICENSE-Whisper.txt models/LICENSE-YuNet.txt
    notices/Deno.txt notices/FFmpeg-GPL.txt notices/LGPL.txt notices/yt-dlp.txt""".split()
    names+=[f"test_{k}.py" for k in "clipper links replay review rounds studio timing upgrade v4 v6 v7 v8 v9 v10 v12 v13 youtube".split()]
    paths={Path(k.replace("_"," ") if k.endswith(".cmd") else k) for k in names}
    paths.update(upstream_files(root))
    fixture=Path("upstream/Aditor/engine/tests")
    paths.update(fixture/n for n in ("fixtures/valorant/outlined-player-background.png","parity/phase_b.json","parity/media/knocks.mp4"))
    checked(root/fixture/"parity/media/knocks.mp4","41523e145df3a73783176e37ed946e3fc073957464f935664531741ceeba148c")
    dist.mkdir(parents=True,exist_ok=True)
    out=dist/f"RoundSnip-{b.VERSION}-Source.zip"
    with zipfile.ZipFile(out,"x",zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for rel in sorted(paths):
            p=root/rel
            if not p.is_file() or p.resolve()!=p.absolute() or p.stat().st_size>5_000_000:raise ValueError(f"Unexpected source path {rel}")
            data=p.read_bytes()
            if p.suffix.lower() not in (".png",".mp4",".ico") and re.search(rb"(?i)(?:[a-z]:\\users\\[^\\\s]+\\|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|AIza[\w-]{33,}|ghp_\w{30,}|ya29\.[\w.-]{25,})",data):
                raise ValueError(f"Check source for private data {rel}")
            info=zipfile.ZipInfo(rel.as_posix(),(2026,1,1,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,data)
    with zipfile.ZipFile(out) as z:
        if z.testzip() or set(z.namelist())!={p.as_posix() for p in paths}:raise ValueError("Source archive verification failed")
    b.checksum(out)
    return out

if __name__=="__main__":
    import build_release as b
    source(b.root,b.dist)

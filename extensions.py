"""Optional offline extension packs. Only known files with pinned hashes can be installed."""
from pathlib import Path
from hashlib import sha256
import zipfile,tempfile,os
import clipper

PACKS={
    "CaptionsLite":{"models/ggml-tiny-q5_1.bin":"818710568da3ca15689e31a743197b520007872ff9576237bda97bd1b469c3d7"},
    "Captions":{"models/ggml-tiny.bin":"be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21"},
    "Links":{"tools/yt-dlp.exe":"4ecf269cf8d492df9a1e5c8b52658a2b531bb18cb7739045229707fa3d8c76b6",
             ".runtime/deno.exe":"0c4af03c7512cd49fb3133539a75d4df13359ea4dc60fbf0029c8303ec061b88"},
}
def installed(name):
    return all((clipper.ROOT/f).is_file() for f in PACKS[name])

def install(path,stop):
    from studio_media import Cancelled
    root=clipper.ROOT.resolve()
    with zipfile.ZipFile(path) as z,tempfile.TemporaryDirectory(dir=root) as temp:
        names=z.namelist()
        pack=next((k for k,v in PACKS.items() if set(v)<=set(names)),None)
        if not pack:raise ValueError("Select the RoundSnip Captions or Links pack.")
        pending=[]
        for rel,digest in PACKS[pack].items():
            target=root/rel
            if not target.resolve().is_relative_to(root) or target.is_symlink():
                raise ValueError("Unexpected extension directory.")
            part=Path(temp)/target.name
            h=sha256()
            with z.open(rel) as source,part.open("xb") as output:
                while block:=source.read(1024**2):
                    if stop.is_set():raise Cancelled()
                    h.update(block)
                    output.write(block)
                    if output.tell()>125000000:raise ValueError("Extension file too large.")
            if h.hexdigest()!=digest:raise ValueError("Extension verification failed. Use a matching RoundSnip pack.")
            if target.exists():
                with target.open("rb") as f:
                    import hashlib
                    if hashlib.file_digest(f,"sha256").hexdigest()!=digest:
                        raise ValueError("A different version already exists. Keep it or use a fresh portable folder.")
            else:pending.append((part,target))
        for part,target in pending:
            target.parent.mkdir(exist_ok=True)
            part.rename(target)
    return pack


def get_compact(emit,stop):
    import urllib.request
    from studio_media import Cancelled
    name="CaptionsLite"
    rel,digest=next(iter(PACKS[name].items()))
    root=clipper.ROOT.resolve()
    dest=root/rel
    if not dest.resolve().is_relative_to(root):raise ValueError("Unsupported model path.")
    if dest.exists():raise ValueError("A compact model is already installed.")
    url="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny-q5_1.bin"
    emit("status","Downloading compact multilingual captions…")
    with tempfile.TemporaryDirectory(dir=root) as folder:
        path=Path(folder)/"compact.bin"
        h=sha256()
        try:
            with urllib.request.urlopen(url,timeout=40) as source,path.open("wb") as output:
                if not source.geturl().startswith("https://"):raise ValueError("Unexpected download location.")
                while data:=source.read(262144):
                    if stop.is_set():raise Cancelled()
                    output.write(data)
                    if output.tell()>32152673:raise ValueError("Unexpected model size.")
                    h.update(data)
                    emit("percent",round(100*output.tell()/32152673))
        except OSError as exc:raise ValueError("Download unavailable. Use the CaptionsLite ZIP instead.") from exc
        if stop.is_set():raise Cancelled()
        if h.hexdigest()!=digest:raise ValueError("Model verification failed.")
        dest.parent.mkdir(parents=True,exist_ok=True)
        path.rename(dest)
    return name

def archive(name,dest,stop):
    """Uninstall an optional pack after an exclusive, verified backup."""
    from studio_media import Cancelled
    import hashlib
    root=clipper.ROOT.resolve()
    dest=Path(dest)
    if dest.suffix.lower()!=".zip":raise ValueError("Choose a new ZIP filename.")
    if dest.exists():raise ValueError("Choose a new name. Existing archives are kept.")
    paths={}
    for rel,digest in PACKS[name].items():
        path=root/rel
        if path.is_symlink() or path.resolve()!=path or not path.is_file():
            raise ValueError("Install is missing or uses a redirected folder.")
        with path.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=digest:
                raise ValueError("Pack modified. Kept every file.")
        paths[rel]=path
    if stop.is_set():raise Cancelled()
    with zipfile.ZipFile(dest,"x",zipfile.ZIP_DEFLATED,compresslevel=1) as z:
        for rel,path in paths.items():z.write(path,rel)
        for rel in (("notices/Deno.txt","notices/yt-dlp.txt") if name=="Links" else ("models/LICENSE-Whisper.txt",)):
            path=root/rel
            if path.is_file() and path.resolve()==path:z.write(path,rel)
    with zipfile.ZipFile(dest) as z:
        for rel,digest in PACKS[name].items():
            with z.open(rel) as f:
                h=hashlib.sha256()
                while block:=f.read(1024**2):h.update(block)
                if h.hexdigest()!=digest:raise ValueError("Backup did not verify. Kept the installed pack.")
        if stop.is_set():raise Cancelled()
        for rel,path in paths.items():
            if path.is_symlink() or path.resolve()!=path:raise ValueError("Unexpected pack path.")
            with path.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=PACKS[name][rel]:raise ValueError("Source changed. Restore from the ZIP.")
            try:path.unlink()
            except OSError as exc:raise ValueError("File in use. Close active jobs. Restore the pack from the verified ZIP.") from exc
    return name+" archived. Use Studio → System to reinstall from the ZIP."

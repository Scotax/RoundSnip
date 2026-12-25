"""Opt-in GitHub release checks. No project, credentials, or media are sent."""
import hashlib,json,re,tempfile
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlsplit
import clipper
from studio_media import Cancelled

VERSION="13.0.0"

def latest(repo,stop):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}",repo):
        raise ValueError("Enter the trusted public GitHub project as owner/repository.")
    req=Request("https://api.github.com/repos/"+repo+"/releases/latest",
                headers={"User-Agent":"RoundSnip/"+VERSION,"Accept":"application/vnd.github+json"})
    with urlopen(req,timeout=15) as response:
        data=json.loads(response.read(2*1024*1024))
    tag=data["tag_name"]
    if not re.fullmatch(r"v?\d+\.\d+\.\d+",tag):raise ValueError("Expected a stable release tag such as v3.1.0.")
    version=tag.lstrip("v")
    if tuple(map(int,version.split(".")))<=tuple(map(int,VERSION.split("."))):return None
    filename=f"RoundSnip-{version}-Windows-x64.zip"
    available={a["name"]:a for a in data["assets"]}
    # Prefer a version-specific code patch if the publisher supplied one.
    choices=[f"RoundSnip-{VERSION}-to-{version}-patch.zip",filename[:-3]+"7z",filename]
    filename=next((n for n in choices if n in available),filename)
    asset=available.get(filename)
    if not asset:raise ValueError(f"Release {tag} has no {filename}.")
    digest=asset.get("digest") or ""
    if not re.fullmatch(r"sha256:[0-9a-f]{64}",digest):raise ValueError("This release lacks a SHA-256 digest.")
    expected=f"https://github.com/{repo}/releases/download/{tag}/{filename}"
    if asset.get("browser_download_url","").casefold()!=expected.casefold():
        raise ValueError("Unexpected release URL.")
    if not 0<asset["size"]<=2*1024**3:raise ValueError("Unexpected size.")
    folder=clipper.RUNTIME/"updates"
    folder.mkdir(parents=True,exist_ok=True)
    out=folder/filename
    if out.exists():
        with out.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()==digest[7:]:return out
        raise ValueError("A different update file already exists. Verify the contents of the updates folder.")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        part=Path(temp)/"download.part"
        h=hashlib.sha256()
        with urlopen(expected,timeout=25) as source,part.open("wb") as f:
            if urlsplit(source.url).scheme!="https":raise ValueError("HTTPS required.")
            while buf:=source.read(1024**2):
                if stop.is_set():raise Cancelled()
                f.write(buf)
                h.update(buf)
                if f.tell()>asset["size"]:raise ValueError("Unexpected download size.")
        if part.stat().st_size!=asset["size"] or h.hexdigest()!=digest[7:]:
            raise ValueError("Update verification failed.")
        part.rename(out)
    return out

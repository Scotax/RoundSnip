"""Single public YouTube/Kick imports. No shell, cookies, account or upload step."""
from __future__ import annotations
from dataclasses import dataclass
import json
import os
from pathlib import Path
from queue import Queue, Empty
import re
import shutil
import subprocess as sp
import threading
import time
from urllib.parse import urlsplit, parse_qs

from studio_media import ROOT, HIDDEN, Cancelled, probe

RECORDINGS = ROOT / "Recordings"
SOCIAL = ("youtube.com", "youtu.be", "kick.com")
META = "%(.{id,title,live_status,is_live,availability,age_limit,filesize_approx,filesize})j"


@dataclass(frozen=True)
class Source:
    url: str
    site: str
    path: Path | None = None


def domain(host, name):
    return host == name or host.endswith("." + name)


def parse_link(value):
    raw = value.strip()
    if not raw or any(c.isspace() for c in raw) or "\\" in raw:
        raise ValueError("Paste one YouTube or Kick video link.")
    if "://" not in raw:
        raw = "https://" + raw
    u = urlsplit(raw)
    host = (u.hostname or "").lower()
    if u.scheme not in ("https","http") or u.username is not None or u.port is not None:
        raise ValueError("Use a public YouTube or Kick link without account details.")
    path = u.path.strip("/")
    query = parse_qs(u.query)
    if host in ("youtube.com","www.youtube.com","m.youtube.com","music.youtube.com","youtu.be","www.youtu.be"):
        if domain(host, "youtu.be"):
            code = path
        elif path == "watch":
            code = query.get("v", [""])[0]
        elif re.fullmatch(r"(?:shorts|live|embed)/[\w-]{11}",path):
            code = path.split("/")[-1]
        else:
            code = ""
        if not re.fullmatch(r"[a-zA-Z0-9_-]{11}",code):
            raise ValueError("Paste a YouTube video, finished replay or Short. Channel links cannot be downloaded.")
        return Source("https://www.youtube.com/watch?v="+code,"YouTube")
    if host in ("kick.com","www.kick.com"):
        if re.fullmatch(r"[\w-]+",path) and path not in ("videos","video","search","categories","auth","clips"):
            clip = query.get("clip",[""])[0]
            if not re.fullmatch(r"clip_[\w-]+",clip):
                raise ValueError("Open Videos on the Kick channel and copy a finished replay or clip link.")
            path += "/clips/"+clip
        elif not re.fullmatch(r"(?:[\w-]+/(?:videos/[\w-]+|clips/clip_[\w-]+)|video/[\w-]+)",path):
            raise ValueError("Use a Kick clip or replay like kick.com/channel/videos/video-id.")
        return Source("https://kick.com/"+path, "Kick")
    raise ValueError("Only recorded YouTube and Kick video links are accepted.")


def command():
    exe = shutil.which("yt-dlp")
    if not exe:
        raise RuntimeError("yt-dlp is missing. Put yt-dlp.exe on PATH and reopen RoundSnip.")
    args = [exe, "--ignore-config", "--no-playlist", "--playlist-items","1",
            "--no-warnings", "--encoding","utf-8", "--age-limit","17",
            "--socket-timeout","20", "--retries","3", "--fragment-retries","3"]
    deno = ROOT/".runtime"/"deno.exe"
    if deno.is_file():
        args += ["--js-runtimes",f"deno:{deno}"]
    elif not shutil.which("deno") and shutil.which("node"):
        args += ["--js-runtimes","node"]
    return args


def _error(message):
    msg = message.lower()
    if "not live" in msg or "offline" in msg:
        return "Use the link to a finished recording or clip."
    if any(k in msg for k in ("private","restricted","sign in","login","members-only","age limit")):
        return "This video requires access or is restricted. Use an available public recording."
    if "no space" in msg or "disk full" in msg:
        return "The disk is full. Free some space and retry the link."
    if any(k in msg for k in ("network","timed out","name resolution","no such host","getaddrinfo")):
        return "Could not reach the video service. Check the connection and retry."
    if "403" in msg or "429" in msg:
        return "The service declined the request. Try later or open a local recording."
    cleaned = re.sub(r"https?://\S+", "[link]",message)
    return "Could not import this video. " + (cleaned[:250] or "Check that this is a playable public video.")


def lines(args, stop, timeout=None):
    """Drain the pipe concurrently, so Stop works even when the network stalls."""
    with sp.Popen(args, stdout=sp.PIPE, stderr=sp.STDOUT, stdin=sp.DEVNULL,
                  creationflags=HIDDEN, encoding="utf-8", errors="replace") as proc:
        queue=Queue()
        def read():
            try:
                for raw in proc.stdout:
                    queue.put(raw.rstrip())
            finally:
                queue.put(None)
        reader=threading.Thread(target=read,daemon=True)
        reader.start()
        start=time.monotonic()
        problem=""
        try:
            while True:
                if stop.is_set():
                    raise Cancelled()
                if timeout and time.monotonic()-start > timeout:
                    raise RuntimeError("The service took too long to respond. Please retry.")
                try:
                    line=queue.get(timeout=.2)
                except Empty:
                    continue
                if line is None:
                    break
                if line.startswith("ERROR:"):
                    problem=line[6:].strip()
                else:
                    yield line
            if proc.wait():
                raise RuntimeError(_error(problem))
        finally:
            if proc.poll() is None:
                if os.name=="nt":
                    # yt-dlp.exe may have a child worker and FFmpeg muxer.
                    sp.run(["taskkill.exe","/T","/F","/PID",str(proc.pid)],capture_output=True,creationflags=HIDDEN)
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
            reader.join(timeout=2)


def identify(source, stop):
    cmd=command()+["--simulate","--print",META,"--",source.url]
    rows=list(lines(cmd,stop,75))
    metadata=[json.loads(row) for row in rows if row.startswith("{")]
    if len(metadata)!=1:
        raise RuntimeError("No available public video found. Check the link and try again.")
    info=metadata[0]
    if (info.get("age_limit") or 0)>=18 or info.get("availability") in ("private","premium_only","subscriber_only","needs_auth"):
        raise RuntimeError("This video requires access or is restricted.")
    if info.get("live_status") in ("is_upcoming","post_live"):
        raise RuntimeError("This video is scheduled or still being processed. Try again when it is available.")
    return info


def _progress(row,emit):
    raw=row.split("|")
    if len(raw)!=4:
        return
    _,pct,speed,eta=raw
    found=re.search(r"(\d+(?:\.\d+)?)%",pct)
    if found:
        emit("percent", min(100,round(float(found[1]))))
    text="   ·   ".join(part.strip() for part in (pct,speed,"ETA "+eta if eta.strip() not in ("NA","Unknown") else "") if part.strip() not in ("","NA","Unknown","Unknown B/s"))
    emit("status","Downloading   "+text)


def import_link(value,emit,stop,folder=None):
    source=parse_link(value)
    emit("status",f"Checking {source.site} link…")
    info=identify(source,stop)
    if stop.is_set():
        raise Cancelled()
    if info.get("is_live") or info.get("live_status")=="is_live":
        raise ValueError("This broadcast is still live. Paste its replay once the recording is available.")
    if not info.get("id"):
        raise RuntimeError("This link does not identify a single recording.")
    folder=Path(folder or RECORDINGS).resolve()
    folder.mkdir(parents=True,exist_ok=True)
    slug=re.sub(r"[^a-zA-Z0-9_-]","_",str(info["id"]))[:60]
    title=re.sub(r"[^\w .-]","",str(info.get("title") or ""))[:54].strip(" .")
    stem=f"{source.site} {slug} - {title or 'Recording'}"
    # A successful import always has a verified final MKV. Partial files stay in
    # a separate directory for yt-dlp to resume, never in the recording list.
    target=folder/(stem+".mkv")
    if target.is_file():
        probe(target)
        emit("status","Opening the previously downloaded recording…")
        return Source(source.url,source.site,path=target)
    size=info.get("filesize") or info.get("filesize_approx") or 0
    if shutil.disk_usage(folder).free < 2*size+512*1024**2:
        raise RuntimeError("Not enough free space to download and combine this video.")
    work=folder/".incoming"
    work.mkdir(exist_ok=True)
    args=command()+[
        "--no-simulate","--match-filters","!is_live","--no-overwrites","--continue",
        "--abort-on-unavailable-fragments","--windows-filenames","--newline","--progress",
        "--progress-delta","0.4","--no-colors","--progress-template",
        "download:DL|%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
        "--print","after_move:DONE:%(filepath)s",
        "--paths",str(work),"-o",f"{source.site}-{slug}.%(ext)s",
        "-f","bv[height<=1080]+ba/b[height<=1080]/bv+ba/b/bv",
        "-S","res:1080,fps:60,vcodec:h264","--merge-output-format","mkv",
        "--remux-video","mkv","--",source.url]
    staged=None
    emit("status",f"Downloading {source.site}   ·   {title}")
    for row in lines(args,stop):
        if row.startswith("DL|"):
            _progress(row,emit)
        elif row.startswith("DONE:"):
            staged=Path(row[5:].strip()).resolve()
    if stop.is_set():
        raise Cancelled()
    if not staged or staged.parent!=work.resolve() or staged.suffix.lower()!=".mkv" or not staged.is_file():
        raise RuntimeError("The video did not finish downloading. Check the link and retry.")
    emit("status","Checking the downloaded recording…")
    probe(staged)
    if stop.is_set():
        raise Cancelled()
    if target.exists():
        raise FileExistsError("A recording already exists at this destination.")
    staged.rename(target)
    return Source(source.url,source.site,path=target)

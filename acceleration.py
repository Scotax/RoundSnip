"""Probe working hardware, not just compiled-in encoders."""
from functools import lru_cache
import subprocess as sp
import os
from pathlib import Path

PROFILES={
    "NVIDIA": ["h264_nvenc","-preset","p5","-rc","vbr","-cq","18","-b:v","0"],
    "Intel": ["h264_qsv","-preset","fast","-global_quality","19"],
    "AMD": ["h264_amf","-quality","balanced","-rc","cqp","-qp_i","18","-qp_p","20"],
    "CPU": ["libx264","-preset","veryfast","-crf","18"],
}
choice="Auto"
disabled=set()
last_error=""

@lru_cache(maxsize=4)
def available(ff,name):
    if name=="CPU":
        return True
    try:
        p=sp.run([str(ff),"-nostdin","-v","error","-f","lavfi","-i",
            "color=s=1080x1920:r=60:d=0.1","-frames:v","2","-c:v",*PROFILES[name],
            "-pix_fmt","yuv420p","-f","null","-"],timeout=10,capture_output=True,
            creationflags=getattr(sp,"CREATE_NO_WINDOW",0))
        return p.returncode==0
    except (sp.TimeoutExpired,OSError):
        return False

def pick(ff,requested=None):
    selection=requested or choice
    for name in PROFILES:
        if selection in ("Auto",name) and name not in disabled and available(ff,name):
            return name
    return "CPU"

def profile(name):
    return ["-c:v",*PROFILES[name]]

def failed(name,error):
    global last_error
    last_error=f"{name} failed. Retrying on CPU. {str(error)[-220:]}"
    disabled.add(name)

gaming=False

def priority():
    return getattr(sp,"BELOW_NORMAL_PRIORITY_CLASS",0) if gaming else 0

"""Queue intake, resource monitor, and optional personalized ranking."""
from pathlib import Path
import os,ctypes,json,time,shutil,subprocess as sp
import numpy as np
from functools import lru_cache
from studio_media import EXTS,HIDDEN,clip_marks,clip_length,probe
import clipper
from signals_hud import save

class Intake:
    """Baseline existing files. Only queue stable, readable new recordings."""
    def __init__(self):
        self.seen={}
        self.waiting={}
        self.location=None

    def poll(self,folder,now=None):
        now=time.monotonic() if now is None else now
        folder=Path(folder)
        if not folder.is_dir():return []
        found={}
        for p in folder.iterdir():
            if p.suffix.lower() not in EXTS or p.name.endswith(".part.mp4") or not p.is_file():continue
            try:s=p.stat()
            except OSError:continue
            found[p]=(s.st_size,s.st_mtime_ns)
        if self.location!=folder:
            self.location,self.seen,self.waiting=folder,found,{}
            return []
        arrived=[]
        for p,stamp in found.items():
            if stamp==self.seen.get(p):continue
            last,t=self.waiting.get(p,(None,0))
            if stamp!=last:
                self.waiting[p]=(stamp,now)
            elif now-t>=30 and stamp[0]:
                try:probe(p)
                except (ValueError,RuntimeError,sp.TimeoutExpired,OSError):
                    self.waiting[p]=(stamp,now)
                    continue
                self.seen[p]=stamp
                self.waiting.pop(p,None)
                arrived.append(p)
        self.waiting={k:v for k,v in self.waiting.items() if k in found}
        return arrived

def features(c):
    return [1.,min(6,len(clip_marks(c)))/5,min(120,clip_length(c))/100,
            float(c.get("clutch",False)),float(c.get("ace",False)),
            min(c.get("heads",0),5)/5,c.get("confidence",.7),float(c.get("reaction",False)),
            c.get("motion_strength",0)/2,c.get("sound_strength",0)/2,c.get("hud_strength",0)/2,
            float(c.get("template",False)),c.get("opponents",0)/5]

def train(clips):
    # Explicit opt-in. Only feature vectors and include/exclude labels are stored.
    data=[(features(c),int(c["checked"])) for c in clips if c.get("marks") or "peak" in c]
    if len(data)<4 or len({y for x,y in data})<2:
        raise ValueError("Review at least four clips. Include some and uncheck some before training.")
    x,y=map(np.array,zip(*data))
    weights=np.zeros(x.shape[1])
    for _ in range(400):
        predictions=1/(1+np.exp(-x@weights))
        weights-=.5*(x.T@(predictions-y)/len(y)+.012*weights)
    save(clipper.RUNTIME/"preferences-model.json",weights.tolist())
    return len(y)

@lru_cache(maxsize=6)
def model(path,mtime):
    return json.loads(path.read_text())

def predicted(c):
    try:
        file=clipper.RUNTIME/"preferences-model.json"
        w=model(file,file.stat().st_mtime_ns)
        # The first eight features match the 4.0 model.
        vector=features(c)
        if len(w) not in (8,len(vector)):return c.get("rank",0)
        return float(np.dot(w,vector[:len(w)]))
    except (OSError,TypeError,ValueError):return c.get("rank",0)

def resources(last):
    if os.name!="nt":return "",None
    class Memory(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint32),("load",ctypes.c_uint32)]+[(f"field{i}",ctypes.c_uint64) for i in range(7)]
    m=Memory()
    m.size=ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    times=[ctypes.c_uint64() for _ in range(3)]
    ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(v) for v in times))
    now=[t.value for t in times]
    usage=f"RAM {m.load}%"
    if last:
        idle,k,u=[a-b for a,b in zip(now,last)]
        usage=f"CPU {max(0,round(100-100*idle/max(k+u,1)))}%    "+usage
    return usage,now

def gpu_load():
    exe=shutil.which("nvidia-smi")
    if exe:
        try:
            r=sp.run([exe,"--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu","--format=csv,noheader,nounits"],
                      capture_output=True,timeout=4,creationflags=HIDDEN)
            load,used,total,temp=r.stdout.splitlines()[0].split(b",")
            degrees=f"   ·   {int(temp)}°C" if temp.strip().isdigit() else ""
            return f"GPU {int(load)}%  ·  VRAM {int(used)}/{int(total)} MB"+degrees
        except (OSError,ValueError,IndexError,sp.TimeoutExpired):pass
    return ""

def low_memory():
    if os.name!="nt":return False
    class Memory(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint32),("load",ctypes.c_uint32)]+[(f"field{i}",ctypes.c_uint64) for i in range(7)]
    m=Memory()
    m.size=ctypes.sizeof(m)
    return bool(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) and
                (m.load>=85 or m.field1<1500*1024**2))

def fullscreen():
    if os.name!="nt":return False
    from ctypes import wintypes
    u=ctypes.windll.user32
    u.GetForegroundWindow.restype=wintypes.HWND
    h=u.GetForegroundWindow()
    if not h:return False
    h=wintypes.HWND(h)
    pid=wintypes.DWORD()
    u.GetWindowThreadProcessId(h,ctypes.byref(pid))
    if pid.value==os.getpid():return False
    name=ctypes.create_unicode_buffer(128)
    u.GetClassNameW(h,name,128)
    if name.value in ("Progman","WorkerW","Shell_TrayWnd"):return False
    rect=wintypes.RECT()
    return bool(u.GetWindowRect(h,ctypes.byref(rect)) and rect.left<=0 and rect.top<=0 and
                rect.right>=u.GetSystemMetrics(0) and rect.bottom>=u.GetSystemMetrics(1))

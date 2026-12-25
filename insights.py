"""Lightweight evidence, selection and performance controls for RoundSnip."""
import json,os,time,shutil,statistics,re
from pathlib import Path
import numpy as np
import cv2
import clipper
from studio_media import clip_length,clip_marks,Cancelled,encode,probe
import signals_hud as hud

GAMES={"CS2":(6,4,12),"Fortnite":(8,5,18),"Overwatch 2":(6,4,10),
       "Marvel Rivals":(6,4,10),"PUBG":(10,6,22),"Warzone":(8,5,15)}
PERFORMANCE={"Performance":(360,15),"Balanced":(540,30),"Quality":(1080,60)}
def faces(path,duration,stop):
    from facecam import find
    file=clipper.RUNTIME/"tracking"/(hud.key(path,"face-4")+".json")
    try:
        value=json.loads(file.read_text())
        return tuple(value) if value else None
    except (OSError,TypeError,ValueError):pass
    result=find(path,duration,stop=stop)
    if not stop.is_set():hud.save(file,result)
    return result

def alive(strip):
    """Estimate active portraits on the standard 1080p team bar, reject flat/ambiguous slots."""
    count=0
    for tile in np.hsplit(strip,5):
        patch=tile[5:-4,5:-5]
        contrast=patch.std()
        edges=np.mean(np.abs(np.diff(patch.astype(np.int16),axis=1))>25)
        if contrast>28 and edges>.09:count+=1
        elif contrast>21 or edges>.065:return None
    return count

def duel(samples,start,end):
    # Require three successive observations before assigning a 1-v-N label.
    last=0
    streak=best=0
    for t,a,b in samples:
        if t<start or t>end:continue
        n=b if a==1 and b and 2<=b<=5 else 0
        streak=streak+1 if n and n==last else 1
        last=n
        if streak>=3:best=max(best,n)
    return best

def reactions(clips,levels,boost=True):
    if not levels:return
    for c in clips:
        marks=clip_marks(c)
        if not marks and "peak" not in c:continue
        at=round((marks[-1] if marks else c["peak"])*10)
        base=levels[max(0,at-60):at] or [0]
        after=np.asarray(levels[at+5:at+41])
        if len(after)<4:continue
        threshold=max(250,2.2*float(np.median(base)))
        active=after>threshold
        sustained=int(np.convolve(active.astype(int),np.ones(5,dtype=int),"valid").max())>=3
        c["reaction"]=bool(sustained)
        c["reaction_score"]=round(float(np.mean(active)),3)
        if sustained and boost:c["rank"]=c.get("rank",0)+9

def motion(path,meta,stop):
    f=clipper.RUNTIME/"signals"/(hud.key(path,"motion3")+".json")
    try:return json.loads(f.read_text())
    except (ValueError,OSError):pass
    prev=None
    scores=[]
    args=["-i",str(path),"-an","-vf","fps=2,scale=128:72,format=gray","-f","rawvideo"]
    for buf in hud.combine(path,meta,args,128*72,stop):
        if len(buf)!=128*72:break
        frame=np.frombuffer(buf,np.uint8)
        scores.append(int(cv2.absdiff(prev,frame).mean()) if prev is not None else 0)
        prev=frame
    hud.save(f,scores)
    return scores

def highlights(game,levels,moves,duration):
    before,after,gap=GAMES.get(game,(7,5,18))
    seconds=min(int(duration)+1, max((len(levels)+9)//10,(len(moves)+1)//2))
    def normalize(seq,step,floor):
        seq=np.array([max(seq[i*step:i*step+step],default=0) for i in range(seconds)],float)
        if not len(seq):return seq
        return np.clip((seq-np.median(seq))/max(floor,np.percentile(seq,95)-np.median(seq)),0,2)
    audio=normalize(levels,10,160)
    screen=normalize(moves,2,9)
    score=audio+.85*screen
    clips=[]
    for i in np.argsort(-score):
        if score[i]<.75 or len(clips)>=min(80,max(1,round(duration/25))):break
        t=float(i)+.25
        if t>=duration or any(abs(c["peak"]-t)<gap for c in clips):continue
        clips.append(dict(start=max(0,t-before),end=min(duration,t+after),marks=[],checked=True,
                          peak=t,rank=round(14*float(score[i])),game=game))
    return sorted(clips,key=lambda c:c["start"])

def select(clips,mode,personal=False):
    import automation
    if mode in ("All","Keep checklist",""):return
    candidates=[c for c in clips if c.get("checked",True)]
    if mode=="Clutches":candidates=[c for c in candidates if c.get("clutch") or c.get("opponents")]
    if mode=="Aces":candidates=[c for c in candidates if c.get("ace")]
    if mode=="Favorites":candidates=[c for c in candidates if c.get("favorite")]
    limit=int(mode.split()[-1]) if mode.startswith("Best ") else len(candidates)
    left=60 if mode=="Under 60 s" else float("inf")
    key=automation.predicted if personal else lambda c:c.get("score",c.get("rank",0))
    chosen=[]
    for c in sorted(candidates,key=key,reverse=True):
        length=clip_length(c)
        if len(chosen)>=limit or length>left:continue
        if any(min(c["end"],x["end"])-max(c["start"],x["start"])>.8*min(
                c["end"]-c["start"],x["end"]-x["start"]) for x in chosen):continue
        left-=length
        chosen.append(c)
    for c in clips:c["checked"]=any(c is x for x in chosen)

def proxy(path,meta,folder,speed,stop,emit):
    import uuid
    h,fps=PERFORMANCE[speed]
    out=folder/(uuid.uuid4().hex+".mp4")
    try:
        encode(["-i",str(path),"-map","0:v:0","-map","0:a?","-vf",f"fps={fps},scale=-2:min({h}\\,ih)",
                "-threads","2","-c:v","libx264","-preset","ultrafast","-crf","26",
                "-pix_fmt","yuv420p","-c:a","aac",str(out)],meta["duration"],
               lambda p:emit("percent",round(p*100)),stop)
        check=probe(out)
        if abs(check["duration"]-meta["duration"])>.4 or len(check["audio"])!=len(meta["audio"]):
            raise RuntimeError("Proxy does not match original.")
        return out
    except Exception:
        out.unlink(missing_ok=True)
        raise

def cleanup(limit_mb,apply=False):
    # Only hash-named caches generated by our detectors. Never touch media, projects or preferences.
    entries=[]
    for folder in ("tracking","signals","timing","replay"):
        base=clipper.RUNTIME/folder
        if not base.is_dir() or base.resolve().parent!=clipper.RUNTIME.resolve():continue
        for f in base.glob("*"):
            if not re.fullmatch(r"[0-9a-f]{64}\.(?:json|srt|rsz)",f.name) or f.is_symlink():continue
            try:
                st=f.stat()
                entries.append((st.st_mtime,f,st.st_size))
            except OSError:pass
    total=sum(x[2] for x in entries)
    if apply:
        for _,f,size in sorted(entries):
            if total<=limit_mb*1000000:break
            try:f.unlink()
            except OSError:continue
            total-=size
    return total

def missed_plays(doc,levels,duration):
    """Offer possible fails for manual review. A sound burst cannot establish a missed shot."""
    if not levels:return []
    from studio_media import personal
    kills=[event["t"] for event in personal(doc)]
    result=[]
    for event in doc.get("events",[]):
        if event.get("type")!="death" or event.get("deleted"):continue
        t=event["t"]
        if not 0<t<duration or any(t-5<k<t+.3 for k in kills):continue
        i=int(t*10)
        window=levels[max(0,i-30):i]
        base=levels[max(0,i-100):max(0,i-30)] or [0]
        threshold=max(200,2*np.median(base))
        if sum(x>threshold for x in window)<3:continue
        result.append(dict(start=max(0,t-6),end=min(duration,t+3),marks=[],fail=True,
                           checked=False,confidence=.45,heads=0,rank=0,
                           evidence="Loud fight before a death, no nearby personal kill"))
    return result

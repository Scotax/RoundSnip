"""Local evaluation, multi-frame game votes and conservative sequence detection."""
from pathlib import Path
from collections import Counter
import math, re, json, threading
import numpy as np
import clipper
import signals_hud as hud
from studio_media import Cancelled
lock=threading.RLock()

def recognize(path,meta,initial,stop,emit):
    import games,precision
    packs=games.installed()
    def vote(image):
        return precision.auto_game("",image,packs,{},games.norm,games.similarity,None)
    first=vote(initial)
    fallback=precision.auto_game(Path(path).stem,None,packs,games.CATALOG,games.norm,games.similarity,games.UNIVERSAL)
    if meta["duration"]<7 or not any(e["label"]=="Game HUD" for p in packs.values() for e in p["examples"]):
        return first or fallback
    key=clipper.RUNTIME/"signals"/(hud.key(path,["votes13",packs])+".json")
    try:
        value=json.loads(key.read_text(encoding="utf8"))
        if isinstance(value,str) and value in packs:return value
        if value is None:return fallback
    except (OSError,ValueError):pass
    emit("status","Comparing saved game HUDs across the recording…")
    votes=Counter([first] if first else [])
    w,h=(480,270) if meta["width"]>=meta["height"] else (270,480)
    for fraction in (.33,.66,.88):
        if stop.is_set():raise Cancelled()
        args=["-ss",str(round(meta["duration"]*fraction,2)),"-i",str(path),"-frames:v","1","-an","-vf",f"scale={w}:{h},format=gray","-f","rawvideo"]
        try:
            for buf in hud.blocks(args,w*h,stop):
                if len(buf)==w*h:
                    v=vote(np.frombuffer(buf,np.uint8).reshape(h,w))
                    if v:votes[v]+=1
        except (OSError,RuntimeError):
            if stop.is_set():raise Cancelled()
        if votes and max(votes.values())>=3:break
    winner=consensus(votes)
    hud.save(key,winner)
    return winner or fallback

def consensus(votes):
    top=Counter(votes).most_common(2)
    if not top or top[0][1]<2 or len(top)>1 and top[0][1]==top[1][1]:return None
    return top[0][0]

def sequence(pack,m,z,a):
    # Context on either side of a candidate. Only corroborate changes, never infer a named kill.
    def shift(x,n):
        out=np.zeros_like(x)
        if n>0:out[n:]=x[:-n]
        else:out[:n]=x[-n:]
        return out
    before=np.maximum(shift(m,1),shift(m,2))
    response=np.maximum.reduce((a,shift(a,-1),shift(a,-2)))
    zone=np.maximum(z,shift(z,-1)*.8)
    group=pack["group"]
    if pack["name"] in ("GTA VI","GTA V / GTA RP","GTA Online") or group=="Racing":
        support=np.minimum.reduce((m,before,np.maximum(response,zone)))
        why="Sustained movement and a sound or HUD change"
    elif group=="Horror":
        support=np.minimum(m,response)*np.clip(1-before*.6,0,1)
        why="Sudden movement after a quiet stretch"
    elif group in ("Competitive","Battle royale","Fighting","Arena","Mobile"):
        support=np.minimum(zone,np.maximum(before,m)*.6+response*.4)
        why="Gameplay activity with a nearby HUD change"
    elif group=="Sports":
        support=np.minimum(np.maximum(m,before),np.minimum(response,zone))
        why="Build-up, score-area change and reaction"
    else:
        support=np.minimum(np.maximum(m,before),np.maximum(zone,response))
        why="Activity followed by sound or HUD change"
    return np.minimum(1,support),why

def verify(c):
    check=c.get("verified") or {}
    if not check:return
    blocked=any(n>=2 for label,n in check.get("labels",{}).items() if label in
                ("Enemy kill","Teammate kill","Assist","Spectating","Results replay","Replay","Spectator"))
    if blocked and c.get("marks"):
        c.update(uncertain9=True,conflict12=True,confirmed10=False,checked=False,
                 verification_note="Player attribution is unclear in the surrounding frames.")
    if c.get("marks") or c.get("template") or c.get("confirmed10"):return
    quiet=check.get("static") or check.get("blank",0)>12
    weak=max(c.get("motion_strength",0),c.get("hud_strength",0))<.3
    if quiet and not (c.get("reaction") or c.get("speech") or c.get("laugh_candidate")):
        c.update(quiet_screen=True,checked=False,uncertain9=True,verification_note="Little visible action around the peak.")
    elif weak and c.get("event")=="Sound" and not c.get("reaction") and check.get("sustained",0)<3:
        c.update(uncertain9=True,checked=False,verification_note="Sound spike without a visible or spoken reaction.")

def read_settings():
    try:
        obj=json.loads((clipper.RUNTIME/"thresholds13.json").read_text(encoding="utf8"))
        return {g:v for g,v in obj.items() if type(v)==int and 0<v<=100} if isinstance(obj,dict) else {}
    except (OSError,ValueError):return {}

def set_threshold(game,value):
    import batch
    if type(value)!=int or not 0<=value<=100:raise ValueError("Choose an evidence value between 0 and 100.")
    with lock:
        values=read_settings()
        if value:values[game]=value
        else:values.pop(game,None)
        batch.atomic(clipper.RUNTIME/"thresholds13.json",values)

def moments(text,duration):
    times=[]
    for token in re.split(r"[,\s]+",text.strip()):
        if not token:continue
        if not re.fullmatch(r"(?:\d+:){0,2}\d+(?:\.\d+)?",token):raise ValueError("Enter seconds, mm:ss or hh:mm:ss, separated by spaces or commas.")
        fields=list(map(float,token.split(":")))
        if any(n>=60 for n in fields[1:]):raise ValueError("Minutes and seconds must be below 60.")
        t=sum(n*60**i for i,n in enumerate(reversed(fields)))
        if not math.isfinite(t) or t>=duration:raise ValueError("An event is outside this recording.")
        times.append(t)
    if len(times)>5000:raise ValueError("Use at most 5,000 events per recording.")
    return sorted(set(times))

def center(c):
    return float(c.get("peak",(c.get("marks") or [c["start"]])[-1]))

def compare(candidates,refs,tolerance=3):
    """Maximum number of one-to-one matches within a fixed absolute time tolerance."""
    pending=sorted(candidates)
    missed=[];extra=[];i=0;tp=0
    for t in sorted(refs):
        while i<len(pending) and pending[i]<t-tolerance:
            extra.append(pending[i]);i+=1
        if i<len(pending) and pending[i]<=t+tolerance:tp+=1;i+=1
        else:missed.append(t)
    extra.extend(pending[i:])
    return dict(hit=tp,missed=missed,extra=extra,precision=tp/len(pending) if pending else None,
                recall=tp/len(refs) if refs else None,f1=2*tp/max(1,len(refs)+len(pending)))

def evaluate(cuts,refs,tolerance,floor):
    raw=[c for c in cuts if not c.get("excluded") and not c.get("duplicate") and
         not c.get("uncertain9") and not c.get("recovered12") and c.get("detection") is not None]
    def run(level):return compare([center(c) for c in raw if c["detection"]>=level],refs,tolerance)
    actual=compare([center(c) for c in cuts if c.get("checked")],refs,tolerance)
    choices=[(v,run(v)) for v in range(0,101,5)]
    suggested=max(choices,key=lambda pair:(pair[1]["f1"],pair[1]["precision"] or 0,-pair[0]))
    return actual,run(floor),suggested


def read_chunk(file):
    import zlib
    if file.stat().st_size>12_000_000:raise ValueError("Cache file exceeds limit")
    try:
        d=zlib.decompressobj()
        raw=d.decompress(file.read_bytes(),24_000_000)
        if not d.eof:raise ValueError("Truncated analysis checkpoint")
        data=json.loads(raw)
        if not isinstance(data,dict) or not data.get("rows") or len(data["rows"])!=len(data["d"]):raise ValueError("Invalid checkpoint")
        return data
    except zlib.error as exc:raise ValueError("Invalid analysis checkpoint") from exc

def save_chunk(file,data):
    import zlib,uuid
    tmp=file.with_name(uuid.uuid4().hex+".tmp")
    try:
        file.parent.mkdir(exist_ok=True,parents=True)
        tmp.write_bytes(zlib.compress(json.dumps(data,separators=(",",":")).encode(),2))
        tmp.replace(file)
    except OSError:pass
    finally:
        try:tmp.unlink(missing_ok=True)
        except OSError:pass

def resources(profile):
    import automation
    mode=profile.get("power","")
    if mode=="Gaming Shield":profile.update(speed="Performance",precision="Fast",deep=False,face_motion=False,skip_face=True,repair12=False,compact_speech=True)
    if mode=="Quiet":profile.update(speed="Performance",precision="Fast",deep=False,face_motion=False,repair12=False,compact_speech=True)
    if mode=="Auto Adaptive" and profile.get("active12")=="Balanced":profile.update(precision="Adaptive",speed="Balanced")
    return profile

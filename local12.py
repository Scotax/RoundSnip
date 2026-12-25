"""Temporal evidence and on-device learning. No network imports or model services."""
from pathlib import Path
import re,os,math,json,threading
import numpy as np
import clipper,engine10,games12
from studio_media import Cancelled
def power(opts):
    key=opts.get("power","")
    if key=="Auto Adaptive":
        import automation,autopilot
        key="Ultra Lite" if automation.low_memory() or autopilot.battery() or (os.cpu_count() or 1)<4 else "Balanced"
        opts["active12"]=key
    if key=="Ultra Lite":
        opts.update(speed="Performance",skip_face=True,precision="Fast",face_motion=False,deep=False,compact_speech=True,repair12=False)
    elif key=="Maximum Accuracy":opts.update(repair12=True,verify10=True)
    return opts

def recover(p,data,audio,length,clips,stop):
    """Look between first-pass picks using locally normalized 0.5s windows."""
    if not data.get("rows") or length<6:return []
    fps=data["fps"]
    rows=np.asarray(data["rows"],np.float32)
    step=max(1,fps//2)
    n=len(rows)//step
    if n<8:return []
    x=rows[:n*step,:2].reshape(n,step,2).max(axis=1)
    a=np.zeros(n*5,np.float32)
    a[:min(len(a),len(audio))]=audio[:len(a)]
    x=np.column_stack([x,a.reshape(n,5).max(axis=1)])
    z=np.zeros_like(x)
    for i in range(0,n,180):
        if stop and stop.is_set():raise Cancelled()
        patch=x[max(0,i-18):i+198]
        base=np.median(patch,axis=0)
        scale=np.maximum(np.percentile(patch,89,axis=0)-base,[5,4,170])
        z[i:i+180]=np.clip((x[i:i+180]-base)/scale,0,3)
    votes=(z>.8).sum(axis=1)
    active=(votes>=2)&((z[:,2]>.8)|(x[:,1]>x[:,0]*1.35+2))
    score=z.sum(axis=1)+np.convolve(active.astype(float),[.4,.75,.4],"same")
    banned={int(t*2) for t,label in data.get("blocked",[])}
    taken=set()
    for c in clips:
        taken.update(range(int(c["start"]*2)-2,int(c["end"]*2)+3))
    result=[]
    for i in np.argsort(-score):
        i=int(i)
        if score[i]<3.6 or len(result)>=min(32,max(2,math.ceil(length/180))):break
        if i in taken or not active[i] or any(j in banned for j in range(i-3,i+4)):continue
        if not any(votes[j] for j in (i-1,i+1) if 0<=j<n):continue
        at=(i+.5)/2
        if at>=length:continue
        game=p["name"]
        for t,g in p.get("_segments",[]):
            if t<=at:game=g
        before,after,_=p["timing"]
        c=dict(start=max(0,at-before),end=min(length,at+after),peak=at,marks=[],event="Recovered activity",game=game,
               recovered12=True,checked=False,template=False,rank=round(float(score[i])*6),reason="Second pass · simultaneous local changes")
        for k,v in zip(("motion_strength","hud_strength","sound_strength"),z[i]):c[k]=round(float(v),3)
        result.append(c)
        taken.update(range(int(c["start"]*2)-3,int(c["end"]*2)+4))
    return result

def review_band(c):
    if c.get("duplicate") or c.get("excluded") or c.get("feedback") in ("Wrong detection","Duplicate"):return "Rejected"
    if c.get("recovered12"):return "Recovered"
    if c.get("uncertain9") or c.get("conflict12") or c.get("hold13") and not c.get("reviewed"):return "Verify"
    if c.get("funny") or c.get("laugh_candidate"):return "Funny"
    v=c.get("detection") or 0
    if v>=90 and (c.get("confirmed10") or c.get("feedback") in ("Excellent","Good") or c.get("persistent12")):return "Confirmed"
    return "Recommended" if v>=65 or c.get("feedback") in ("Excellent","Good") else "Verify"

def verify(c,profile,duration):
    check=c.get("verified",{})
    tags={k for k,n in check.get("labels",{}).items() if n>=2}
    event=c.get("event","")
    if event in tags:c["persistent12"]=True
    rival=tags.intersection({"Enemy kill","Teammate kill","Ally kill","Assist"})
    if rival and (event in {"Headshot","My kill","Ace","Clutch","Kill"} or c.get("marks")):
        c.update(conflict12=True,uncertain9=True,confirmed10=False,verification_note="Conflicting player and team cues")
    if tags.intersection({"Round lost","Defeat","Death"}) and tags.intersection({"Round won","Victory","Winner"}):
        c.update(uncertain9=True,conflict12=True,verification_note="Contradictory result banners")
    if tags.intersection({"Replay","Spectating","Menu","Lobby","Ad break","Loading","Watching video"}):
        c.update(excluded="Interruption or replay",checked=False)
    if tags:
        c["labels12"]=sorted(tags)
        c["also"]=list(dict.fromkeys([*c.get("also",[]),*sorted(tags-{event})]))
    if c.get("recovered12"):c["checked"]=False
    cues=[]
    if c.get("persistent12"):cues.append("Persistent HUD")
    if c.get("gain10"):cues.append("Counter advanced")
    if c.get("confirmed10"):cues.append("Player attribution")
    if check.get("sustained",0)>=5:cues.append("Sustained action")
    if c.get("reaction"):cues.append("Reaction")
    if c.get("speech"):cues.append("Dialogue")
    if c.get("conflict12"):cues.append("Conflicting evidence")
    c["proof12"]=cues
    if profile.get("sequence12") and not (c.get("cuts") or c.get("round") or c.get("full_round")):
        t=(c.get("marks") or [c.get("peak",c["start"])])[-1]
        first=(c.get("marks") or [t])[0]
        lo,hi=c.get("segment",(0,duration))
        lead=8 if event in ("Chase","Police pursuit","Conversation","Clutch","Jumpscare","Boss defeated") else 4
        tail=6 if c.get("reaction") or tags.intersection({"Victory","Round won","Escape","Mission complete"}) else 3.5
        c.update(start=max(lo,min(c["start"],first-lead)),end=min(hi,max(c["end"],t+tail)))
    speaks=c.get("cue","").lower()
    if c.get("laugh_candidate"):c["emotion12"]="Possible laughter"
    elif "shout" in speaks or "loud" in speaks:c["emotion12"]="Possible excitement"
    elif c.get("reaction") and c.get("delay10",0)>1:c["emotion12"]="Delayed response"

def rate(c):
    if c.get("detection") is None:return
    if c.get("excluded"):c["detection"]=0;return
    if c.get("conflict12") or c.get("uncertain9"):c["detection"]=min(41,c["detection"]);return
    extra=(5 if c.get("gain10") and c.get("confirmed10") else 0)+(3 if c.get("persistent12") and c.get("reaction") else 0)
    c["detection"]=min(99,c["detection"]+extra)

def model_file(game):
    import hashlib
    return clipper.RUNTIME/"models12"/(hashlib.sha256(game.casefold().encode()).hexdigest()+".json")

def load_model(path):
    if path.stat().st_size>350000:raise ValueError("Model file too large.")
    data=json.loads(path.read_text(encoding="utf8"))
    import games
    if not isinstance(data,dict) or data.get("version")!=12 or not isinstance(data.get("examples"),list):raise ValueError("Invalid model")
    game=games.clean_name(data.get("game",""))
    rows=data["examples"]
    if not 5<=len(rows)<=600:raise ValueError("Use 5–600 reviewed examples.")
    for v in rows:
        if not isinstance(v,list) or len(v)!=13 or not all(type(x) in (float,int) and math.isfinite(x) and 0<=x<=1 for x in v[:-1]) or v[-1] not in (-1,1):
            raise ValueError("Invalid model features")
    return game,rows

def external(game):
    path=model_file(game)
    try:
        name,rows=load_model(path)
        if name==game:return np.asarray(rows,np.float32)
    except (ValueError,OSError,TypeError,RecursionError):pass
    return None

def add_models(models,clips):
    for game in {c.get("game","") for c in clips}:
        if not game:continue
        data=external(game)
        if data is not None:models[game]=np.concatenate((data,models[game]))[-900:] if game in models else data
def model_export(game,path):
    import intelligence,batch
    rows=engine10.train(intelligence.ledger()).get(game)
    if rows is None:raise ValueError("Rate at least five clips for this game first.")
    batch.atomic(path,dict(version=12,game=game,examples=rows.tolist()))

def index_reviews(entries):
    grouped={}
    for key,x in entries.items():
        if isinstance(x,dict):grouped.setdefault((x.get("game"),x.get("event","Activity")),{})[key]=x
    return grouped

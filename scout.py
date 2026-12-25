"""Offline second pass over candidate windows. Scores are estimates, not engagement forecasts."""
import json,re,math,hashlib,base64,os
from pathlib import Path
import numpy as np
import cv2
from studio_media import clip_length,clip_marks,Cancelled
import signals_hud as hud
import clipper,automation,precision,intelligence

# The first pass retains a compact temporal fingerprint and a horizontal motion estimate.
def descriptor(frame,diff):
    tiny=cv2.resize(frame,(9,8),interpolation=cv2.INTER_AREA)
    bits=np.packbits(tiny[:,1:]>tiny[:,:-1]).tobytes().hex()
    mass=cv2.resize(diff,(16,1),interpolation=cv2.INTER_AREA).astype(float)[0]
    mass=np.maximum(0,mass-mass.mean()*.8)
    x=float((mass@(np.arange(16)+.5)+16)/(16*(mass.sum()+2)))
    return bits,round(x,3),int(np.std(tiny))

def refine(clips,data,levels,p,duration):
    """Use original time, not compressed preview time, throughout the recheck."""
    if not data.get("descriptors"):return
    fps=data["fps"]
    motion=np.array(data["rows"],dtype=float)
    audio=np.asarray(levels,dtype=float)
    loud=max(220,float(np.percentile(audio,80))) if len(audio) else 220
    desc=data["descriptors"]
    for c in clips:
        i=min(len(desc)-1,int(c["peak"]*fps))
        lo=max(0,i-2*fps)
        hi=min(len(motion),i+2*fps+1)
        local=motion[lo:hi]
        # Within a candidate, align to the actual activity spike, not the one-second bucket.
        if not c["template"]:
            intensity=local[:,0]+local[:,1]*.65
            if len(audio):
                bins=np.minimum(len(audio)-1,(np.arange(lo,hi)*10/fps).astype(int))
                intensity+=np.minimum(3,audio[bins]/loud)*6
            peak=(lo+int(np.argmax(intensity)))/fps
            if abs(peak-c["peak"])<=1.25 and c["start"]<=peak<c["end"]:c["peak"]=peak
        c["activity"]=round(float((local[:,0]>3.3).mean()),3)
        c["quiet_screen"]=bool((np.max(local[:,0])<3.8 or max(x[2] for x in desc[lo:hi])<9) and not c["template"])
        if not c["template"] and c["activity"]>.15:
            # Keep a second of context on each side of the action. Never lengthen over an adjacent cut.
            first,last=int(c["start"]*fps),min(len(motion),int(c["end"]*fps))
            active=np.where(motion[first:last,0]>4.5)[0]
            if len(active):
                c["start"]=max(c["start"],min(c["peak"]-2,(first+int(active[0]))/fps-1.3))
                c["end"]=min(c["end"],max(c["peak"]+2,(first+int(active[-1]))/fps+1.8))
        window=[desc[max(0,min(len(desc)-1,i+round(s*fps)))] for s in (-1,-.5,0,.5,1)]
        if len(set(x[0] for x in window))>=3 and np.mean([x[2] for x in window])>12:
            c["fingerprint"]="".join(x[0] for x in window)
        c["focus"]=round(float(np.clip(np.median([x[1] for x in window]),.25,.75)),3)
        c["reviewed_frames"]=hi-lo

def words(path):
    try:
        if path.stat().st_size>12000000:return []
        s=path.read_text(encoding="utf-8-sig",errors="replace")
    except OSError:return []
    result=[]
    for cue in re.split(r"\n\s*\n",s):
        m=re.search(r"(\d+):(\d\d):(\d\d)[,.](\d{3})\s*-->[^\n]+\n([\s\S]+)",cue)
        if m:result.append((int(m[1])*3600+int(m[2])*60+int(m[3])+int(m[4])/1000,
                            re.sub(r"<[^>]*>","",m[5]).replace("\n"," ")[:400]))
    return sorted(result)

def dialogue(r,stop,emit):
    import editing,finishing
    path=r.path.with_suffix(".srt")
    if r.profile.get("language")=="Odia / source SRT":
        if r.path.with_suffix(".or.srt").exists():path=r.path.with_suffix(".or.srt")
    elif not path.exists() and r.profile.get("speech") and r.meta["audio"]:
        lang=finishing.LANGS.get(r.profile.get("language"),"auto")
        path=clipper.RUNTIME/"signals"/(hud.key(r.path,["transcript9",lang,r.profile.get("compact_speech",False)])+".srt")
        if not path.exists():
            emit("status","Indexing dialogue locally…")
            path.parent.mkdir(parents=True,exist_ok=True)
            try:editing.captions(r.path,stop,lang,path,compact=r.profile.get("compact_speech",False))
            except (OSError,RuntimeError) as exc:emit("warning","Dialogue skipped · "+str(exc)[-160:])
    if r.profile.get("speech"):r.speech_cues=intelligence.intervals(path)
    return words(path) if r.profile.get("speech") else []

def listen(c,levels,context):
    marks=clip_marks(c)
    at=marks[-1] if marks else c.get("peak",c["start"])
    k=int(10*at)
    window=np.asarray(levels[max(0,k-3):k+42],dtype=float)
    if len(window)>=6:
        base=levels[max(0,k-65):max(0,k-3)]
        gate=max(340,2.1*float(np.median(base or [0])))
        high=window>gate
        # Ignore single clicks and isolated plosives.
        bursts=np.convolve(high.astype(int),[1,1,1],"valid")>=2
        runs=int(np.count_nonzero(np.diff(np.r_[False,bursts].astype(int))==1))
        if np.count_nonzero(bursts)>=4:
            c["reaction"]=True
            c["reaction_score"]=round(float(high.mean()),3)
            c["cue"]="Repeated bursts" if runs>=3 else "Sustained voice or audio rise"
            if runs>=3:c["laugh_candidate"]=True
    if context:
        import bisect
        first=bisect.bisect_left(context,(max(0,c["start"]-1),))
        snippets=[phrase for t,phrase in context[first:first+60] if t<=c["end"]]
        if snippets:
            token=" ".join(snippets)[:600]
            c["speech"]=token
            if re.search(r"\b(laugh(?:ing|ter)?|hahaha+|lol|lmao|haha)\b",token,re.I):c["laugh_candidate"]=True
            if re.search(r"\b(no way|oh my god|what the|insane|unbelievable|scream\w*)\b",token,re.I):
                c.update(reaction=True,cue="Exclamation in dialogue")

def rating(c):
    marks=clip_marks(c)
    parts=[]
    def add(points,why):
        if points:parts.append((int(points),why))
    add(18,"Base")
    if marks:add(min(42,14+8*(len(marks)-1)),f"{len(marks)} marked events")
    if c.get("template"):add(22,"HUD example")
    if c.get("ace") or len(marks)>=5:add(13,"Five or more events")
    if c.get("clutch") or c.get("opponents",0)>=2:add(16,"Clutch cue")
    add(min(10,4*c.get("heads",0)),"Headshot cue")
    if c.get("reaction"):add(14,"Reaction cue")
    if c.get("laugh_candidate"):add(8,"Repeated bursts or laughter")
    if c.get("funny") or c.get("favorite"):add(15,"Your tag")
    if c.get("fail"):add(6,"Possible fail")
    if c.get("event","").casefold() in ("goal","victory","winner","booyah","defuse","clutch","ace"):add(14,"Result cue")
    for key,title,scale in [("motion_strength","Motion",10),("sound_strength","Audio",10),("hud_strength","HUD change",7)]:
        add(round(min(2,max(0,c.get(key,0)))*scale),title)
    if c.get("quiet_screen"):add(-30,"Little visual change")
    if c.get("partial"):add(-10,"Incomplete clip")
    if c.get("confidence",1)<.7:add(-12,"Weak evidence")
    if c.get("face_change"):add(6,"Facecam motion")
    if c.get("verified",{}).get("zoned",0)>=3:add(6,"Repeated local changes")
    if c.get("excluded"):add(-75,c["excluded"])
    if c.get("neighbors10"):add(c["neighbors10"],"Similar reviews")
    if c.get("bonus10"):add(c["bonus10"],"HUD context")
    if c.get("event_weight"):add(c["event_weight"],"Event history")
    if c.get("preference"):add(c["preference"],"Personal model")
    c["score"]=max(0,min(100,sum(i for i,_ in parts)))
    c["why"]=" · ".join([*(f"{name} {v:+}" for v,name in parts),*c.get("signals10",[])])
    return c["score"]

def duplicate(a,b,same_source):
    if same_source:
        overlap=min(a["end"],b["end"])-max(a["start"],b["start"])
        if overlap>.75*min(a["end"]-a["start"],b["end"]-b["start"]):return True
    x,y=a.get("fingerprint"),b.get("fingerprint")
    return bool(x and y and len(x)==len(y)==80 and (int(x,16)^int(y,16)).bit_count()<=18)

def rank(c):
    return c.get("score",c.get("rank",0))

def choose(rows,varied=False):
    seen=[]
    pool=sorted(rows,key=lambda pair:rank(pair[1]),reverse=True)
    counts={}
    while pool:
        if varied:
            def strength(pair):
                c=pair[1]
                kind=(str(pair[0].path),c.get("event") or category(c))
                return rank(c)-counts.get(kind,0)*9
            i=max(range(len(pool)),key=lambda ix:strength(pool[ix]))
        else:i=0
        r,c=pool.pop(i)
        if any(duplicate(c,b,r is a or r.path==a.path) for a,b in seen):continue
        yield r,c
        seen.append((r,c))
        key=(str(r.path),c.get("event") or category(c))
        counts[key]=counts.get(key,0)+1

def category(c):
    if c.get("funny") or c.get("laugh_candidate"):return "Funny"
    if c.get("fail"):return "Fails"
    if c.get("clutch") or c.get("ace") or c.get("opponents"):return "Clutch"
    if c.get("reaction"):return "Reaction"
    if c.get("heads") or len(clip_marks(c))>=3:return "Skill"
    if c.get("template"):return "HUD"
    return "Action"

def features(c):
    return automation.features(c)+[float(c.get("laugh_candidate",False)),min(1,clip_length(c)/30),float(c.get("face_change",False))]

def model_path(name):
    return clipper.RUNTIME/"taste"/(hashlib.sha256(name.strip().casefold().encode()).hexdigest()+".json")

def read_model(name):
    try:
        path=model_path(name)
        if path.stat().st_size>4000:return {}
        m=json.loads(path.read_text())
        return validate(m)
    except (ValueError,TypeError,KeyError,OSError,RecursionError,OverflowError):return {}

def validate(m):
    if not isinstance(m,dict) or m.get("version")!=1:raise ValueError
    w=m["weights"]
    if not isinstance(w,list) or len(w)!=16 or not all(type(x) in (int,float) and -20<=x<=20 for x in w):raise ValueError
    if type(m["count"])!=int or not 4<=m["count"]<=10000000:raise ValueError
    if type(m["length"]) not in (int,float) or not 0<=m["length"]<=7200:raise ValueError
    return dict(version=1,weights=w,count=m["count"],length=m["length"])

def train(name,clips):
    import batch
    if len(clips)<4 or len({bool(c["checked"]) for c in clips})<2:
        raise ValueError("Review at least four clips and keep some while leaving others unchecked.")
    old=read_model(name)
    w=np.array(old.get("weights",[0.]*16),dtype=float)
    x=np.asarray([features(c) for c in clips],float)
    y=np.array([int(c["checked"]) for c in clips])
    importance=np.asarray([2. if c.get("feedback") in ("Excellent","Wrong detection","Missed event") else 1. for c in clips])
    for _ in range(200):
        prob=1/(1+np.exp(-np.clip(x@w,-25,25)))
        w-=.45*(x.T@((prob-y)*importance)/importance.sum()+.02*w)
    length=float(np.median([clip_length(c) for c in clips if c["checked"]]))
    out=validate(dict(version=1,weights=w.tolist(),count=old.get("count",0)+len(y),length=round(length,2)))
    if old:batch.atomic(model_path(name).with_suffix(".previous"),old)
    batch.atomic(model_path(name),out)
    return out
def personal(c,model):
    if model:
        value=float(np.dot(model["weights"],features(c)))
        length=model["length"]
        c["preference"]=round(15*math.tanh(value/2)+4*math.exp(-abs(clip_length(c)-length)/max(1,length)))
    else:c.pop("preference",None)

def face_changes(r,clips,stop,emit):
    if not r.detected_camera or not r.profile.get("face_motion"):return
    from studio_media import pixels,crop
    rect=pixels(r.detected_camera,r.meta["width"],r.meta["height"])
    if min(rect[2:])<20:return
    targets=sorted(clips,key=lambda c:-c.get("rank",0))[:24]
    for i,c in enumerate(targets):
        at=(clip_marks(c) or [c.get("peak",c["start"])])[-1]
        cache=clipper.RUNTIME/"signals"/(hud.key(r.path,["faceactivity7",rect,at])+".json")
        try:score=float(json.loads(cache.read_text()))
        except (ValueError,OSError):
            emit("status",f"Reviewing facecam movement   ·   {i+1}/{len(targets)}")
            args=["-ss",str(max(0,at-1)),"-i",str(r.path),"-t","3.5","-an","-vf",f"fps=4,{crop(rect)},scale=64:48,format=gray","-f","rawvideo"]
            x=[np.frombuffer(b,np.uint8) for b in hud.blocks(args,64*48,stop) if len(b)==64*48]
            if len(x)<6:continue
            delta=np.abs(np.diff(np.array(x,dtype=float),axis=0)).mean(axis=1)
            score=float(np.percentile(delta[3:],75)/max(6,np.median(delta[:3])))
            hud.save(cache,score)
        if score>=1.6:c["face_change"]=True

def profile_name(profile):
    name=profile.get("taste","").strip()
    if profile.get("per_game"):name+=" / "+profile.get("game","Universal")
    return name

def apply(r,clips,stop,emit):
    if not clips:return
    profile=r.profile
    audio=r.levels
    if profile.get("reaction"):
        track={"Second track":1,"Third track":2}.get(profile.get("reaction_track"),0)
        if track and track<len(r.meta["audio"]):audio=hud.waveform(r.path,r.meta,stop,track)
    if profile.get("deep") and profile.get("game") in ("VALORANT","Apex Legends"):
        import games
        try:
            pack=games.current(profile["game"])
            data=games.measure(r.path,r.meta,pack,stop,emit,profile.get("speed")=="Performance")
            marked=[c for c in clips if c.get("marks")]
            if marked:
                batch=[dict(c,peak=c["marks"][-1],template=True) for c in marked]
                refine(batch,data,audio,pack,r.meta["duration"])
                for c,candidate in zip(marked,batch):
                    for k in ("fingerprint","focus"):
                        if k in candidate:c[k]=candidate[k]
        except (RuntimeError,OSError,ValueError) as exc:
            if stop.is_set():raise Cancelled()
            emit("warning","Extra comparison skipped · "+str(exc)[-150:])
    try:face_changes(r,clips,stop,emit)
    except (OSError,ValueError,RuntimeError) as exc:
        if stop.is_set():raise Cancelled()
        emit("warning","Facecam analysis skipped · "+str(exc)[-140:])
    import engine10
    engine10.inspect(r,clips,stop,emit)
    words_in_video=dialogue(r,stop,emit)
    taste=read_model(profile_name(profile)) if profile.get("adapt") else {}
    reviews=intelligence.ledger() if profile.get("adapt") else {}
    models={}
    import local12,cut13
    thresholds=cut13.read_settings()
    nearest=engine10.train(reviews)
    if profile.get("adapt"):local12.add_models(nearest,clips)
    by_event=local12.index_reviews(reviews)
    for c in clips:
        if stop.is_set():raise Cancelled()
        c.setdefault("game",profile.get("game",""))
        if profile.get("reaction") or words_in_video:listen(c,audio if profile.get("reaction") else [],words_in_video)
        precision.story(c,profile,r.meta["duration"],words_in_video,audio)
        intelligence.context(c,audio,getattr(r,"speech_cues",[]),r.meta["duration"],profile)
        if profile.get("reaction") and profile.get("align10",True) and audio:
            engine10.align(c,audio,r.levels if audio is not r.levels else None,r.meta["duration"])
        cut13.verify(c)
        local12.verify(c,profile,r.meta["duration"])
        if c.get("sequence13"):c["proof12"].append(c["sequence13"])
        if reviews or nearest:
            intelligence.learned(c,by_event.get((c["game"],c.get("event","Activity")),{}))
            c["neighbors10"]=engine10.predict(c,nearest)
        if profile.get("per_game") and profile.get("adapt"):
            key=profile_name(dict(profile,game=c["game"]))
            if key not in models:models[key]=read_model(key)
            taste=models[key]
        c["detection"]=precision.evidence(c)
        local12.rate(c)
        threshold=thresholds.get(c["game"],0)
        if threshold and c.get("detection") is not None and c["detection"]<threshold:
            c.update(hold13=threshold,checked=False)
            c["proof12"].append("Below personal evidence threshold "+str(threshold))
        personal(c,taste)
        rating(c)
    floor=int(profile.get("floor","0").split()[0])
    kept=[]
    for c in sorted(clips,key=rank,reverse=True):
        if profile.get("dedup",True) and any(duplicate(c,b,True) for b in kept):
            c["duplicate"]=True
            c["checked"]=False
        elif c["score"]<floor or not precision.qualify(c,profile):
            c["checked"]=False
        elif c["checked"]:kept.append(c)

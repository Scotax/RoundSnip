"""Optional second pass over HUD patches. Audio peaks are evidence, never personal kills."""
import hashlib,json,math,os,tempfile,subprocess as sp,uuid
from pathlib import Path
import cv2
import numpy as np
from studio_media import FF,HIDDEN,Cancelled,round_groups,clip_marks
import clipper,acceleration,replay_hud,feed_timing

def key(path,version):
    s=path.stat()
    return hashlib.sha256(json.dumps([str(path.resolve()),s.st_size,s.st_mtime_ns,version]).encode()).hexdigest()

def save(file,data):
    try:
        file.parent.mkdir(parents=True,exist_ok=True)
        tmp=file.with_name(uuid.uuid4().hex+".tmp")
        tmp.write_text(json.dumps(data,separators=(",",":")),encoding="utf8")
        tmp.replace(file)
    except OSError:pass

def blocks(args,size,stop):
    with tempfile.TemporaryFile() as errors, sp.Popen([FF,"-v","error","-nostdin",*args,"pipe:1"],
            stdout=sp.PIPE,stderr=errors,creationflags=HIDDEN|acceleration.priority()) as proc:
        try:
            while True:
                if stop and stop.is_set():raise Cancelled()
                buf=proc.stdout.read(size)
                if not buf:break
                yield buf
            if proc.wait():
                errors.seek(0)
                raise RuntimeError(errors.read().decode(errors="replace")[-400:])
        finally:
            if proc.poll() is None:proc.kill()

def combine(path,meta,args,size,stop,segment=None):
    """Cache audio from the same input pass as visual analysis, with bounded scratch space."""
    levels=clipper.RUNTIME/"signals"/(key(path,["pcm9",*segment] if segment else ["levels2",0])+".json")
    if not meta["audio"] or levels.exists() or (not segment and meta["duration"]>10800):
        yield from blocks(args,size,stop)
        return
    with tempfile.TemporaryDirectory() as td:
        raw=Path(td)/"levels.pcm"
        offset=args.index("-i")+2
        args=args[:offset]+(["-t",str(segment[1])] if segment else [])+["-map","0:a:0","-vn","-ac","1","-ar","8000","-f","s16le",str(raw)]+args[offset:]
        yield from blocks(args,size,stop)
        values=[]
        with raw.open("rb") as f:
            while buf:=f.read(160000):
                if stop and stop.is_set():raise Cancelled()
                x=np.frombuffer(buf,np.int16).astype(np.float32)
                if len(x)<800:break
                z=x[:len(x)//800*800].reshape(-1,800)
                values.extend(np.round(np.sqrt(np.mean(z*z,axis=1))).astype(int).tolist())
        save(levels,values)

def waveform(path,meta,stop=None,track=0):
    if not meta["audio"]:return []
    file=clipper.RUNTIME/"signals"/(key(path,["levels2",track])+".json")
    try:return json.loads(file.read_text())
    except (ValueError,OSError):pass
    values=[]
    for buf in blocks(["-i",str(path),"-map",f"0:a:{track}","-vn","-ac","1","-ar","8000",
                       "-f","s16le"],800*2*50,stop):
        x=np.frombuffer(buf,np.int16).astype(np.float32)
        if len(x)<800:break
        z=x[:len(x)//800*800].reshape(-1,800)
        values.extend(np.round(np.sqrt(np.mean(z*z,axis=1))).astype(int).tolist())
    save(file,values)
    return values

def name_templates(text):
    # Generate local grayscale references in several common HUD widths.
    if not text:return []
    from PySide6.QtGui import QImage,QPainter,QFont,QColor
    image=QImage(540,42,QImage.Format_RGB32)
    image.fill(0)
    painter=QPainter(image)
    font=QFont("Arial")
    font.setPixelSize(24)
    font.setWeight(QFont.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(2,30,text)
    painter.end()
    gray=np.frombuffer(image.constBits(),dtype=np.uint8).reshape(42,540,4)[:,:,0].copy()
    x,y,w,h=cv2.boundingRect(gray)
    if not w or not h:return []
    return [cv2.resize(gray[y:y+h,x:x+w],(min(235,max(18,round(w*f))),11),interpolation=cv2.INTER_AREA)
            for f in (.57,.585,.596,.607,.62,.64)]

def medal(gray):
    # Central white skull, dark eyes, concentric bright ring.
    small=cv2.resize(gray,(80,80))
    y,x=np.ogrid[:80,:80]
    r=np.hypot(x-40,y-40)
    ring=(r>21)&(r<32)
    return bool((small[27:53,27:53]>193).mean()>.23 and
                (small[34:46,27:53]<120).mean()>.095 and (small[ring]>185).mean()>.10)

def clutch(gray):
    # The CLUTCH result has six aligned capitals in the wide panel.
    _,_,stats,_=cv2.connectedComponentsWithStats((gray>201).astype(np.uint8))
    letters=sorted((x,w) for x,y,w,h,n in stats[1:] if 55<h<80 and 12<w<55 and n>350)
    if len(letters)!=6:return False
    width=letters[-1][0]+letters[-1][1]-letters[0][0]
    return bool(190<width<295 and abs(letters[0][0]+width/2-gray.shape[1]/2)<14)

def headshot(band):
    # Four broken corner strokes with a horizontal and vertical reticle.
    template=np.zeros((25,25),np.uint8)
    for i in range(4):
        template[1:10,11:13]=255
        cv2.line(template,(3,9),(8,4),255,2)
        template=cv2.rotate(template,cv2.ROTATE_90_CLOCKWISE)
    return cv2.minMaxLoc(cv2.matchTemplate((band>205).astype(np.uint8),template,cv2.TM_CCOEFF_NORMED))[1]>.505

def inspect_hud(path,meta,username,stop,emit):
    file=clipper.RUNTIME/"signals"/(key(path,["hud7",username])+".json")
    try:return json.loads(file.read_text())
    except (ValueError,OSError):pass
    refs=name_templates(username)
    decoder=[] if acceleration.choice=="CPU" else ["-hwaccel","auto"]
    graph=("fps=4:start_time=0,scale=1920:1080,format=gray,split=6[a][b][c][d][e][q];"
           "[a]crop=600:248:1316:84[f];[b]crop=180:180:870:766[m];"
           "[c]crop=342:100:789:164[r];[d]scale=128:72[g];"
           "[e]crop=260:46:548:22[left];[q]crop=260:46:1112:22[right];"
           "[f][m][r][g][left][right]xstack=inputs=6:layout=0_0|0_248|180_248|180_348|0_428|260_428:fill=black[stack]")
    args=[*decoder,"-i",str(path),"-an","-filter_complex",graph,"-map","[stack]","-pix_fmt","gray","-f","rawvideo"]
    tracker=replay_hud.Tracker()
    from insights import alive
    info=dict(medals=[],clutches=[],heads=[],motion=[],teams=[])
    before=None
    for i,buf in enumerate(combine(path,meta,args,600*474,stop)):
        if len(buf)!=600*474:break
        t=i/4
        if i%8==0:
            emit("status",f"Checking medals and HUD   ·   {int(t)} / {int(meta['duration'])} s")
            emit("percent",min(100,round(100*t/meta["duration"])))
        f=np.frombuffer(buf,np.uint8).reshape(474,600)
        info['teams'].append([t,alive(f[428:,:260]),alive(f[428:,260:520])])
        if medal(f[248:428,:180]):info["medals"].append(t)
        if clutch(f[248:348,180:522]):info["clutches"].append(t)
        small=f[348:420,180:308]
        info["motion"].append(0 if before is None else int(cv2.absdiff(before,small).mean()))
        before=small.copy()
        rows=[]
        for cy in feed_timing.CENTERS:
            band=f[cy-15:cy+15,:]
            if (band[:,394:580]>221).sum()<110:continue
            head=headshot(band[:,270:502])
            if head and not refs:info["heads"].append(t)
            if refs:
                # Only consider text positioned before the weapon, never the right-side victim.
                text=band[5:25,:390]
                for ref in refs:
                    _,score,_,(x,_)=cv2.minMaxLoc(cv2.matchTemplate(text,ref,cv2.TM_CCOEFF_NORMED))
                    if score>.56 and x>=36 and x+ref.shape[1]<387 and band[:,x-34:x].std()>18:
                        if head:info["heads"].append(t)
                        rows.append(replay_hud.signature(cv2.resize(band[2:-2,524:578],(27,13))))
                        break
        tracker.update(t,rows)
    info["names"]=tracker.kills
    save(file,info)
    return info

def near(values,t,lo,hi):
    return any(t+lo<=v<=t+hi for v in values)

def apply(doc,signals,levels,player=False):
    doc=dict(doc,events=[dict(e) for e in doc["events"]])
    events=doc["events"]
    for t in signals.get("names",[]):
        if not any(e["type"]=="kill" and abs(t-e["t"])<1 for e in events):
            events.append(dict(id=f"name-{round(t*1000)}",type="kill",t=t,source="name",counted=True))
    events.sort(key=lambda e:e["t"])
    for event in events:
        if event.get("type")!="kill":continue
        t=event["t"]
        i=int(t*10)
        base=levels[max(0,i-30):max(0,i-5)]
        burst=max(levels[max(0,i-4):i+6],default=0)
        has_audio=bool(base and burst>max(100,2*np.median(base)))
        seen=near(signals.get("medals",[]),t,-.25,1.25)
        named=near(signals.get("names",[]),t,-.55,.55)
        confidence=(.48 if event.get("source")=="name" else .85 if doc.get("replay") else .72)
        if player and not named:confidence-=.12
        confidence=min(.99,confidence+.16*seen+.08*has_audio+.1*named)
        event.update(medal=seen,burst=has_audio,named=named,confidence=round(confidence,2),
                     head=near(signals.get("heads",[]),t,0,.75) and not near(signals.get("heads",[]),t,-.75,-.25))
    doc["teams"]=signals.get("teams",[])
    doc["clutches"]=signals.get("clutches",[])
    doc["motion"]=signals.get("motion",[])
    return doc

def enrich(clips,doc):
    events={e["id"]:e for e in doc["events"]}
    for c in clips:
        hits=[events[i] for i in c.get("event_ids",[]) if i in events]
        count=len(hits)
        c["confidence"]=min((e.get("confidence",.85 if doc.get("replay") else .72) for e in hits),default=1.)
        c["heads"]=sum(e.get("head",False) for e in hits)
        c["ace"]=count>=5 and bool(c.get("round"))
        c["clutch"]=sum(c["end"]-5<=t<=c["end"]+.4 for t in doc.get("clutches",[]))>=2
        from insights import duel
        n=duel(doc.get("teams",[]),c["start"],c["end"])
        if n:c["opponents"]=n
        c["evidence"]=", ".join(f"{sum(bool(e.get(k)) for e in hits)} {label}" for k,label in
                            [("medal","medals"),("named","name matches"),("burst","sound peaks")])
        c["rank"]=round(12*count+3*n+15*c["ace"]+16*c["clutch"]+5*c["heads"]+10*c["confidence"])
    return clips

def action_peaks(levels,seconds):
    # Game-agnostic highlights are labelled as audio peaks, never kills.
    if not levels:return []
    high=max(160,np.percentile(levels,97))
    peaks=[]
    for i in np.argsort(levels)[::-1]:
        t=int(i)/10
        if levels[i]<high or len(peaks)>=min(80,math.ceil(seconds/35)):break
        if all(abs(t-u)>18 for u in peaks):peaks.append(t)
    return [dict(start=max(0,t-7),end=min(seconds,t+5),marks=[],checked=True,peak=t) for t in sorted(peaks)]

"""Read VALORANT's replay HUD. The normal local-player outline is absent here."""
import hashlib
import json
from pathlib import Path
import subprocess as sp
import tempfile

import cv2
import acceleration
import numpy as np

from studio_media import FF, HIDDEN, Cancelled, snapshot

FPS = 4
VERSION = "replay-2"


def replay_key(key):
    # White square around the replay control, with a dark key label.
    return (key.shape == (32,32) and np.median(key[3:-3,3:-3]) > 155
            and (key[7:25,7:25] < 127).sum() > 20
            and all(np.median(e) > 160 for e in
                    (key[1:4],key[-4:-1],key[:,1:4],key[:,-4:-1])))


def signature(image):
    data=image.astype(np.float32).ravel()
    data-=data.mean()
    return data/max(float(np.linalg.norm(data)),1e-6)


def identify(path, duration, stop):
    cards=[]
    # Check a second point when the replay timeline hides the player card.
    for fraction in (.18,.69,.41,.85,.08):
        if stop and stop.is_set():
            raise Cancelled()
        data=snapshot(path,duration*fraction,1920)
        frame=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_GRAYSCALE)
        if frame is None:
            continue
        if frame.shape!=(1080,1920):
            frame=cv2.resize(frame,(1920,1080))
        if replay_key(frame[860:892,1585:1617]):
            cards.append(frame[795:875,30:430].copy())
        if fraction==.69 and not cards:
            return None
    if len(cards)<2:
        return None
    # Use the most frequently shown POV, keeping the name and avatar together.
    fingerprints=[signature(c[:,:80]) for c in cards]
    groups=[[c for c,x in zip(cards,fingerprints) if x@y>.75] for y in fingerprints]
    group=max(groups,key=len)
    if len(group)<2:
        return None
    card=np.median(group,axis=0).astype(np.uint8)
    portrait=cv2.resize(card[:,:80],(67,67),interpolation=cv2.INTER_AREA)[22:52,14:52]
    name=card[27:55,88:]
    cols=np.flatnonzero((name>224).sum(axis=0)>2)
    if len(cols)<8 or portrait.std()<18:
        return None
    width=min(int(cols[-1])+4,210)
    name=cv2.resize(name[:,:width],(max(8,round(width*.67)),19),interpolation=cv2.INTER_AREA)
    return portrait,name


def attackers(feed, player):
    """Match only the large attacker icon and adjacent name, never the victim or assists."""
    portrait,name=player
    response=cv2.matchTemplate(feed[:,:420],portrait,cv2.TM_CCOEFF_NORMED)
    for row in range(6):
        y=14+round(39.2*row)
        _,quality,_,(x,dy)=cv2.minMaxLoc(response[y-5:y+6])
        if quality<.69:
            continue
        top=y-5+dy
        text=feed[top:top+30,x+49:x+62+name.shape[1]]
        if text.shape[1]<name.shape[1]:
            continue
        match=cv2.minMaxLoc(cv2.matchTemplate(text,name,cv2.TM_CCOEFF_NORMED))[1]
        if match<.44:
            continue
        # The victim stays right-aligned as rows animate and scroll.
        victim=feed[top+2:top+28,524:578]
        if victim.std()>12:
            yield signature(cv2.resize(victim,(27,13),interpolation=cv2.INTER_AREA))


class Tracker:
    def __init__(self):
        self.active=[]
        self.kills=[]

    def update(self,t,rows):
        self.active=[r for r in self.active if t-r[1]<=1.25]
        for victim in rows:
            matches=[(float(r[2]@victim),i) for i,r in enumerate(self.active) if r[1]!=t]
            sim,i=max(matches,default=(-1,None))
            if sim<.60:
                self.active.append([t,t,victim,1])
                continue
            track=self.active[i]
            track[1:]=[t,victim,track[3]+1]
            if track[3]==2:
                self.kills.append(track[0])


def norm(g):
    x,y,w,h=cv2.boundingRect(g)
    v=cv2.resize(g[y:y+h,x:x+w],(12,20),interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(v.astype(np.float32),(5,5),1.05).flatten()


def digits():
    # Compare small score glyphs to locally drawn numerals. No language model
    # or installation of an OCR service is needed.
    shapes=[]
    for i in range(10):
        canvas=np.zeros((80,80),np.uint8)
        cv2.putText(canvas,str(i),(5,65),cv2.FONT_HERSHEY_SIMPLEX,2,255,5,cv2.LINE_AA)
        shapes.append(norm(canvas))
    shapes=np.float32(shapes)
    return shapes/np.linalg.norm(shapes,axis=1,keepdims=True)


DIGITS=digits()


def score(img,x):
    a=img[36:66,x-19:x+19]
    mask=(a>max(215,min(240,float(np.median(a))+34))).astype(np.uint8)
    vals=[]
    for u,v,w,h,area in sorted(cv2.connectedComponentsWithStats(mask)[2][1:].tolist()):
        if not (3<=w<=14 and 17<=h<=23 and 26<area<165 and 2<=v<=8):
            continue
        glyph=norm(mask[v:v+h,u:u+w]*255)
        sims=DIGITS@glyph/np.linalg.norm(glyph)
        val=1 if w<8 else int(sims.argmax())
        vals.append(val)
    if len(vals) in (1,2):
        n=int(''.join(map(str,vals)))
        if n<=40:
            return n


def boundaries(readings, duration):
    # Confirm a stable score across several frames. A replay seek can jump
    # several rounds and may omit the entire result, including the score change.
    current=None
    start=0
    rounds=[]
    for i,pair in enumerate(readings):
        if pair is None or pair==current or readings[i:i+8].count(pair)<5:
            continue
        if current is not None:
            prev=next((j for j in range(i-1,-1,-1) if readings[j]==current),0)
            gap=(i-prev-1)/FPS
            advance=sum(pair)-sum(current)
            if gap>=1 or advance!=1:
                end=(prev+1)/FPS
            else:
                end=i/FPS+3
            end=min(end,duration)
            if end>start:
                rounds.append(dict(start=start,end=end,number=sum(current)+1,
                                   partial=gap>=1 or advance!=1))
                start=end
        current=pair
    if current is not None and start<duration:
        rounds.append(dict(start=start,end=duration,number=sum(current)+1,partial=True))
    return rounds


def frames(path,meta,stop):
    # Decode once, returning only the HUD patches. Use a bounded pipe so long
    # recordings do not retain any video frames in memory.
    scale="" if (meta["width"],meta["height"])==(1920,1080) else "scale=1920:1080,"
    graph=(f"fps={FPS}:start_time=0,{scale}format=gray,split=3[a][b][c];"
           "[a]crop=600:248:1316:84[f];[b]crop=540:72:690:0[s];"
           "[c]crop=32:32:1585:860[k];[f][s][k]xstack=inputs=3:layout=0_0|0_248|540_248:fill=black")
    decoder=[] if acceleration.choice=="CPU" else ["-hwaccel","auto"]
    args=[FF,"-v","error","-nostdin",*decoder,"-i",str(path),"-an",
          "-filter_complex",graph,"-pix_fmt","gray","-f","rawvideo","pipe:1"]
    with tempfile.TemporaryFile() as errors, sp.Popen(args,stdout=sp.PIPE,stderr=errors,creationflags=HIDDEN) as proc:
        try:
            while True:
                if stop and stop.is_set():
                    raise Cancelled()
                buf=proc.stdout.read(600*320)
                if not buf:
                    break
                if len(buf)!=600*320:
                    raise RuntimeError("Incomplete frame during replay analysis.")
                yield np.frombuffer(buf,np.uint8).reshape(320,600)
            if proc.wait():
                errors.seek(0)
                raise RuntimeError(errors.read().decode(errors="replace")[-450:] or "Replay decoding failed.")
        finally:
            if proc.poll() is None:
                proc.kill()


def scan(path,meta,player,progress=None,stop=None):
    tracker=Tracker()
    readings=[]
    duration=meta["duration"]
    for i,image in enumerate(frames(path,meta,stop)):
        if progress and i%FPS==0:
            progress(i/FPS,duration)
        if not replay_key(image[248:280,540:572]):
            readings.append(None)
            continue
        pair=tuple(score(image[248:320],x) for x in (132,408))
        readings.append(None if None in pair else pair)
        tracker.update(i/FPS,attackers(image[:248],player))
    if len(readings)/FPS<duration-2:
        raise RuntimeError("Replay analysis stopped before the end of the recording.")
    rounds=boundaries(readings,duration)
    events=[dict(id=f"replay-{round(t*1000)}",t=t,type="kill",counted=True,source="replay")
            for t in sorted(tracker.kills) if t<duration]
    return dict(game="valorant",replay=True,video=dict(path=str(path),duration=duration),
                events=events,rounds=rounds)


def analyze(path,meta,cache,progress=None,stop=None,force=False):
    """Return None for regular gameplay. Cache detections separately from Aditor."""
    path=Path(path).resolve()
    stat=path.stat()
    key=[VERSION,str(path),stat.st_size,stat.st_mtime_ns]
    file=Path(cache)/(hashlib.sha256(json.dumps(key).encode()).hexdigest()+".json")
    if not force and file.is_file():
        try:
            data=json.loads(file.read_text(encoding="utf8"))
            if data.get("replay") is False:
                return None
            if data.get("replay") and "events" in data and "rounds" in data:
                return data
        except (ValueError,OSError,AttributeError):
            pass
    try:
        player=identify(path,meta["duration"],stop)
        result=scan(path,meta,player,progress,stop) if player is not None else None
    except (cv2.error,sp.TimeoutExpired) as exc:
        raise RuntimeError("Could not read the replay HUD.") from exc
    try:
        file.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=file.parent,mode="w",delete=False,encoding="utf8") as fp:
            json.dump(result or {"replay":False},fp)
        Path(fp.name).replace(file)
    except OSError:
        pass
    return result

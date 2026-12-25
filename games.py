"""Data-only game profiles, HUD examples and local multimodal highlight detection."""
from pathlib import Path
import json,math,re,base64,hashlib
import numpy as np
import cv2
import clipper,scout,precision,intelligence
import signals_hud as hud
from studio_media import Cancelled

AUTO="Auto detect"
UNIVERSAL="Universal"
NATIVE=("VALORANT","Apex Legends")
# Windows describe the buildup, reaction and minimum separation. Activity zones are
# normalized to the picture so that the same profile can be used across resolutions.
GROUPS={
"Competitive":((6,4,12),(.67,.04,.32,.24),1.1,.9,"Elimination|Clutch|Headshot|Victory"),
"Battle royale":((9,6,18),(.27,.55,.46,.31),1,.95,"Knock|Elimination|Squad wipe|Victory"),
"Sports":((10,6,16),(.24,0,.52,.20),.78,1.15,"Goal|Save|Score|Win"),
"Racing":((6,5,12),(.60,.48,.38,.46),1.25,.6,"Overtake|Drift|Crash|Finish"),
"Arena":((9,5,14),(.22,.03,.56,.23),.9,1,"Team fight|Streak|Objective|Win"),
"Fighting":((6,4,9),(.18,.28,.64,.36),1.05,.9,"KO|Combo|Perfect|Comeback"),
"Adventure":((9,6,20),(.20,.15,.60,.66),.85,1.15,"Discovery|Death|Achievement|Boss"),
"Horror":((8,6,18),(.10,.12,.80,.76),.68,1.35,"Scare|Chase|Escape|Reaction"),
"Mobile":((7,5,14),(.20,.20,.60,.60),1,1,"Elimination|Victory|Score|Reaction"),
"Universal":((7,5,15),(.15,.12,.70,.76),1,1,"Highlight|Reaction|Victory|Result")}
CATALOG={}
def register(group,rows):
    for row in rows.split(";"):
        name,*aliases=row.split("|")
        CATALOG[name]=(group,[name,*aliases])
register("Competitive","VALORANT|valo;CS2|counter strike 2|csgo|cs go;Rainbow Six Siege|r6s;Overwatch 2|overwatch|ow2;Marvel Rivals;Call of Duty|cod|modern warfare|black ops;The Finals")
register("Battle royale","Apex Legends|apex;PUBG|pubg pc;BGMI|battlegrounds mobile india;Free Fire|garena free fire;Fortnite;Warzone")
register("Sports","Rocket League;EA Sports FC|ea fc|fc 25|fc 26|fifa;eFootball;Cricket 24")
register("Racing","Forza Horizon|fh5|fh4;F1|formula 1")
register("Arena","League of Legends|leagueoflegends;Dota 2|dota;Mobile Legends|mlbb")
register("Fighting","Tekken 8|tekken;Street Fighter 6|sf6;Mortal Kombat")
register("Adventure","GTA V / GTA RP|gta 5|gta v|gta rp|gtav|gta5|fivem;Minecraft;Roblox;Red Dead Redemption 2|rdr2;Elden Ring;Among Us")
register("Horror","Outlast;Phasmophobia;Resident Evil;Dead by Daylight|dbd;Lethal Company;Five Nights at Freddy's|fnaf")
register("Mobile","Free Fire MAX;COD Mobile|codm|call of duty mobile;PUBG Mobile|pubgm;Clash Royale;Clash of Clans;Brawl Stars;Stumble Guys")
precision.expand(register)
import games12
games12.expand(register,CATALOG)
MOBILE={"Mobile Legends","BGMI","Free Fire"}|{n for n,(g,_) in CATALOG.items() if g=="Mobile"}
SPECIAL={"Rocket League":"Goal|Save|Aerial|Assist|Overtime","Cricket 24":"Six|Four|Wicket|Catch",
         "GTA V / GTA RP":"Chase|Conversation|Crash|Fight|Reaction","Minecraft":"Discovery|Clutch|Boss|Achievement",
         "VALORANT":"Headshot|Ace|Clutch|Sheriff|Operator|Vandal|Phantom|Defuse",
         "CS2":"Headshot|Ace|AWP|Defuse|Clutch","BGMI":"Knock|Squad wipe|Grenade|Winner",
         "Clash Royale":"Crown|Tower|Victory","Apex Legends":"Knock|Squad wipe|Champion"}
SPECIAL.update({
    "Fortnite":"Victory Royale|Knock|Elimination|Build fight",
    "EA Sports FC":"Goal|Penalty|Save|Last minute",
    "Free Fire":"Booyah|Headshot|Squad wipe|Knock",
    "Free Fire MAX":"Booyah|Headshot|Squad wipe|Knock",
    "PUBG":"Knock|Squad wipe|Winner|Grenade",
    "PUBG Mobile":"Knock|Squad wipe|Winner|Grenade",
    "Warzone":"Team wiped|Victory|Downed|Gulag",
    "VALORANT":"Headshot|Ace|Clutch|Sheriff|Operator|Vandal|Phantom|Defuse|Knife|Flick",
    "CS2":"Headshot|Ace|AWP|Defuse|Clutch|One tap|Spray transfer"})
SPECIAL.update(precision.LABELS)
def profile(game):
    group=CATALOG.get(game,("Universal",))[0]
    timing,roi,m,a,events=GROUPS[group]
    if game in ("GTA V / GTA RP","GTA VI","GTA Online"):timing,m,a=(12,8,20),.55,1.4
    if game=="Rocket League":timing=(6,4,11)
    if game in ("BGMI","Free Fire","PUBG Mobile","Free Fire MAX"):roi=(.22,.44,.56,.37)
    roi=precision.ZONES.get(game,roi)
    return dict(name=game,group=group,timing=list(timing),roi=list(roi),motion=m,audio=a,
                tags=list(dict.fromkeys((SPECIAL.get(game,events)+"|"+intelligence.EXTRA[group]).split("|")+games12.labels(game,group))),examples=[],version=1)

def valid_rect(r):
    return isinstance(r,list) and len(r)==4 and all(type(x) in (float,int) and 0<=x<=1 for x in r) and min(r[2:])>=.012 and r[0]+r[2]<=1.00001 and r[1]+r[3]<=1.00001

def clean_name(name):
    if not isinstance(name,str) or not re.fullmatch(r"[\w ./'()+-]{1,42}",name) or not name.strip() or name.startswith("Other"):
        raise ValueError("Use a short game or event name with letters or numbers.")
    return name.strip()

def validate(data):
    if not isinstance(data,dict) or data.get("version")!=1:raise ValueError("Unsupported game pack.")
    name=clean_name(data["name"])
    if name in (AUTO,UNIVERSAL):raise ValueError("Use a different profile name.")
    out=profile(name)
    timing=data["timing"]
    if not isinstance(timing,list) or len(timing)!=3 or not all(type(t)==int and 1<=t<=90 for t in timing):
        raise ValueError("Invalid clip timing.")
    out["timing"]=timing
    examples=data["examples"]
    if not isinstance(examples,list) or len(examples)>20:raise ValueError("Use at most 20 examples per profile.")
    for e in examples:
        if not valid_rect(e["box"]) or len(base64.b64decode(e["pixels"],validate=True))!=48*20:
            raise ValueError("Invalid example rectangle or image.")
        threshold=float(e["threshold"])
        if not .5<=threshold<=1:raise ValueError("Invalid match setting.")
        out["examples"].append(dict(box=e["box"],pixels=e["pixels"],label=clean_name(e["label"]),
                                    threshold=threshold,negative=bool(e.get("negative"))))
    return out

def pack_path(name):
    return clipper.RUNTIME/"game-packs"/(hashlib.sha256(name.casefold().encode()).hexdigest()+".json")

def read_pack(f):
    if f.stat().st_size>85000:raise ValueError("Oversized game profile.")
    return validate(json.loads(f.read_text(encoding="utf-8-sig")))

def installed():
    result={}
    for f in (clipper.RUNTIME/"game-packs").glob("*.json"):
        try:
            p=read_pack(f)
            result[p["name"]]=p
        except (OSError,TypeError,KeyError,ValueError,RecursionError):continue
    return result

def current(name):
    try:return read_pack(pack_path(name))
    except (OSError,TypeError,KeyError,ValueError,RecursionError):return profile(name)

def names():
    return [AUTO,*NATIVE,UNIVERSAL,*sorted((set(CATALOG)|set(installed()))-set(NATIVE)),"Other · sound peaks"]

def norm(value):
    return " "+re.sub(r"[\W_]+"," ",str(value).casefold()).strip()+" "

def detect(title,image=None):
    return precision.auto_game(title,image,installed(),CATALOG,norm,similarity,UNIVERSAL)

def patch(frame,box):
    h,w=frame.shape[:2]
    x,y,b,d=box
    tile=frame[int(y*h):max(int(y*h)+1,round((y+d)*h)),int(x*w):max(int(x*w)+1,round((x+b)*w))]
    return cv2.resize(tile,(48,20),interpolation=cv2.INTER_AREA)

def sample(frame,box,label,threshold=.82,negative=False):
    if not valid_rect(box):raise ValueError("Draw a box around a visible icon.")
    pixels=patch(frame,box)
    if pixels.std()<7:raise ValueError("Choose a more distinctive, higher contrast region.")
    return dict(box=box,pixels=base64.b64encode(pixels.tobytes()).decode("ascii"),label=clean_name(label),
                threshold=threshold,negative=negative)

def similarity(frame,e):
    return intelligence.similarity(frame,e,patch)

def matches(frame,examples):
    if not examples:return {}
    cropped=intelligence.content_box(frame)
    found={}
    rejected=set()
    for e in examples:
        label=e["label"]
        if label in ("Game HUD",*intelligence.REGIONS) or __import__("engine10").context_only(label):continue
        value=similarity(frame,e)
        if cropped is not None and value<e["threshold"]:value=max(value,similarity(cropped,e)-.025)
        if value<e["threshold"]:continue
        if e["negative"]:rejected.add(label)
        else:found[label]=max(value,found.get(label,0))
    return {k:v for k,v in found.items() if k not in rejected}

def measure(path,meta,p,stop,emit,eco=False,mode="Balanced"):
    return precision.scan_frames(path,meta,p,stop,emit,eco,mode)

def peaks(p,data,levels,duration):
    """Robust within-recording normalization. Avoid counting activity as a known game event."""
    rows=np.array(data["rows"])
    fps=data["fps"]
    n=math.ceil(len(rows)/fps)
    def pool(x,step):
        a=np.zeros(n*step,dtype=float)
        a[:min(len(a),len(x))]=x[:len(a)]
        return a.reshape(n,step).max(axis=1)
    scale=precision.scale
    m=scale(pool(rows[:,0],fps),9)
    z=scale(pool(rows[:,1],fps),6)
    a=scale(pool(levels,10),160)
    joint,explanation=intelligence.family(p,m,z,a)
    score=m*p["motion"]+z*.48+a*p["audio"]+.38*joint
    support,sequence=__import__("cut13").sequence(p,m,z,a)
    score+=.23*support
    # Suppress isolated full-screen transitions without sound.
    score[(pool(rows[:,2],fps)>.5)&(a<.25)]*=.25
    before,after,gap=p["timing"]
    clips=[]
    def make(at,label,rank,evidence):
        if at>=duration or duration<.15:return
        i=min(len(score)-1,int(at))
        clips.append(dict(start=max(0,at-before),end=min(duration,at+after),marks=[],peak=at,
                          motion_strength=round(float(m[i]),3),sound_strength=round(float(a[i]),3),
                          hud_strength=round(float(z[i]),3),template=label not in ("Motion","Sound","HUD change"),
                          game=p["name"],event=label,rank=int(rank),checked=True,reason=evidence))
    for t,label,quality in data["events"]:
        other=next((c for c in reversed(clips) if abs(c["peak"]-t)<gap),None)
        if other:
            other["end"]=min(duration,t+after)
            other["rank"]+=8
            other.setdefault("also",[]).append(label)
        else:make(t,label,40*quality,f"HUD example · {quality:.0%} similarity")
    for i in np.argsort(-score):
        if score[i]<.75 or len(clips)>=min(120,max(1,math.ceil(duration/22))):break
        t=float(i)+.25
        if any(abs(t-c["peak"])<gap for c in clips):continue
        kind="Sound" if a[i]>m[i]+z[i]*.5 else "HUD change" if z[i]>m[i] else "Motion"
        make(t,kind,score[i]*11,f"Activity · sound {a[i]:.1f}, motion {m[i]:.1f}, zone {z[i]:.1f}")
        if clips and clips[-1].get("peak")==t:
            if joint[i]>.55:clips[-1]["reason"]+=" · "+explanation
            if support[i]>.55:
                clips[-1]["sequence13"]=sequence
                clips[-1]["reason"]+=" · "+sequence
    return sorted(clips,key=lambda c:c["start"])

def scan(path,meta,p,stop,emit,eco=False,mode="Balanced",recover=False):
    data=measure(path,meta,p,stop,emit,eco,mode)
    levels=hud.waveform(path,meta,stop)
    emit("status","Reviewing candidate windows and repeated plays…")
    clips=intelligence.segmented(p,data,levels,meta["duration"])
    if recover and not eco:
        emit("status","Checking gaps between highlights…")
        clips.extend(__import__("local12").recover(p,data,levels,meta["duration"],clips,stop))
        clips.sort(key=lambda c:c["start"])
    if clips:emit("candidates",[(str(path),c["game"],c["peak"],c["event"]) for c in clips[:180]])
    precision.verify(path,meta,p,clips,data,stop,emit,mode,eco)
    return clips,levels

def enrich_native(path,meta,clips,p,stop,emit):
    if not p["examples"]:return
    data=measure(path,meta,p,stop,emit)
    for c in clips:
        for at,label in data.get("blocked",[]):
            if any(abs(t-at)<1.2 for t in c.get("marks",[])):c["excluded"]=label
    for t,label,score in data["events"]:
        clip=next((c for c in clips if c["start"]<=t<c["end"]),None)
        if clip:
            if not clip.get("event"):clip["event"]=label
            elif label!=clip["event"]:clip.setdefault("also",[]).append(label)
            clip["rank"]=clip.get("rank",0)+6
        else:
            before,after,_=p["timing"]
            clips.append(dict(start=max(0,t-before),end=min(meta["duration"],t+after),peak=t,marks=[],
                              event=label,game=p["name"],rank=round(score*40),checked=True,
                              reason=f"HUD example · {score:.0%} similarity"))
    clips.sort(key=lambda c:c["start"])


def download_pack(url,stop):
    from urllib.parse import urlsplit
    import http.client
    target=urlsplit(url)
    if target.scheme!="https" or target.netloc!="raw.githubusercontent.com" or target.query or target.fragment or not re.fullmatch(r"/[\w.-]+/[\w.-]+/[\w./%-]+\.json",target.path,re.ASCII):
        raise ValueError("Use a raw.githubusercontent.com HTTPS JSON URL without parameters.")
    if stop.is_set():raise Cancelled()
    conn=http.client.HTTPSConnection("raw.githubusercontent.com",timeout=12)
    try:
        conn.request("GET",target.path)
        result=conn.getresponse()
        raw=result.read(85001)
        if result.status!=200 or len(raw)>85000:raise ValueError("Profile unavailable or too large.")
        if stop.is_set():raise Cancelled()
        return validate(json.loads(raw.decode("utf-8-sig")))
    finally:conn.close()

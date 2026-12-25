"""RoundSnip 8. Local activity, candidate verification and story boundaries."""
from pathlib import Path
import math,json,re,bisect,time,os
import cv2
import numpy as np
import clipper,signals_hud as hud,intelligence
from studio_media import clip_marks,clip_length,Cancelled

MODES=["Original","Instant","Highlights","Story","Full round","Funny","Cinematic","Viral Shorts"]
IGNORE=("Lobby","Menu","Loading","Spectating","Replay","Scoreboard",*intelligence.BLOCK)
# Starter regions, normalized to the original picture. A region changing is
# evidence of activity only. Named results need a reference or a native event.
ZONES={
    "CS2":(.70,.04,.29,.23),"VALORANT":(.70,.08,.29,.17),"Apex Legends":(.65,.07,.34,.20),
    "Fortnite":(.01,.56,.34,.24),"Warzone":(.33,.37,.36,.33),"Call of Duty":(.02,.34,.32,.34),
    "Rainbow Six Siege":(.66,.09,.33,.18),"Overwatch 2":(.70,.04,.29,.20),
    "Marvel Rivals":(.68,.08,.31,.24),"The Finals":(.68,.05,.31,.20),"Rocket League":(.34,.02,.32,.36),
    "EA Sports FC":(.02,.02,.35,.19),"eFootball":(.01,.01,.33,.16),"Cricket 24":(.18,.83,.63,.16),
    "League of Legends":(.3,.06,.40,.18),"Dota 2":(.28,0,.44,.16),"Mobile Legends":(.30,.08,.40,.26),
    "Forza Horizon":(.29,.02,.42,.21),"Tekken 8":(.20,.25,.60,.45),
    "PUBG":(.27,.51,.46,.25),"GTA V / GTA RP":(.17,.24,.66,.57),"Minecraft":(.30,.78,.40,.20),
    "Clash Royale":(.11,.10,.78,.60),"F1":(.01,.06,.23,.35),"Brawl Stars":(.12,.02,.76,.22),
    "Free Fire":(.25,.12,.50,.28),"Free Fire MAX":(.25,.12,.50,.28),"COD Mobile":(.25,.32,.51,.39),
    "BGMI":(.25,.43,.5,.31),"PUBG Mobile":(.25,.43,.5,.31)}
LABELS={"GTA V / GTA RP":"Chase|Crash|Fight|Conversation|Reaction|Escape",
    "Minecraft":"Rare find|Escape|Boss|Death|Achievement","Cricket 24":"Wicket|Six|Four|Catch|Super Over",
    "VALORANT":"Headshot|Ace|Clutch|Sheriff|Operator|Vandal|Phantom|Defuse|Knife|Flick|Wallbang",
    "CS2":"Headshot|Ace|AWP|Defuse|Clutch|One tap|Spray transfer|Ninja defuse",
    "Call of Duty":"Kill streak|Trick shot|Finisher|Victory","Mobile Legends":"Team fight|Double kill|Objective steal|Victory",
    "Rocket League":"Goal|Save|Aerial|Assist|Overtime","Roblox":"Win|Funny|Reaction|Death","F1":"Overtake|Podium|Collision|Finish"}

def expand(register):
    register("Competitive","Counter-Strike 1.6|cs 1.6;Halo Infinite;Battlefield 2042;Battlefield 6;Battlefield 1;Team Fortress 2|tf2;Escape from Tarkov|eft;Destiny 2;Splitgate;Delta Force;Warframe;Paladins;Deadlock;FragPunk;Spectre Divide;Ready or Not;Hunt Showdown;DOOM Eternal;Titanfall 2;BattleBit Remastered")
    register("Battle royale","Fall Guys;Naraka Bladepoint;Super Animal Royale;Farlight 84;H1Z1")
    register("Sports","NBA 2K;Madden NFL;WWE 2K;EA Sports College Football;MLB The Show;PGA Tour;Riders Republic;Tony Hawk;Cricket 22;NHL 25")
    register("Racing","Forza Motorsport;Assetto Corsa Competizione|acc racing;Assetto Corsa;Gran Turismo 7|gt7;Need for Speed|nfs;Trackmania;Mario Kart;The Crew Motorfest;BeamNG Drive|beamng;DiRT Rally;iRacing;Wreckfest")
    register("Arena","Heroes of the Storm;Smite;Pokémon Unite|pokemon unite;StarCraft 2|sc2;Age of Empires IV|aoe4;World of Warcraft|wow classic;Teamfight Tactics|tft;Arena of Valor")
    register("Fighting","Super Smash Bros;Guilty Gear Strive;Dragon Ball FighterZ;Brawlhalla;MultiVersus")
    register("Adventure","Cyberpunk 2077;Terraria;Rust;ARK Survival;Valheim;Sea of Thieves;No Man's Sky;The Witcher 3;Baldur's Gate 3;God of War;Hades;Hollow Knight;Sekiro;Dark Souls;Ghost of Tsushima;Helldivers 2;Genshin Impact;Black Myth Wukong;Monster Hunter;Subnautica;Grand Theft Auto IV|gta 4;Red Dead Online;Satisfactory;Stardew Valley;Palworld;It Takes Two;Fortnite Creative")
    register("Horror","The Forest;Sons of the Forest;Alien Isolation;Silent Hill;Poppy Playtime;Amnesia;Devour;Content Warning;R.E.P.O.|repo horror")
    register("Mobile","Mobile Legends Adventure;Honor of Kings;Wild Rift;Real Cricket;Asphalt Legends;Asphalt 9;Standoff 2;Critical Ops;Arena Breakout;New State Mobile;Warzone Mobile;Clash Mini;CarX Street;Blood Strike")

def auto_game(title,frame,installed,catalog,norm,similarity,universal):
    text=norm(title)
    names=[(len(a),n) for n,(_,aliases) in catalog.items() for a in aliases if norm(a) in text]
    matches=[]
    for name,p in installed.items():
        if norm(name) in text:names.append((len(name),name))
        if frame is None:continue
        positive=[]
        reject=False
        for example in p["examples"]:
            if example["label"]!="Game HUD":continue
            v=similarity(frame,example)
            if v<example["threshold"]:
                crop=intelligence.content_box(frame)
                if crop is not None:v=max(v,similarity(crop,example)-.025)
            if v<example["threshold"]:continue
            if example["negative"]:reject=True
            else:positive.append(v)
        if positive and not reject:matches.append((max(positive),name))
    if matches:
        matches.sort(reverse=True)
        if len(matches)==1 or matches[0][0]-matches[1][0]>.035:return matches[0][1]
    return max(names)[1] if names else universal

def scale(x,floor):
    # Long streams can contain different maps and loudness levels. Compare local
    # peaks with the surrounding period, retaining a global stability floor.
    med=np.median(x)
    baseline=(x-med)/max(floor,np.percentile(x,95)-med)
    if len(x)<120:return np.clip(baseline,0,2)
    anchors=np.arange(0,len(x),30)
    stats=np.array([np.percentile(x[max(0,i-60):i+61],[50,95]) for i in anchors])
    t=np.arange(len(x))
    mid=np.interp(t,anchors,stats[:,0])
    high=np.interp(t,anchors,stats[:,1])
    return np.clip(.25*baseline+.75*(x-mid)/np.maximum(floor,high-mid),0,2)

def scan_frames(path,meta,p,stop,emit,eco,mode):
    import games,scout,cut13
    examples=p["examples"]
    segments=p.get("_segments",[])
    names={name:games.current(name) for _,name in segments}
    active=p
    idx=0
    fps=2 if eco or mode=="Fast" else 4
    w,h=(640,360) if examples or segments else (192,108)
    if meta["height"]>meta["width"]:w,h=h,w
    duration=meta["duration"]
    chunk=240 if duration>600 else max(1,math.ceil(duration))
    rows,descriptors,events,blocked=[],[],[],[]
    last={}
    prev=None
    audio_file=clipper.RUNTIME/"signals"/(hud.key(path,["levels2",0])+".json")
    shared=duration>600 and bool(meta["audio"]) and not audio_file.exists()
    combined=[]
    for start in range(0,math.ceil(duration),chunk):
        if stop and stop.is_set():raise Cancelled()
        length=min(chunk,duration-start)
        key=["pass13",p["roi"],examples,fps,start,length,segments,names]
        file=clipper.RUNTIME/"signals"/(hud.key(path,key)+".rsz")
        try:
            data=cut13.read_chunk(file)
            partial,signatures,hits,ignore=(data[k] for k in ("rows","d","hits","ignore"))
            prev=None
            emit("status",f"Reusing analysis   ·   {start//60}m to {math.ceil((start+length)/60)}m")
            emit("percent",int(75*(start+length)/duration))
        except (OSError,ValueError,KeyError,TypeError):
            partial,signatures,hits,ignore=[],[],[],[]
            args=(["-threads","2"] if eco else [])+(["-ss",str(start)] if start else [])+["-i",str(path)]
            if duration>600:args+=["-t",str(length)]
            args+=["-an","-vf",f"fps={fps}:start_time=0,scale={w}:{h}:flags=fast_bilinear,format=gray","-f","rawvideo"]
            source=hud.combine(path,meta,args,w*h,stop,segment=(start,length)) if shared else (hud.blocks(args,w*h,stop) if duration>600 else hud.combine(path,meta,args,w*h,stop))
            last_image=None
            last_pack=None
            last_matches={}
            for i,buf in enumerate(source):
                if len(buf)!=w*h:break
                t=start+i/fps
                if i%(fps*4)==0:emit("percent",int(75*t/duration))
                image=np.frombuffer(buf,np.uint8).reshape(h,w)
                while idx<len(segments) and t>=segments[idx][0]:
                    active=names[segments[idx][1]]
                    idx+=1
                if active["examples"]:
                    if active is not last_pack or last_image is None or not np.array_equal(last_image,image):
                        last_matches=games.matches(image,active["examples"])
                        last_pack,last_image=active,image
                    for label,sim in last_matches.items():
                        if label in IGNORE:ignore.append([t,label])
                        else:hits.append([t,label,round(sim,3)])
                small=image if (w,h)==(192,108) else cv2.resize(image,(192,108),interpolation=cv2.INTER_AREA)
                if prev is not None and signatures and np.array_equal(prev,small):
                    bits,_,contrast=signatures[-1]
                    signatures.append((bits,.5,contrast))
                    partial.append([0.,0.,0.])
                    continue
                change=cv2.absdiff(small,prev) if prev is not None else np.zeros_like(small)
                prev=small
                signatures.append(scout.descriptor(small,change))
                x,y,rw,rh=active["roi"]
                area=change[int(y*108):math.ceil((y+rh)*108),int(x*192):math.ceil((x+rw)*192)]
                zone=cv2.mean(area)[0]
                move=cv2.mean(change)[0]
                partial.append([round(move,2),round(max(0,zone-.65*move),2),round(cv2.countNonZero(cv2.compare(change,100,cv2.CMP_GT))/change.size,4)])
            if stop and stop.is_set():raise Cancelled()
            if not partial:raise ValueError("Could not read the video.")
            cut13.save_chunk(file,dict(rows=partial,d=signatures,hits=hits,ignore=ignore))
        for at,label,confidence in hits:
            if at-last.get(label,-5)>1.25:events.append([at,label,confidence])
            last[label]=at
        count=round(length*fps)
        if count and partial:
            rows.extend(partial[:count]+[partial[-1]]*max(0,count-len(partial)))
            descriptors.extend(signatures[:count]+[signatures[-1]]*max(0,count-len(signatures)))
        blocked.extend(ignore)
        if shared:
            try:
                batch=json.loads((clipper.RUNTIME/"signals"/(hud.key(path,["pcm9",start,length])+".json")).read_text())
                count=round(length*10)
                if len(batch)<count-12:shared=False
                else:combined.extend((batch+[0]*count)[:count])
            except (OSError,ValueError):shared=False
        if duration>600 and partial:
            signal=[v[0]+.5*v[1] for v in partial]
            if max(signal)>8:emit("candidates",[(str(path),p["name"],start+int(np.argmax(signal))/fps,"Early activity")])
    if shared and combined:hud.save(audio_file,combined)
    if not rows:raise ValueError("No decodable frames.")
    return dict(fps=fps,events=events,rows=rows,descriptors=descriptors,blocked=blocked)

def check_window(path,t,meta,p,stop,detail=False):
    import engine10
    import games
    start=round(max(0,t-1.25),2)
    cache=clipper.RUNTIME/"signals"/(hud.key(path,["verify10.1",detail,start,p["roi"],p["examples"]])+".json")
    try:return json.loads(cache.read_text())
    except (ValueError,OSError):pass
    w,h=(640,360) if meta["width"]>=meta["height"] else (360,640)
    if detail:
        w,h=(1280,720) if w>h else (720,1280)
    readings={}
    aux=[e for e in p["examples"] if engine10.context_only(e["label"])]
    args=["-ss",str(start),"-i",str(path),"-t","3","-an","-vf",f"fps=8,scale={w}:{h},format=gray","-f","rawvideo"]
    prev=None
    scores=[]
    labels={}
    focus=[]
    blank=0
    for i,block in enumerate(hud.blocks(args,w*h,stop)):
        if len(block)!=w*h:break
        frame=np.frombuffer(block,np.uint8).reshape(h,w)
        if aux:engine10.collect(frame,aux,readings)
        for tag,similarity in games.matches(frame,p["examples"]).items():
            labels[tag]=labels.get(tag,0)+1
        tiny=cv2.resize(frame,(160,90),interpolation=cv2.INTER_AREA)
        if cv2.meanStdDev(tiny)[1][0,0]<6:blank+=1
        if prev is not None:
            diff=cv2.absdiff(tiny,prev)
            x,y,rw,rh=p["roi"]
            zone=diff[int(y*90):math.ceil((y+rh)*90),int(x*160):math.ceil((x+rw)*160)]
            scores.append([cv2.mean(diff)[0],cv2.mean(zone)[0]])
            # Track the strongest changed area without chasing full-screen transitions.
            masses=cv2.resize(diff,(12,1),interpolation=cv2.INTER_AREA).astype(float)[0]
            masses=np.maximum(0,masses-masses.mean())
            focus.append(float(((masses@(np.arange(12)+.5))/12+14)/(masses.sum()+28)))
        prev=tiny
    if not scores:return {}
    motion,zone=np.array(scores).T
    result=dict(sustained=int((motion>3.5).sum()),zoned=int((zone>motion*1.35+2).sum()),blank=blank,
                static=bool((motion<1).mean()>.8),labels=labels,readings=readings,detail10=detail,
                track=[round(float(np.median(block)),3) for block in np.array_split(focus,min(5,len(focus)))])
    hud.save(cache,result)
    return result

def verify(path,meta,p,clips,data,stop,emit,mode="Balanced",eco=False):
    if not clips:return
    blocked=data.get("blocked",[])
    if blocked:
        at=[t for t,_ in blocked]
        for c in clips:
            k=bisect.bisect_left(at,c["peak"]-1)
            if k<len(at) and at[k]<=c["peak"]+1:c["excluded"]=blocked[k][1]
    limit=0 if mode=="Fast" or eco else (36 if mode=="Precision" else (min(24,5+int(meta["duration"]/900)) if mode=="Adaptive" else 5))
    if meta["duration"]<8 and mode!="Precision":limit=0
    chosen=sorted((c for c in clips if not c.get("excluded")),key=lambda c:(not c.get("template"),-c.get("rank",0)))[:limit]
    for i,c in enumerate(chosen):
        emit("status",f"Verifying detail   ·   {i+1} of {len(chosen)}")
        emit("percent",75+round(24*i/max(1,len(chosen))))
        source=p
        if p.get("_segments") and c.get("game")!=p["name"]:
            import games
            source=games.current(c["game"])
        try:check=check_window(path,c["peak"],meta,source,stop)
        except (OSError,RuntimeError,ValueError):
            if stop and stop.is_set():raise Cancelled()
            continue
        if not check:continue
        c["verified"]=check
        for name,n in check["labels"].items():
            if n<2:continue
            if name in IGNORE:c["excluded"]=name
            elif name!=c.get("event"):
                if not c.get("template"):c.update(event=name,template=True)
                elif name not in c.get("also",[]):c.setdefault("also",[]).append(name)
        if c.get("template") and check["labels"].get(c.get("event"),0)<2:
            c["verification_note"]="The named icon did not persist across two detail frames."
            c["uncertain9"]=True
        if check["blank"]>16 and not c.get("template"):c["excluded"]="Blank frames"
        if check["static"] and not c.get("template"):c["quiet_screen"]=True
        c["reason"]=c.get("reason","")+f" · {check['sustained']} active frame changes at 8 fps"
    emit("percent",100)

def evidence(c):
    # Evidence is an ordinal indicator, not a calibrated probability.
    check=c.get("verified",{})
    if c.get("excluded"):return 0
    if c.get("uncertain9"):return 41
    if clip_marks(c):return min(99,round(100*c.get("confidence",.83)))
    if c.get("template"):
        return 93 if check.get("labels",{}).get(c.get("event"),0)>=2 else 74
    if "peak" not in c:return None
    count=sum(c.get(k,0)>.65 for k in ("motion_strength","sound_strength","hud_strength"))
    value=18+count*14+(12 if check.get("sustained",0)>=5 else 0)+(8 if check.get("zoned",0)>=3 else 0)
    if c.get("reaction"):value+=6
    if c.get("quiet_screen"):value-=25
    return max(3,min(88,value))

def story(c,profile,length,dialogue,levels):
    mode=profile.get("cut_mode","Original")
    if mode in ("Original","Full round") or c.get("full_round") and mode=="Story":return
    marks=clip_marks(c) or ([c["peak"]] if "peak" in c else [])
    if not marks:return
    before,after={"Instant":(2.5,2.5),"Highlights":(5,4),"Story":(9,6),"Funny":(9,7),
                  "Cinematic":(7,5),"Viral Shorts":(3,3)}.get(mode,(5,4))
    if c.get("clutch") or c.get("opponents"):before+=3
    if c.get("reaction"):after+=2
    a=max(0,marks[0]-before)
    b=min(length,marks[-1]+after)
    if c.get("round"):
        a=max(a,c["start"])
        b=min(b,c["end"])
    if mode in ("Story","Funny","Cinematic"):
        if levels:
            delta=min(25,int(a*10))
            ia=int(a*10)
            before_audio=levels[ia-delta:ia+1]
            if len(before_audio):a=(ia-delta+int(np.argmin(before_audio)))/10
            ib=int(b*10)
            after_audio=levels[ib:ib+30]
            if after_audio:b=(ib+int(np.argmin(after_audio)))/10
        if dialogue:
            for t,_ in dialogue:
                if a-2<t<a:a=t
                if b<t<b+2:
                    b=t
                    break
        if mode=="Story":b=max(b,c["end"])
    if c.get("round"):a=max(a,c["start"]);b=min(b,c["end"])
    if b-a>.15:
        c["start"]=max(0,a)
        c["end"]=min(length,b)
        c["cuts"]=[pair for pair in c.get("cuts",[]) if a<pair[0]<pair[1]<b]

def qualify(c,profile):
    if (c.get("recovered12") or c.get("hold13")) and not c.get("reviewed"):return False
    if c.get("excluded") or c.get("duplicate") or c.get("uncertain9") and profile.get("strict9",True):return False
    if c.get("quiet_screen") and not c.get("reaction") and profile.get("quiet",True):return False
    if profile.get("cut_mode")=="Funny" and not (c.get("funny") or c.get("reaction") or c.get("laugh_candidate")):return False
    return (c.get("detection") is None or c["detection"]>=int(profile.get("evidence_floor","0").split()[0]))

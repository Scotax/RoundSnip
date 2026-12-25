"""Small, local HUD models and evidence checks. No remote inference."""
from collections import Counter
from functools import lru_cache
import numpy as np
import cv2
COUNTERS=("Kill counter","Score counter","Health value","Ammo value")
EXAMPLES=("My kill","Assist","Teammate kill","Enemy kill","Objective","Replay","Menu","Spectating","Headshot","Clutch","Flick","Map name","Mode name","Weapon name")
PREFIX={"Map ":"map10","Mode ":"mode10","Weapon ":"weapon10"}
PRIORITIES={
    "valorant":"Headshot|Clutch|Ace|Flick|Defuse|My kill",
    "counter-strike":"Headshot|Clutch|Defuse|Flick|My kill",
    "cs2":"Headshot|Clutch|Defuse|Flick|My kill",
    "apex":"Squad wipe|Shield break|Knockdown|My kill",
    "fortnite":"Victory Royale|Build fight|Victory|My kill",
    "bgmi":"Squad wipe|Knockdown|Chicken dinner|My kill",
    "pubg":"Squad wipe|Knockdown|Chicken dinner|My kill",
    "free fire":"Booyah|Headshot|My kill",
    "minecraft":"Rare discovery|Diamond|Achievement|Discovery",
    "gta":"Chase|Conversation|Stunt|Escape|Police pursuit|Heist|Near miss|Mission complete|Wanted level",
    "rocket league":"Goal|Save|Overtime",
}
BY_GROUP={"Sports":"Goal|Penalty|Save|Last minute goal","Horror":"Jumpscare|Scream|Escape",
          "Racing":"Close finish|Overtake|Lap record|Crash","Arena":"Objective steal|Team fight",
          "Competitive":"Headshot|Defuse|Clutch","Adventure":"Achievement|Rare discovery|Chase",
          "Fighting":"Combo|KO|Perfect","Battle royale":"Knockdown|Squad wipe|Victory",
          "Mobile":"MVP|Rank up|Victory"}
def priority(game,group):
    return next((v for k,v in PRIORITIES.items() if k in game.lower()),BY_GROUP.get(group,"Highlight|Result|Win")).split("|")

def context_only(label):
    return label in COUNTERS or label.startswith(tuple(PREFIX))

def normalize(tile):
    x,y,w,h=cv2.boundingRect(tile)
    return cv2.resize(tile[y:y+h,x:x+w],(16,26),interpolation=cv2.INTER_AREA).astype(np.float32)/255

@lru_cache(maxsize=1)
def digits():
    bank=[]
    for k in range(10):
        rows=[]
        for font in (cv2.FONT_HERSHEY_SIMPLEX,cv2.FONT_HERSHEY_DUPLEX,cv2.FONT_HERSHEY_PLAIN):
            for n in (1,2,3):
                glyph=np.zeros((60,60),np.uint8)
                cv2.putText(glyph,str(k),(5,47),font,2 if font==cv2.FONT_HERSHEY_PLAIN else 1.35,255,n)
                rows.append(normalize(glyph))
        bank.append(rows)
    return np.asarray(bank)

def number(tile):
    """Read tightly boxed contrasting digits. Ambiguous results are unknown."""
    if min(tile.shape)<6 or tile.std()<16:return None
    _,mask=cv2.threshold(tile,0,255,cv2.THRESH_BINARY|cv2.THRESH_OTSU)
    if np.mean(mask)>127:mask=255-mask
    contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    boxes=sorted((x,y,w,h) for x,y,w,h in map(cv2.boundingRect,contours)
                  if h>=max(6,mask.shape[0]*.42) and w>=2)
    if not 1<=len(boxes)<=3:return None
    result=""
    for x,y,w,h in boxes:
        if w>h*1.08:return None
        if w/h<.32:
            result+="1"
            continue
        sample=normalize(mask[y:y+h,x:x+w])
        errors=np.abs(digits()-sample).mean(axis=(2,3)).min(axis=1)
        top,other=np.argsort(errors)[:2]
        if errors[top]>.225 or errors[other]-errors[top]<.022:return None
        result+=str(top)
    return int(result)

def region(image,box):
    h,w=image.shape[:2]
    x,y,a,b=box
    return image[round(y*h):round((y+b)*h),round(x*w):round((x+a)*w)]

def collect(frame,examples,stats):
    import games
    for e in examples:
        name=e["label"]
        if e.get("negative"):continue
        if name in COUNTERS:
            stats.setdefault(name,[]).append(number(region(frame,e["box"])))
        elif name.startswith(tuple(PREFIX)) and games.similarity(frame,e)>=e["threshold"]:
            stats[name]=stats.get(name,0)+1

def stable(values):
    best=Counter(v for v in values if v is not None).most_common(1)
    return best[0][0] if best and best[0][1]>=max(2,len(values)*.5) else None

def movement(rows):
    k=len(rows)//3
    if k<2:return None
    a,b=stable(rows[:k]),stable(rows[-k:])
    if a is None or b is None:return None
    return [a,b]

def occluded(a,b):
    if not b:return False
    x,y,w,h=a
    u,v,p,q=b
    return max(0,min(x+w,u+p)-max(x,u))*max(0,min(y+h,v+q)-max(y,v))>.24*w*h

def interpret(c,pack,check,camera=None):
    labels={name for name,n in check.get("labels",{}).items() if n>=2}
    stats=check.get("readings",{})
    bonus=0
    notes=[]
    excluded=labels.intersection(("Spectating","Replay","Menu","Ad break","Watching video","Loading","Scoreboard"))
    if excluded:
        c["excluded"]=sorted(excluded)[0]
        c["confirmed10"]=False
        return
    for prefix,key in PREFIX.items():
        names={k[len(prefix):] for k,n in stats.items() if k.startswith(prefix) and n>=3}
        if len(names)==1 and "name" not in names:
            c[key]=next(iter(names));notes.append(c[key])
    for name in COUNTERS:
        values=movement(stats.get(name,[]))
        if not values:continue
        box=next((e["box"] for e in pack.get("examples",[]) if e["label"]==name),None)
        if box and occluded(box,camera):
            notes.append("Camera overlaps "+name.lower());continue
        c.setdefault("counters10",{})[name]=values
        a,b=values
        if name=="Kill counter" and 0<b-a<=5:
            c["gain10"]=b-a;bonus+=6;notes.append(f"Kill counter {a} → {b}")
        if name=="Score counter" and 0<b-a<=10:
            c["objective10"]=True;bonus+=7;notes.append("Score change")
        if name=="Health value" and 0<b<=25 and b<a<=200:
            c["tension10"]=True;bonus+=5;notes.append("Low health")
        if name=="Ammo value" and 0<=b<a<=150:
            c["firing10"]=True;notes.append("Ammo spent")
    personal=bool(c.get("marks") and c.get("game") in ("VALORANT","Apex Legends") and c.get("confidence",.83)>=.75)
    other=labels.intersection(("Teammate kill","Ally kill","Enemy kill","Assist"))
    if other:
        c["attribution10"]=sorted(other)[0]
        if personal or "My kill" in labels or c.get("gain10"):
            c["uncertain9"]=True;notes.append("Check kill ownership")
        else:bonus-=8
    if "Objective" in labels:c["objective10"]=True
    if "My kill" in labels and c.get("gain10"):personal=True
    if c.get("gain10") and personal and len(c.get("marks",[]))>c["gain10"]:
        c["uncertain9"]=True;notes.append("Counter conflict")
    if personal and not (other or c.get("uncertain9") or c.get("excluded")):
        c["confirmed10"]=True
        if "Clutch" in labels:c["clutch"]=True
        if "Headshot" in labels:c["heads"]=max(c.get("heads",0),1)
    special=labels.intersection(priority(c.get("game",""),pack.get("group")))
    if special:
        bonus+=min(10,5*len(special));notes.append(" + ".join(sorted(special)))
    if c.get("firing10") and c.get("motion_strength",0)>.75:
        c["aggressive10"]=True;bonus+=3
    if c.get("uncertain9"):bonus=min(0,bonus)-12
    c.update(bonus10=bonus,signals10=notes)

def align(c,mic,game,duration):
    at=(c.get("marks") or [c.get("peak",c["start"])])[-1]
    k=int(at*10)
    local=np.asarray(mic[k:k+45],float)
    if local.size<5:return
    baseline=max(350,float(np.median(mic[max(0,k-60):k] or [0]))*2.2)
    active=local>baseline
    if game is not None:
        other=np.asarray(game[k:k+45],float)
        if other.size==local.size and local.std()>0 and other.std()>0 and np.corrcoef(local,other)[0,1]>.9:
            c["cue"]="Shared game audio"
            if not c.get("speech"):
                c.pop("reaction",None);c.pop("laugh_candidate",None)
            return
    sustained=np.where(np.convolve(active.astype(int),[1,1,1],"valid")>=2)[0]
    if len(sustained)>=3:
        c["delay10"]=round(float(sustained[0])/10,1)
        c["reaction"]=True
        c["cue"]=("Repeated bursts" if c.get("laugh_candidate") else "Delayed reaction" if c["delay10"]>=1 else "Quick reaction")
        if not (c.get("cuts") or c.get("round") or c.get("full_round")):
            limit=min(duration,c.get("segment",(0,duration))[1])
            c["end"]=max(c["end"],min(limit,at+float(sustained[-1])/10+.9))

def inspect(r,clips,stop,emit):
    import games,precision
    from studio_media import Cancelled
    profile=r.profile
    if not profile.get("verify10",True):return
    mode=profile.get("precision","Adaptive")
    limit=0 if profile.get("speed")=="Performance" or mode=="Fast" else 36 if mode=="Precision" else 10
    packs={}
    attempts=0
    for c in sorted(clips,key=lambda x:x.get("rank",0),reverse=True):
        if stop.is_set():raise Cancelled()
        game=c.get("game") or profile.get("game","Universal")
        c["game"]=game
        if game not in packs:packs[game]=games.current(game)
        pack=packs[game]
        check=c.get("verified",{})
        examples=pack.get("examples",[])
        # Revisit high-scoring gaps even without a trained icon. A neutral
        # motion check cannot establish the event type or the player's identity.
        revisit=not check and (c.get("uncertain9") or c.get("recovered12")) and profile.get("repair12")
        if (examples or revisit) and attempts<limit and not c.get("excluded"):
            at=(c.get("marks") or [c.get("peak",c["start"])])[-1]
            retry=bool(examples and c.get("uncertain9") or any(e["label"] in COUNTERS and not movement(check.get("readings",{}).get(e["label"],[])) for e in examples))
            if not check or retry:
                attempts+=1
                emit("status",f"Checking HUD evidence   ·   {attempts} / {limit}")
                try:
                    new=precision.check_window(r.path,at,r.meta,pack,stop,detail=retry)
                    if new:
                        check=c["verified"]=new
                        if revisit and not examples and (new.get("blank",0)>=16 or new.get("static")):
                            c.update(uncertain9=True,quiet_screen=True,checked=False,verification_note="Second look found very little visible activity")
                        if retry and check["labels"].get(c.get("event"),0)>=3 and c.get("verification_note","").startswith("The named icon"):
                            c.pop("uncertain9",None);c.pop("verification_note",None)
                except (OSError,ValueError,RuntimeError):
                    if stop.is_set():raise Cancelled()
        camera=next((e["box"] for e in examples if e["label"]=="Camera area" and not e.get("negative")),getattr(r,"detected_camera",None))
        interpret(c,pack,check,camera)

def vector(c):
    checks=c.get("verified",{})
    def strength(k):return round(min(1,max(0,float(c.get(k,0) or 0)/2)),3)
    return [*(strength(k) for k in ("motion_strength","sound_strength","hud_strength")),min(1,len(c.get("marks",[]))/4),
            round(min(1,checks.get("sustained",0)/20),3),round(min(1,checks.get("zoned",0)/10),3),
            *(int(bool(c.get(k))) for k in ("template","reaction","objective10","tension10","firing10","face_change"))]

def train(entries):
    groups={}
    for row in entries.values():
        v=row.get("vector10")
        rating=row.get("verdict")
        if rating not in ("Excellent","Good","Wrong detection","Boring"):continue
        if not isinstance(v,list) or len(v)!=12 or not all(isinstance(x,(int,float)) and 0<=x<=1 for x in v):continue
        groups.setdefault(row["game"],[]).append([*v,1 if rating in ("Excellent","Good") else -1])
    return {g:np.asarray(rows[-600:],dtype=np.float32) for g,rows in groups.items() if len(rows)>=5}

def predict(c,models):
    data=models.get(c.get("game"))
    if data is None:return 0
    distance=np.square(data[:,:-1]-np.asarray(vector(c))).sum(axis=1)
    ids=np.argsort(distance)[:7]
    ids=ids[distance[ids]<1.25]
    if len(ids)<3:return 0
    weights=1/(.15+distance[ids])
    return round(8*float(weights@data[ids,-1])/float(weights.sum()+2))

"""Local cut library. One independently replaceable record per video, no cloud sync."""
from pathlib import Path
from datetime import datetime,timedelta
import hashlib,json,threading,os,re,time,zlib,copy
import clipper,local12
from studio_media import Cancelled
lock=threading.RLock()
def folder():
    return clipper.RUNTIME/"library12"

def key(path):
    return hashlib.sha256(os.path.normcase(str(Path(path).resolve())).encode()).hexdigest()

def file(path):
    return folder()/(key(path)+".rsidx")

def is_local(path):
    s=str(path)
    return bool(s) and not s.startswith(("\\\\","//")) and "://" not in s and not re.match(r"^[A-Za-z]{2,}:",s)

def signature(path):
    s=Path(path).stat()
    return [s.st_size,s.st_mtime_ns]

def read(f):
    if f.stat().st_size>12_000_000:raise ValueError("Index too large")
    d=zlib.decompressobj()
    raw=d.decompress(f.read_bytes(),32_000_000)
    if not d.eof:raise ValueError("Incomplete index")
    r=json.loads(raw)
    if (not isinstance(r,dict) or r.get("schema")!=12 or not isinstance(r.get("path"),str)
        or not is_local(r["path"]) or file(r["path"]).name!=f.name or not isinstance(r.get("clips"),list)):raise ValueError("Invalid recording")
    return r

def write(r):
    f=file(r["path"]);f.parent.mkdir(exist_ok=True,parents=True)
    data=json.dumps(r,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()
    if len(data)>32_000_000:raise ValueError("Recording index too large.")
    temp=f.with_suffix(".part")
    try:
        temp.write_bytes(zlib.compress(data,2))
        os.replace(temp,f)
    finally:temp.unlink(missing_ok=True)

def iter_records():
    for f in folder().glob("*.rsidx"):
        try:yield read(f)
        except (OSError,ValueError,zlib.error,RecursionError,TypeError):continue

def record(path,meta,clips,include_words=False):
    path=Path(path)
    if not is_local(path):return
    with lock:
        path=path.resolve()
        items=[]
        for c in clips:
            a={k:v for k,v in c.items() if k not in ("speech","_copy10","layers","actual","camera","doc","data")}
            if include_words and c.get("speech"):a["speech"]=str(c["speech"])[:600]
            items.append(a)
        row=dict(schema=12,path=str(path),source=signature(path),date=path.stat().st_mtime,indexed=int(time.time()),
                 width=meta["width"],height=meta["height"],duration=meta["duration"],clips=items)
        try:old=read(file(path))
        except (OSError,ValueError,zlib.error,RecursionError,TypeError):old={}
        if old.get("source")==row["source"]:
            if "reference13" in old:row["reference13"]=old["reference13"]
            # Match previously saved edits in nearby time buckets.
            by_game={}
            for prev in old["clips"]:
                by_game.setdefault((prev.get("game"),int(center(prev))),[]).append(prev)
            for c in items:
                t=center(c)
                choices=(v for i in (int(t),int(t)-1,int(t)+1) for v in by_game.get((c.get("game"),i),()) if abs(center(v)-t)<.4)
                prev=min(choices,key=lambda v:abs(center(v)-t),default={})
                for k in ("exports12","feedback","reviewed","favorite"):
                    if k in prev:c.setdefault(k,prev[k])
        write(row)

def center(c):
    return float(c.get("peak",(c.get("marks") or [c.get("start",0)])[-1]))
def update(path,c,fields):
    with lock:
        try:
            row=read(file(path))
            if row["source"]!=signature(path):return
            target=min(row["clips"],key=lambda x:abs(center(x)-center(c)))
            if abs(center(target)-center(c))>.6:return
            if "export" in fields:
                target["exports12"]=list(dict.fromkeys([*target.get("exports12",[]),str(fields["export"])]))[-24:]
            else:target.update(fields)
            write(row)
        except (OSError,ValueError,zlib.error,TypeError,RecursionError):return

def upload_log(path):
    import batch
    with lock:
        f=folder()/"published.json"
        log=published()
        try:
            log[key(path)]=signature(path)
            batch.atomic(f,dict(list(log.items())[-20000:]))
        except OSError:pass

def published():
    try:
        data=json.loads((folder()/"published.json").read_text(encoding="utf8"))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):return {}

def uploaded(c,log):
    for p in c.get("exports12",[]):
        if not isinstance(p,str) or not is_local(p):continue
        try:
            if key(p) in log and (not Path(p).is_file() or log[key(p)]==signature(p)):return True
        except OSError:continue
    return False

def search(query,group="All",game="",threshold=0,now=None):
    """Free-text terms, HP, result, time and upload filters over compact indexes."""
    import games
    now=now or datetime.now()
    q=query.casefold()
    if not game and re.search(r"\b(gta ?6|gta ?vi|grand theft auto (vi|6))\b",q):
        game="GTA VI";q=re.sub(r"\b(gta ?6|gta ?vi|grand theft auto (vi|6))\b","",q)
    hp=re.search(r"(?:below|under|less than|<)\s*(\d+)\s*(?:hp|health)",q)
    if hp:q=q.replace(hp[0],"")
    unseen=bool(re.search(r"not uploaded|haven.t uploaded|unpublished|unposted",q))
    q=re.sub(r"not uploaded|haven.t uploaded|unpublished|unposted","",q)
    log=published()
    last="last month" in q
    previous=(now.replace(day=1)-timedelta(days=1)).strftime("%Y-%m")
    week="last week" in q or "last 7 days" in q
    q=re.sub(r"last month|last week|last 7 days","",q)
    recent=re.search(r"last\s+(\d+|seven)\s+recordings",q)
    if recent:q=q.replace(recent[0],"")
    skip=set("find show me all the my from with where best top i have had which that video videos recording recordings a of on in only clips clip highlight highlights moments and or any every was less than player survived hp health".split())
    words=[w.rstrip("s") if len(w)>4 and w.endswith("s") else w for w in re.findall(r"\w+",q) if w not in skip]
    rows=[]
    records=iter_records()
    if recent:
        import heapq
        records=heapq.nlargest(min(100,int(recent[1].replace("seven","7"))),records,key=lambda r:r["date"])
    for row in records:
        date=datetime.fromtimestamp(row["date"])
        if last and date.strftime("%Y-%m")!=previous or week and date<now-timedelta(days=7):continue
        for i,c in enumerate(row["clips"]):
            if game and game!=c.get("game") or (c.get("detection") or 0)<threshold:continue
            cat=local12.review_band(c)
            if group=="Favorites":
                if not c.get("favorite"):continue
            elif group=="Unpublished":
                if uploaded(c,log):continue
            elif group!="All" and group!=cat:continue
            if unseen and uploaded(c,log):continue
            if hp and not 0<c.get("counters10",{}).get("Health value",[None,1000])[-1]<int(hp[1]):continue
            text=" ".join(str(c.get(k,"")) for k in ("event","game","speech","cue","map10","mode10","weapon10","also","labels12","feedback","emotion12"))
            if c.get("heads"):text+=" headshot"
            if c.get("laugh_candidate") or c.get("funny"):text+=" funny"
            if c.get("clutch"):text+=" clutch"
            if c.get("reaction"):text+=" reaction"
            if c.get("ace"):text+=" ace"
            if c.get("marks"):text+=" kill"
            hay=(text+" "+Path(row["path"]).stem).casefold()
            if any(w not in hay for w in words):continue
            rows.append((row,c))
    return sorted(rows,key=lambda x:(x[1].get("favorite",False),x[1].get("score",0),x[0]["width"]*x[0]["height"],x[0]["date"]),reverse=True)

def best(rows,count,allow_review=False):
    import scout
    chosen=[]
    # Prefer the sharper source of an otherwise equivalent highlight.
    def priority(row):
        r,c=row
        return (bool(c.get("favorite")),int(scout.rank(c)//5),r.get("width",0)*r.get("height",0),scout.rank(c))
    for r,c in sorted(rows,key=priority,reverse=True):
        if local12.review_band(c)=="Rejected" or c.get("feedback") in ("Boring","Wrong detection","Duplicate"):continue
        if not allow_review and not c.get("reviewed") and (c.get("uncertain9") or c.get("recovered12") or c.get("hold13")):continue
        if any(scout.duplicate(c,b,r["path"]==a["path"]) for a,b in chosen):continue
        chosen.append((r,c))
        if len(chosen)>=count:break
    return chosen

def recipe(rows,request,limit):
    """Constrain local prompts to an explicit set of editing options."""
    import director,games
    from types import SimpleNamespace
    prompt=director.parse(request)
    if prompt["wants_youtube"]:raise ValueError("This workspace is offline. You can prepare local clips here and open YouTube separately.")
    if not prompt["valid"]:raise ValueError("Try ‘Top 3 vertical clips with slow motion’ or ‘Best 5 GTA VI clips’")
    groups={}
    for r,c in rows:
        if local12.review_band(c)=="Rejected" or c.get("feedback")=="Boring":continue
        if c.get("game")!=prompt["game"] and prompt["game"]!=games.UNIVERSAL:continue
        groups.setdefault(r["path"],SimpleNamespace(row=r,path=r["path"],profile={},clips=[])).clips.append(c)
    prompt["count"]=prompt["count"] or limit
    allowed={"slow","zoom","duck","counter","animated","captions","fade","montage","dynamic","thumb","story",
             "denoise","duration9","smooth","smartframe","format","grade","cut_mode","language","variety"}
    effects={k:v for k,v in prompt["settings"].items() if k in allowed}
    choices=director.plan(list(groups.values()),prompt,dict(effects,strict9=True))
    return [(r.row,c) for r,c in choices],effects

def check(row):
    p=Path(row["path"])
    if not is_local(p) or not p.is_file() or signature(p)!=row["source"]:
        raise ValueError("Source missing or changed. Re-index "+p.name)
    return p

def scan(files,options,emit,stop):
    import roundsnip
    opts=dict(options,repair12=options.get("repair12",True),adapt=True,sequence12=True,local12=True)
    errors=[]
    total=0
    def receive(k,v):
        nonlocal total
        if k=="clips":
            r,doc,clips=v
            record(r.path,r.meta,clips,opts.get("words12",False))
            total+=len(clips)
        elif k in ("warning","failed"):errors.append(str(v)[-145:])
        elif k in ("status","percent"):emit(k,v)
    for i,path in enumerate(files):
        if stop.is_set():raise Cancelled()
        if not is_local(path):raise ValueError("AI Studio accepts local recordings.")
        emit("status",f"Indexing {i+1} of {len(files)}")
        roundsnip.inspect_files([Path(path)],receive,stop,profile=opts)
    return total,errors

def export(rows,folder,profile,emit,stop):
    import editing,studio_media as m,topics10,edit12
    folder=Path(folder)
    if not is_local(folder):raise ValueError("Select a local export folder.")
    folder.mkdir(parents=True,exist_ok=True)
    outputs=[];primary=[]
    for i,(row,c) in enumerate(rows):
        if stop.is_set():raise Cancelled()
        path=check(row)
        meta=m.probe(path)
        layout=m.Layout()
        layout.feed_w=0
        opts=dict(profile,game=c.get("game","Gameplay"),copy10=True)
        if opts.get("studioStyle12"):opts.update(edit12.PRESETS.get(opts["studioStyle12"],{}))
        opts.update(profile.get("prompt12",{}))
        __import__("creator13").options(opts)
        emit("status",f"Rendering {i+1} of {len(rows)}   ·   {path.name}")
        variants=[opts]
        if opts.get("split12"):variants.append(dict(opts,format="Original landscape"))
        if opts.get("lengths12"):variants.extend(dict(opts,duration9=f"{n} s") for n in (15,30,45,60) if c["end"]-c["start"]>n)
        for j,cfg in enumerate(variants):
            cut=copy.deepcopy(c)
            out,_=editing.deliver(path,meta,layout,cut,folder,cfg,lambda f:emit("percent",round(100*(i+(j+f)/len(variants))/len(rows))),stop)
            if not j:primary.append(out)
            if out not in outputs:outputs.append(out)
            update(path,c,dict(export=out))
    if len(primary)>1 and profile.get("montage"):
        out=editing.montage(primary,folder,stop,profile=profile.copy())
        outputs.append(out)
    return outputs

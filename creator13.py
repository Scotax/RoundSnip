"""Small local export controls and YouTube draft checks."""
import re,os,uuid,hashlib,json
from pathlib import Path

CAPTIONS=("Editor settings","Off","Subtitle file","Animated + file")
def options(profile):
    mode=profile.get("caption13",CAPTIONS[0])
    if mode in CAPTIONS[1:]:
        profile.update(captions=mode!="Off",animated=mode=="Animated + file")
        if mode=="Off":profile.update(mute_cues=False,censor="",terms12="",caption_clean12=False)
    return profile

def timed_lines(path,limit):
    if limit not in ("3","5","7") or not path.is_file():return
    limit=int(limit)
    data=path.read_text(encoding="utf-8-sig",errors="replace")
    timing=re.compile(r"(\d{2,}):(\d\d):(\d\d)[,.](\d{3})")
    def ms(value):
        h,m,s,part=map(int,value)
        return (((h*60+m)*60)+s)*1000+part
    def stamp(n):
        return f"{n//3600000:02d}:{n//60000%60:02d}:{n//1000%60:02d},{n%1000:03d}"
    cues=[]
    for block in re.split(r"\n\s*\n",data.strip()):
        lines=block.splitlines()
        if not lines:continue
        if lines[0].strip().isdigit():lines=lines[1:]
        if len(lines)<2 or "-->" not in lines[0]:return
        times=timing.findall(lines[0])
        if len(times)!=2:return
        a,b=map(ms,times)
        words=" ".join(lines[1:]).split()
        if b<=a or not words:return
        # Retain the cue boundaries and cap the number of fast flashes.
        n=min((len(words)+limit-1)//limit,max(1,(b-a)//560))
        for i in range(n):
            lo,hi=(a+(b-a)*j//n for j in (i,i+1))
            phrase=" ".join(words[i*len(words)//n:(i+1)*len(words)//n])
            cues.append(f"{len(cues)+1}\n{stamp(lo)} --> {stamp(hi)}\n{phrase}\n")
    if not cues:return
    part=path.with_name(uuid.uuid4().hex+".tmp")
    try:
        part.write_text("\n".join(cues),encoding="utf8")
        os.replace(part,path)
    finally:part.unlink(missing_ok=True)

def voice(fx,profile):
    source=profile.get("voice13","Editor mix")
    if source in ("Second track","Third track"):
        fx["voice13"]=1 if source=="Second track" else 2
        fx["duck"]=True
    if profile.get("clear13"):fx["clear13"]=True
    if profile.get("words13") in ("3","5","7") and (profile.get("captions") or profile.get("animated")):
        fx["short_cues13"]=profile["words13"]

def balance(stages,src,clocks,fx,count):
    track=fx["voice13"]
    if not 0<track<count:raise ValueError("The recording lacks the selected voice track. Choose Editor mix.")
    stages.append(f"[{src}:a:1]{clocks[src][1]}[talk13]" if track==1 else f"[{src}:a:2]{clocks[src][1]}[talk13]")
    stages.append("[talk13]asplit[voice13][key13]")
    stages.append(f"[{src}:a:0]{clocks[src][1]}[game13]")
    stages.append("[game13][key13]sidechaincompress=threshold=0.035:ratio=5:attack=18:release=350[quiet13]")
    stages.append("[quiet13][voice13]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.97:level=false:latency=1[outa]")

def warnings(job):
    title=job.get("title","")
    body=title+" "+job.get("description","")
    notes=[]
    if re.search(r"(?:[A-Za-z]:[\\/]|\\\\[^\\]+\\|file://|/Users/|/home/)",body,re.I):notes.append("Possible local file path in the post")
    if re.search(r"\{(?:title|topic|game|description|event)\}",body,re.I):notes.append("Unfilled template field")
    if re.search(r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b",body,re.I):notes.append("Email address in the post")
    if re.search(r"([!?])\1{2,}",title) or len(title)>90:notes.append("Review title length or emphasis")
    if re.search(r"\b(?:ace|1v[2-5]|headshot|clutch|world record)\b",title,re.I):
        event=str(job.get("event","")).lower()
        if any(k.lower() not in event for k in re.findall(r"\b(?:ace|1v[2-5]|headshot|clutch|world record)\b",title,re.I)):
            notes.append("Check the title against the detected event")
    return notes

def approval(job):
    # Store only a digest of approved fields beside an interrupted transfer.
    fields={k:job.get(k) for k in ("channel","title","description","tags","privacy","publish","audience","synthetic","notify12","playlist","cover_stamp")}
    return hashlib.sha256(json.dumps(fields,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def report(job):
    t=job.get("title","")
    length=len(job.get("description","").encode())
    notes=warnings(job)
    return f"Title {len(t)}/100 characters   ·   Description {length}/5000 bytes\n"+"\n".join(notes)

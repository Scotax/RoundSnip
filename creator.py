"""Deterministic local editing recipes. No clip or transcript leaves this PC."""
import re
import tempfile
from pathlib import Path
from copy import deepcopy
import acceleration
from studio_media import (FF,ROOT,encode,probe,clip_marks,clip_length,elapsed_at,clip_spans)

STYLES={
    "Viral Gaming Shorts":dict(zoom=True,animated=True,captions=True,story=True,smooth=True,level10=True),
    "Funny Meme Edit":dict(dynamic=True,sfx10=True,zoom=True,smooth=True,fade=True),
    "Cinematic Highlights":dict(smooth=True,slow=True,story=True,fade=True,level10=True),
    "Minimal Clean Edit":dict(denoise=True,level10=True),
    "High-Energy Montage":dict(montage=True,beat=True,zoom=True,smooth=True,fade=True,sfx10=True),
    "Storytelling Mode":dict(story=True,slow=True,dynamic=True,duck=True,fade=True,level10=True),
    "Clean":{},
    "Cinematic Gaming":dict(smooth=True,slow=True,fade=True,story=True),
    "Professional Esports":dict(counter=True,duck=True,zoom=True,smooth=True),
    "Streamer Reactions":dict(dynamic=True,denoise=True,duck=True),
    "Clean Gameplay":dict(denoise=True),
    "Fast-Paced Montage":dict(montage=True,beat=True,zoom=True,smooth=True,fade=True),
    "Competition":dict(zoom=True,counter=True,duck=True),
    "Story":dict(zoom=True,counter=True,story=True,slow=True,dynamic=True,duck=True),
    "Reaction":dict(dynamic=True,duck=True,zoom=True),
    "Cinema":dict(zoom=True,slow=True,fade=True,story=True),
    "Commentary":dict(duck=True,animated=True,captions=True),
    "Viral Shorts":dict(zoom=True,smooth=True,animated=True,captions=True,story=True),
    "Funny Moments":dict(dynamic=True,zoom=True,smooth=True,fade=True),
    "Stream Highlights":dict(duck=True,dynamic=True,denoise=True),
    "Beat Montage":dict(montage=True,continuous=True,beat=True,fade=True,slow=True),
}
STYLES.update(__import__("edit12").PRESETS)
STYLING=set().union(*(s.keys() for s in STYLES.values()))

def story_cut(clip,profile):
    c=deepcopy(clip)
    if profile.get("duration9") in ("15 s","30 s","45 s","60 s","90 s"):
        limit=int(profile["duration9"].split()[0])
        if c["end"]-c["start"]>limit:
            focus=(clip_marks(c) or [c.get("peak",c["start"]+limit*.6)])[-1]
            c["start"]=max(c["start"],min(c["end"]-limit,focus-limit*.6))
            c["end"]=c["start"]+limit
            c["cuts"]=[(a,b) for a,b in c.get("cuts",[]) if c["start"]<a<b<c["end"]]
    marks=clip_marks(c)
    if not profile.get("story") or not marks:return c
    # Respect existing trims and cuts and retain the round result.
    c["start"]=max(c["start"],marks[0]-profile.get("lead",5))
    if not c.get("full_round"):c["end"]=min(c["end"],max(marks[-1]+profile.get("tail",4),c.get("reaction_end",0)+.5))
    cuts=list(c.get("cuts",[]))
    for a,b in zip(marks,marks[1:]):
        if b-a>10:cuts.append((a+2.4,b-3.4))
    if c["end"]-marks[-1]>12:cuts.append((marks[-1]+3,c["end"]-4))
    merged=[]
    for a,b in sorted(cuts):
        if not c["start"]<a<b<c["end"]:continue
        if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else:merged.append((a,b))
    c["cuts"]=merged
    return c

def clean(text):
    # Only these characters enter drawtext. No filter syntax or expansion.
    return re.sub(r"[^\w .@-]","",str(text),flags=re.UNICODE).strip()[:36]

def effects(c,p,wide):
    fx={"eco":True} if p.get("speed")=="Performance" else {}
    if wide:return fx
    for k in ("counter","duck","dynamic","blur"):
        if p.get(k):fx[k]=True
    name=p.get("brand","").replace("{game}",c.get("game") or p.get("game","Gameplay"))
    if clean(name):fx["brand"]=clean(name)
    if p.get("story"):
        n=len(clip_marks(c))
        fx["title"]=("1 vs "+str(c["opponents"])+" estimate" if c.get("opponents") else
                     "ACE" if c.get("ace") else f"{n} eliminations" if n>1 else "Match highlight")
        if c.get("round"):fx["title"]="R"+str(int(c["round"]))+"  -  "+fx["title"]
    return fx

def overlays(stages,fx,spans,marks,layout,meta):
    height=fx.get("height",1920)
    def add(expr):stages.append("[v]"+expr+"[v]")
    def label(text,x,y,size,when="1",color="white"):
        add(f"drawtext=font=Arial:expansion=none:text='{clean(text)}':fontsize={size}:"
            f"fontcolor={color}:borderw=3:bordercolor=black@0.9:x='{x}':y='{y}':enable='{when}'")
    def elapsed(t):
        at=sum(max(0,min(t,b)-a) for a,b in spans)
        if fx.get("slow") and marks:
            last=sum(max(0,min(marks[-1],b)-a) for a,b in spans)
            at+=.5*max(0,min(at,last+.7)-max(0,last-.55))
        return at
    g=layout.geometry(meta,height)
    if fx.get("blur"):
        x,y,w,h=g["inset"]
        if w>10 and h>10:
            stages += ["[v]split[original][section]",
                       f"[section]crop={w}:{h}:{x}:{y+g['gy']},boxblur=4:2[hidden]",
                       f"[original][hidden]overlay={x}:{y+g['gy']}[v]"]
    if marks and fx.get("dynamic") and g["panel"]:
        t=elapsed(marks[-1])+.18
        h=g["panel"]
        stages+=["[v]split[reaction][basepanel]",
                 f"[reaction]crop=1080:{h}:0:{g['cy']},scale=1332:{2*round(h*.617)},crop=1080:{h}[closeup]",
                 f"[basepanel][closeup]overlay=0:{g['cy']}:enable='between(t,{t:.4f},{t+2.2:.4f})'[v]"]
    if fx.get("title"):
        label(fx["title"],"(w-tw)/2",int(height*.39),62,"lt(t,1.55)")
    if fx.get("counter"):
        for i,t in enumerate(marks):
            a=elapsed(t)
            b=min(a+2,elapsed(marks[i+1]) if i+1<len(marks) else a+2)
            label(f"{i+1} K",f"64-140*max(0,1-(t-{a:.4f})*7)",int(height*.63),76,
                  f"between(t,{a:.4f},{b:.4f})","0x82E9BD")
    if fx.get("brand"):label(fx["brand"],64,int(height*.82),35)

def filename(out,source,c,profile):
    mode=profile.get("naming")
    if mode=="Auto title":
        import topics10
        return out.with_name(topics10.safe_name(topics10.compose(c,profile)["title"])+"_"+out.stem.split("_")[-1]+".mp4")
    if mode=="Round first" and c.get("round"):return out.with_name(f"Round {c['round']:02d} - "+out.name)
    if mode=="Compact":return out.with_name("RS_"+out.stem.split("_")[-1]+".mp4")
    return out

def ass_time(cs):
    return f"{cs//360000}:{cs//6000%60:02d}:{cs//100%60:02d}.{cs%100:02d}"

def karaoke(srt,height,margin=.22):
    header=f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,Arial,58,&H00BDE982,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,4,1,2,80,150,{round(height*margin)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    for block in re.split(r"\n\s*\n",srt.strip().replace("\r","")):
        lines=block.splitlines()
        if len(lines)<3:continue
        times=re.findall(r"(\d+):(\d+):(\d+)[,.](\d{3})",lines[1])
        if len(times)!=2:continue
        a,b=[(int(h)*3600+int(m)*60+int(s))*100+int(ms)//10 for h,m,s,ms in times]
        words=re.sub(r"[{}\\]",""," ".join(lines[2:])).split()
        if not words or b<=a:continue
        # Whisper produces cue timings, so interpolate word highlights within each cue.
        points=[a+round((b-a)*i/len(words)) for i in range(len(words)+1)]
        for i in range(0,len(words),5):
            end=min(i+5,len(words))
            body=" ".join("{\\kf"+str(max(1,points[j+1]-points[j]))+"}"+words[j] for j in range(i,end))
            header+=f"Dialogue: 0,{ass_time(points[i])},{ass_time(points[end])},Main,,0,0,0,,{body}\n"
    return header

def animate(path,stop,progress,revision=None,margin=.22):
    from hashlib import sha256
    srt=(revision or path.with_suffix(".srt")).read_bytes()
    token=sha256(srt+(str(margin).encode() if margin!=.22 else b"")).hexdigest()[:8]
    result=path.with_name(path.stem+"_CC_"+token+".mp4")
    if result.exists():return result
    info=probe(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as td:
        script=Path(td)/"words.ass"
        script.write_text(karaoke(srt.decode("utf-8-sig"),round(1080*info["height"]/info["width"]),margin),encoding="utf8")
        # Run with a fixed relative filter path to support spaces, colons and apostrophes.
        tmp=Path(td)/"subtitled.mp4"
        device=acceleration.pick(FF)
        for hw in dict.fromkeys([device,"CPU"]):
            try:
                encode(["-i",str(path.resolve()),"-vf","ass=words.ass",*acceleration.profile(hw),
                        "-pix_fmt","yuv420p","-c:a","copy","-movflags","+faststart",str(tmp.resolve())],
                        info["duration"],progress,stop,cwd=td)
                break
            except RuntimeError as exc:
                if hw=="CPU":raise
                tmp.unlink(missing_ok=True)
                acceleration.failed(hw,exc)
        if abs(probe(tmp)["duration"]-info["duration"])>.3:raise RuntimeError("Caption render incomplete.")
        tmp.rename(result)
    return result

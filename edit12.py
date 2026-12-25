"""Local finishing, timed captions, two-view alignment and quality checks."""
import re,hashlib,tempfile,os,json,uuid,math
from pathlib import Path
import numpy as np
import studio_media as m
PRESETS={
 "GTA Cinematic":dict(smartframe=True,smooth=True,grade="Cinema",fade=True,level10=True,story=True),
 "Esports Elite":dict(smartframe=True,counter=True,stats12=True,pulse12=True,level10=True),
 "Funny Moments Pro":dict(dynamic=True,sfx10=True,freeze12=True,zoom=True,level10=True),
 "Minimal Plus":dict(smartframe=True,clear13=True,level10=True),
 "Viral Gaming 2.0":dict(zoom=True,story=True,dynamic=True,smooth=True,level10=True,pulse12=True,hook12=True),
 "Cinematic Movie":dict(slow=True,smooth=True,level10=True,fade=True,story=True),
 "Competitive Pro":dict(level10=True,counter=True,smartframe=True,stats12=True),
 "Funny Gaming":dict(dynamic=True,sfx10=True,zoom=True,replay12=True,level10=True),
 "Streamer Pro":dict(duck=True,denoise=True,dynamic=True,level10=True),
 "Community Montage":dict(montage=True,level10=True,fade=True,smartframe=True),
 "Gaming Documentary":dict(story=True,smooth=True,denoise=True,fade=True,hook12=True),
 "Minimal Professional":dict(denoise=True,level10=True),
 "Gaming Podcast":dict(duck=True,level10=True,denoise=True),
 "Ultra Clean":dict(level10=True,smartframe=True),
 "AI Remix":dict(zoom=True,sfx10=True,story=True,pulse12=True,fade=True)}
def effects(c,profile,fx):
    import topics10,creator
    focus=(m.clip_marks(c) or [c.get("peak",c["start"])])[-1]
    at=m.elapsed_at(c,focus)
    if profile.get("pulse12"):fx["pulse12"]=[round(at,3),min(1.,max(.1,float(profile.get("strength12","60").rstrip("%"))/100))]
    if profile.get("hook12") and not profile.get("intro10"):
        fx["intro10"]=creator.clean(topics10.theme(c))
        fx.pop("title",None)
    if profile.get("stats12"):
        reading=c.get("counters10",{})
        stats="  ".join(k+" "+str(reading[name][1]) for name,k in [("Health value","HP"),("Ammo value","Ammo")] if name in reading)
        if stats:fx["stats12"]=[stats,round(at,3)]
    for key in ("echo12","blur12","crop12"):
        if profile.get(key):fx[key]=True
    if profile.get("sting12"):
        file=Path(profile["sting12"])
        if file.suffix.lower() not in (".wav",".mp3",".aac",".m4a",".flac",".ogg") or not file.is_file():raise ValueError("Choose a local effect sound or clear it.")
        fx["sting12"]=[str(file.resolve()),file.stat().st_mtime_ns,round(at,3)]
    if profile.get("caption_clean12") or profile.get("terms12"):
        fx["words12"]=[bool(profile.get("caption_clean12")),profile.get("terms12","")]
    if profile.get("replay12"):fx["replay12"]=round(at,3)
    if profile.get("freeze12"):fx["freeze12"]=round(at,3)
    if profile.get("loop12"):fx["loop12"]=True

def filters(stages,args,fx,idx,duration,sound):
    if fx.get("clear13") and sound:stages.append("[outa]highpass=f=78,acompressor=threshold=0.17:ratio=2.2:attack=9:release=170,alimiter=limit=0.97:latency=1[outa]")
    if fx.get("echo12") and sound:stages.append("[outa]highpass=f=90,acompressor=threshold=0.12:ratio=3:attack=10:release=120[outa]")
    if fx.get("pulse12"):
        at,strength=fx["pulse12"]
        stages.append(f"[v]eq=brightness={.14*strength:.4f}:contrast={1+.22*strength:.4f}:enable='between(t,{at:.4f},{at+.18:.4f})'[v]")
    if fx.get("blur12"):stages.append("[v]tmix=frames=3:weights='1 2 4'[v]")
    if fx.get("stats12"):
        stats,t=fx["stats12"]
        safe=re.sub("[^a-zA-Z0-9 ]","",stats)
        stages.append(f"[v]drawtext=text='{safe}':font=Arial:fontsize=w/32:x=w*0.05:y=h*0.72:fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=8:enable='between(t,{t:.4f},{t+1.8:.4f})'[v]")
    if fx.get("sting12"):
        path,_,at=fx["sting12"]
        args.extend(["-i",path])
        stages.append(f"[{idx}:a:0]aresample=48000,asetpts=PTS-STARTPTS,atrim=end=3,volume=0.28,adelay={max(0,int(at*1000))}:all=1[sting]")
        if sound:stages.append("[outa][sting]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.96:latency=1[outa]")
        else:stages.append(f"[sting]apad,atrim=end={duration}[outa]")
        sound=True
    return sound

def decorate(path,fx,stop,progress):
    """Append a short replay, held frame or opening loop without changing source audio."""
    import acceleration
    if not any(x in fx for x in ("replay12","freeze12","loop12")):return path
    dst=path.with_name(path.stem+"_finish.mp4")
    if dst.exists():return dst
    info=m.probe(path)
    duration=info["duration"]
    if duration<.7:return path
    rewind=fx.get("replay12",fx.get("freeze12",0))
    a=max(0,min(duration-.5,rewind-1.45))
    seq=[]
    if "replay12" in fx:seq.append((a,min(2.4,duration-a),False))
    if "freeze12" in fx:seq.append((max(0,min(duration-.4,fx["freeze12"])),.75,True))
    if fx.get("loop12"):seq.append((0,min(.75,duration/3),False))
    args=["-i",str(path)]
    audio=bool(info["audio"])
    graph=["[0:v]setpts=PTS-STARTPTS,setsar=1[v0]"]
    if audio:graph.append(f"[0:a]aresample=48000,asetpts=PTS-STARTPTS,apad,atrim=end={duration}[a0]")
    for i,(t,n,freeze) in enumerate(seq,1):
        args+=["-ss",str(round(t,4)),"-t",str(n),"-i",str(path)]
        part=f"[{i}:v]setpts=PTS-STARTPTS,setsar=1"
        if freeze:part+=",trim=end_frame=1,tpad=stop_mode=clone:stop_duration=1,trim=duration=0.75"
        graph.append(part+f"[v{i}]")
        if audio:
            audio_in="anullsrc=r=48000:cl=stereo" if freeze else f"[{i}:a]aresample=48000,asetpts=PTS-STARTPTS,apad"
            graph.append(audio_in+f",atrim=end={n}[a{i}]")
    graph.append("".join(f"[v{i}]"+(f"[a{i}]" if audio else "") for i in range(len(seq)+1))+f"concat=n={len(seq)+1}:v=1:a={int(audio)}[out]"+("[mix]" if audio else ""))
    args+=["-filter_complex",";".join(graph),"-map","[out]"]+(["-map","[mix]","-c:a","aac"] if audio else [])
    with tempfile.TemporaryDirectory(dir=path.parent) as td:
        temp=Path(td)/"result.mp4"
        m.encode([*args,*acceleration.profile("CPU"),"-r",info["rate"],"-pix_fmt","yuv420p","-movflags","+faststart",str(temp)],duration+sum(b for a,b,k in seq),progress,stop)
        m.probe(temp);temp.rename(dst)
    return dst

def clean_srt(path,profile):
    if not path.is_file():return
    terms={}
    for term in profile.get("terms12","").split(",")[:60]:
        a,_,b=term.partition("=")
        if a.strip() and b.strip():terms[a.strip()]=b.strip()
    if not terms and not profile.get("caption_clean12"):return
    text=path.read_text(encoding="utf-8-sig",errors="replace")
    def clean(s):
        if not s.strip() or "-->" in s or s.isdigit():return s
        if profile.get("caption_clean12"):
            s=re.sub(r"\b(uh+|um+|erm+)\b[ ,]*","",s,flags=re.I)
            s=re.sub(r"\b(\w+)(?:\s+\1\b)+",r"\1",s,flags=re.I)
            s=re.sub(r"\s+([,.!?])",r"\1",s)
        for a,b in terms.items():s=re.sub(r"(?<!\w)"+re.escape(a)+r"(?!\w)",lambda m:b,s,flags=re.I)
        return s.strip() or "…"
    new="\n".join(map(clean,text.split("\n")))
    if text!=new:
        tmp=path.with_name(uuid.uuid4().hex+".tmp")
        tmp.write_text(new,encoding="utf8");os.replace(tmp,path)

def offset(left,right,limit=120):
    # Cross-correlate local 10 Hz audio energy, with a separate runner-up for ambiguity.
    n=min(len(left),len(right),18000)
    if n<80:raise ValueError("Need at least eight seconds of shared audio.")
    a,b=[np.log1p(np.array(s[:n],float)) for s in (left,right)]
    if min(a.std(),b.std())<.035:raise ValueError("Insufficient audio variation. Enter a manual offset.")
    a=(a-a.mean())/a.std();b=(b-b.mean())/b.std()
    size=1<<(2*n-1).bit_length()
    corr=np.fft.irfft(np.fft.rfft(b,size)*np.conj(np.fft.rfft(a,size)),size)
    z=min(limit*10,n//2)
    lags=np.arange(-z,z+1)
    scores=corr[lags]/(n-np.abs(lags))
    i=int(np.argmax(scores));peak=float(scores[i])
    if peak<.32 or peak-max(scores[np.abs(lags-lags[i])>12],default=0)<.045:
        raise ValueError("Audio alignment is ambiguous. Enter the offset in seconds.")
    return float(lags[i])/10

def pair(left,right,folder,mode,shift,stop,progress,cut=None):
    import signals_hud as hud,acceleration
    a,b=m.probe(left),m.probe(right)
    if shift is None:shift=offset(hud.waveform(left,a,stop),hud.waveform(right,b,stop))
    start=max(0,-shift,cut["start"] if cut else 0)
    end=min(a["duration"],b["duration"]-shift,cut["end"] if cut else a["duration"])
    if end-start<.5:raise ValueError("No shared interval. Check the offset.")
    length=end-start
    folder.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256(str((str(left),str(right),left.stat().st_mtime_ns,right.stat().st_mtime_ns,shift,mode,start,end)).encode()).hexdigest()[:10]
    out=folder/f"Two_views_{digest}.mp4"
    if out.exists():return out,shift
    args=["-ss",str(start),"-i",str(left),"-ss",str(start+shift),"-i",str(right)]
    def fit(i,w,h):
        return f"[{i}:v]setpts=PTS-STARTPTS,fps=30,scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1[v{i}]"
    if mode=="Side by side":
        graph=[fit(0,960,540),fit(1,960,540),"[v0][v1]hstack=inputs=2:shortest=1[out]"]
    elif mode=="Vertical split":
        graph=[fit(0,1080,960),fit(1,1080,960),"[v0][v1]vstack=inputs=2:shortest=1[out]"]
    else:
        # Switch only on sustained energy differences, keep a minimum shot length.
        x,y=hud.waveform(left,a,stop),hud.waveform(right,b,stop)
        def energy(v,i):
            samples=v[round(i*10):round((i+4)*10)]
            return float(np.mean(samples)) if samples else 0
        picks=[]
        for i in range(0,min(3600,math.ceil(length)),4):
            if energy(y,start+shift+i)>energy(x,start+i)*1.2:picks.append(f"between(t,{i},{i+4})")
        expr="+".join(picks) or "0"
        graph=[fit(0,1280,720),fit(1,1280,720),f"[v0][v1]overlay=shortest=1:enable='{expr}'[out]"]
    with tempfile.TemporaryDirectory(dir=folder) as td:
        tmp=Path(td)/"pair.mp4"
        m.encode([*args,"-filter_complex",";".join(graph),"-map","[out]","-map","0:a:0?" if a["audio"] else "1:a:0?","-t",str(length),*acceleration.profile("CPU"),"-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart",str(tmp)],length,progress,stop)
        m.probe(tmp);tmp.rename(out)
    return out,shift

def quality(path,stop):
    import studio8,topics10
    text=studio8.inspect_media(path,stop)
    meta=m.probe(path);notes=[]
    if min(meta["width"],meta["height"])<540:notes.append("Low resolution")
    if meta["audio"]:
        import signals_hud as hud
        levels=hud.waveform(path,meta,stop)
        if levels and max(levels)>29000:notes.append("Very high audio level. Check for clipping.")
        if levels and abs(len(levels)/10-meta["duration"])>1:notes.append("Video and audio lengths differ")
    draft=topics10.read(path)
    if draft and (not draft["title"].strip() or len(draft["title"])>100):notes.append("Review title length")
    sub=path.with_suffix(".srt")
    if sub.exists():
        import intelligence
        rows=intelligence.intervals(sub)
        if any(b>meta["duration"]+.5 or a>=b for a,b in rows):notes.append("Subtitle timing needs review")
    return text+("\n"+"\n".join(notes) if notes else "")

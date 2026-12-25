"""Local beat estimation and optional continuous music / voiceover tracks for montages."""
from pathlib import Path
import tempfile,math,hashlib,json,os
import numpy as np
import studio_media as m,signals_hud as hud,acceleration,clipper

def grid(path,stop):
    cache=clipper.RUNTIME/"signals"/(hud.key(path,["grid7"])+".json")
    try:return json.loads(cache.read_text())
    except (ValueError,OSError):pass
    pieces=[]
    for block in hud.blocks(["-i",str(path),"-vn","-t","90","-ar","8000","-ac","1","-f","s16le"],160000,stop):
        pieces.append(np.frombuffer(block,np.int16))
    if not pieces:return None
    data=np.concatenate(pieces).astype(float)
    if len(data)<24000:return None
    energy=np.sqrt(np.mean(data[:len(data)//80*80].reshape(-1,80)**2,axis=1))
    attack=np.maximum(0,np.diff(energy,prepend=0))
    attack=np.maximum(0,attack-np.percentile(attack,75))
    if attack.max()<30:return None
    norm=attack@attack+1e-8
    scores=[float(attack[n:]@attack[:-n])/norm for n in range(32,87)]
    if max(scores)<.12:return None
    n=32+int(np.argmax(scores))
    phase=int(np.argmax([attack[i::n].sum() for i in range(n)]))
    result=[n/100,phase/100]
    hud.save(cache,result)
    return result

def lengths(items,beats,start=0):
    durations=[m["duration"] for m in items]
    if not beats:return durations
    period,phase=beats
    now=0
    for i,duration in enumerate(durations[:-1]):
        hit=math.floor((now+duration+start-phase)/period)*period+phase-start
        if hit-now>max(.65,.8*duration):durations[i]=hit-now
        now+=durations[i]
    return durations

def tracks(profile):
    result=[]
    for k,level,offset in [("music","music_gain","music_offset"),("narration","voice_gain","voice_delay")]:
        value=profile.get(k)
        if not value:continue
        p=Path(value)
        if not p.is_file() or p.suffix.lower() not in (".mp3",".wav",".m4a",".ogg",".flac",".aac"):raise ValueError("Choose a valid local soundtrack.")
        result.append([k,str(p.resolve()),p.stat().st_mtime_ns,max(0,min(150,int(profile.get(level,"20%" if k=="music" else "100%").rstrip("%")))),max(0,min(3600,float(profile.get(offset,"0") or "0")))])
    return result

def mix(source,out,layers,stop,progress):
    if not layers:return source
    info=m.probe(source)
    dur=info["duration"]
    args=["-i",str(source)]
    filters=[]
    names=[]
    if info["audio"]:names.append("[0:a:0]")
    for i,(kind,path,stamp,volume,offset) in enumerate(layers,1):
        if kind=="music":args+=["-stream_loop","-1","-ss",str(offset)]
        args+=["-t",str(dur+.1),"-i",path]
        delay=int(offset*1000) if kind=="narration" else 0
        filters.append(f"[{i}:a:0]aresample=48000,asetpts=PTS-STARTPTS,adelay={delay}:all=1,volume={volume/100},apad,atrim=end={dur},afade=t=out:st={max(0,dur-.5)}:d=0.5[t{i}]")
        names.append(f"[t{i}]")
    filters.append("".join(names)+f"amix=inputs={len(names)}:normalize=0:duration=longest,alimiter=limit=0.96:latency=1[all]")
    args+=["-filter_complex",";".join(filters),"-map","0:v:0","-map","[all]","-c:v","copy","-c:a","aac","-t",str(dur),"-movflags","+faststart",str(out)]
    m.encode(args,dur,progress,stop)
    if abs(m.probe(out)["duration"]-dur)>.16:raise RuntimeError("Incomplete soundtrack mix.")
    return out

def assemble(paths,dest,stop,progress,profile,join):
    layers=tracks(profile)
    if not layers:return join(paths,dest,stop,progress)
    inputs=[(str(p),p.stat().st_mtime_ns) for p in paths]
    signature=hashlib.sha256(json.dumps([inputs,layers,profile.get("beat")]).encode()).hexdigest()[:12]
    out=Path(dest)/("Montage_"+signature+".mp4")
    if out.exists():return out
    beats=grid(Path(layers[0][1]),stop) if profile.get("beat") and layers[0][0]=="music" else None
    with tempfile.TemporaryDirectory(dir=dest) as td:
        scratch=Path(td)
        movie=join(paths,scratch,stop,progress,beats,layers[0][4])
        tmp=mix(movie,scratch/"mix.mp4",layers,stop,progress)
        tmp.rename(out)
    return out

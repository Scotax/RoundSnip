"""Optional timing changes, face framing and finishing for local clips."""
import hashlib,json,math,shutil,subprocess as sp,tempfile,uuid
from pathlib import Path
import cv2
import numpy as np
import clipper,signals_hud as hud
import acceleration,creator,finishing
from studio_media import (FF,HIDDEN,ROOT,Cancelled,clamp,clip_marks,clip_spans,elapsed_at,
                          snapshot,output_path,render_clip,probe,encode,run)

def range_edit(clips,doc,levels,profile):
    bounds={e["id"]:lo for lo,hi,label,events in hud.round_groups(doc) for e in events}
    motion=doc.get("motion",[])
    for c in clips:
        marks=c["marks"]
        if not marks:continue
        first=marks[0]
        if profile.get("approach") and levels:
            # Walk back from the first shot until a quiet, low-motion interval.
            floor=max(bounds.get(c["event_ids"][0],0),first-13)
            l=max(0,int(floor*10))
            threshold=max(70,np.percentile(levels[l:int(first*10)] or [0],40))
            for i in range(int((first-4)*10),l+6,-1):
                segment=levels[i-6:i]
                moves=motion[max(0,int(i*.4)-3):int(i*.4)+1]
                if segment and np.mean(segment)<threshold and (not moves or np.mean(moves)<23):
                    c["start"]=round(max(floor,i/10-.7),3)
                    break
        if profile.get("silence") and levels and not c.get("cuts"):
            # Only trim inside gaps. Keep the complete final play and result.
            for a,b in zip(marks,marks[1:]):
                low,high=int((a+3)*10),int((b-6)*10)
                if high-low<35:continue
                start=low
                for i in range(low,high+1):
                    if i==high or i>=len(levels) or levels[i]>130 or (motion and i*4//10<len(motion) and motion[i*4//10]>13):
                        if i-start>=30:c["cuts"].append((start/10+.25,i/10-.25))
                        start=i+1
    if profile.get("reaction"):
        from insights import reactions
        reactions(clips,levels)
    return clips

def slow_finish(stages,final,duration,rate,sound):
    # Apply a two-thirds speed window with pitch-preserving audio.
    a,b=max(0,final-.55),min(duration,final+.7)
    if b-a<.18:return duration
    if a<.15:a=0
    if duration-b<.15:b=duration
    stages.append(f"[v]settb=AVTB,setpts='PTS+0.5*clip(T-{a:.6f},0,{b-a:.6f})/TB',fps={rate}[v]")
    length=duration+(b-a)*.5
    if sound:
        parts=[(u,v,s) for u,v,s in [(0,a,1),(a,b,2/3),(b,duration,1)] if v-u>.001]
        stages.append(f"[outa]asplit={len(parts)}"+"".join(f"[tempo{i}]" for i in range(len(parts))))
        for i,(u,v,s) in enumerate(parts):
            stages.append(f"[tempo{i}]atrim=start={u:.6f}:end={v:.6f},asetpts=PTS-STARTPTS,atempo={s:.9f}[piece{i}]")
        stages.append("".join(f"[piece{i}]" for i in range(len(parts)))+
                      f"concat=n={len(parts)}:v=0:a=1,apad,atrim=end={length:.6f}[outa]")
    return length

def positions(source,layout,clip,stop,eco=False):
    embedded=layout.mode=="embedded" and layout.camera
    if not embedded and not (layout.mode=="separate" and layout.external):return []
    path=Path(source if embedded else layout.external)
    start=clip["start"]+(0 if embedded else layout.offset)
    duration=clip["end"]-clip["start"]
    file=clipper.RUNTIME/"tracking"/(hud.key(path,["track4",start,duration,embedded,eco])+".json")
    try:return json.loads(file.read_text())
    except (ValueError,OSError):pass
    points=[]
    detector=None
    prev=.5
    # Sample a single bounded decode. Crop before crossing the process boundary.
    n=min(8 if eco else 18,max(2,int(duration/(4 if eco else 2))+1))
    fps=n/duration
    crop=""
    if embedded:
        x,y,w,h=embedded
        crop=f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},"
    graph=f"fps={fps:.9f}:start_time=0:round=up,{crop}scale=320:192:force_original_aspect_ratio=decrease,pad=320:192:(ow-iw)/2:(oh-ih)/2"
    args=["-ss",str(max(0,start)),"-t",str(duration),"-i",str(path),"-an","-vf",graph,
          "-frames:v",str(n),"-pix_fmt","bgr24","-f","rawvideo"]
    for i,buf in enumerate(hud.blocks(args,320*192*3,stop)):
        if len(buf)!=320*192*3:continue
        t=clip["start"]+i/fps
        frame=np.frombuffer(buf,np.uint8).reshape(192,320,3)
        h,w=frame.shape[:2]
        if min(w,h)<36:continue
        if detector is None:detector=cv2.FaceDetectorYN.create(str(ROOT/"models/yunet.onnx"),"",(w,h),.6)
        faces=detector.detect(frame)[1]
        if faces is not None:
            x,y,fw,fh=max(faces,key=lambda f:f[2]*f[3])[:4]
            prev=.4*prev+.6*clamp(float((x+fw*.5)/w),.4,.6)
            points.append([round(float(t),3),round(prev,4)])
    hud.save(file,points)
    return points

def track_filter(points,origin):
    expr=str(points[0][1])
    for (at,x),(end,y) in zip(points,points[1:]):
        if end>at:
            expr+=f"+({y-x:.5f})*clip((t+{origin:.5f}-{at})/{end-at:.5f},0,1)"
    return f"crop=trunc(iw*.8/2)*2:trunc(ih*.8/2)*2:'clip(iw*({expr})-ow/2,0,iw-ow)':(ih-oh)/2,"

def captions(path,stop,language="auto",target=None,compact=False):
    srt=target or path.with_suffix(".srt")
    if srt.exists() or not probe(path)["audio"]:return
    model=ROOT/"models"/"ggml-tiny.bin"
    small=model.with_name("ggml-tiny-q5_1.bin")
    if small.is_file() and (compact or not model.is_file()):model=small
    if not model.is_file():raise RuntimeError("Install ggml-tiny.bin in models for offline captions.")
    with tempfile.TemporaryDirectory(dir=clipper.RUNTIME) as td:
        graph=f"whisper=model=../../models/{model.name}:language={language}:use_gpu=false:queue=8:max_len=46:format=srt:destination=words.srt"
        args=[FF,"-v","error","-nostdin","-i",str(path.resolve()),"-vn","-af",graph,"-f","null","-"]
        with tempfile.TemporaryFile() as err,sp.Popen(args,cwd=td,stderr=err,creationflags=HIDDEN) as proc:
            while proc.poll() is None:
                if stop and stop.wait(.2):
                    proc.kill()
                    raise Cancelled()
                if not stop:
                    try:proc.wait(timeout=.2)
                    except sp.TimeoutExpired:pass
            if proc.returncode:
                err.seek(0)
                raise RuntimeError(err.read().decode(errors="replace")[-320:])
        words=Path(td)/"words.srt"
        if words.exists() and words.stat().st_size:
            with srt.open("xb") as fp:fp.write(words.read_bytes())

def source_srt(path,out,c,slow):
    import re
    import intelligence
    times=intelligence.intervals(path)
    if not times:raise ValueError("Select a recording with a matching UTF-8 .or.srt or .srt file.")
    text=path.read_text(encoding="utf-8-sig",errors="replace")
    groups=re.split(r"\n\s*\n",text.strip())
    phrases=[part.split("-->",1)[1].partition("\n")[2].strip() for part in groups if "-->" in part]
    if len(times)!=len(phrases):raise ValueError("Check subtitle timestamps and blank lines.")
    spans=clip_spans(c)
    total=sum(b-a for a,b in spans)
    marks=clip_marks(c)
    last=elapsed_at(c,marks[-1]) if marks else 0
    start,end=max(0,last-.55),min(total,last+.7)
    if start<.15:start=0
    if total-end<.15:end=total
    def fmt(t):
        v=elapsed_at(c,t)
        if slow and marks and end-start>=.18:v+=.5*min(end-start,max(0,v-start))
        ms=round(v*1000)
        return f"{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}"
    rows=[]
    for (a,b),phrase in zip(times,phrases):
        if not phrase:continue
        for lo,hi in spans:
            if min(b,hi)-max(a,lo)>.05:rows.append(f"{len(rows)+1}\n{fmt(max(a,lo))} --> {fmt(min(b,hi))}\n{phrase}\n")
    if rows:out.write_text("\n".join(rows),encoding="utf8")

def deliver(path,meta,layout,c,folder,profile,progress,stop,wide=False):
    wide=wide or profile.get("format")=="Original landscape"
    original=c
    original.pop("_copy10",None)
    c=creator.story_cut(c,profile)
    fx=creator.effects(c,profile,wide)
    fx.update(finishing.options(profile))
    if profile.get("smartframe") and not wide and c.get("focus"):
        fx["focus"]=max(0.,min(1.,float(c["focus"])))
        points=c.get("verified",{}).get("track",[])
        if 2<=len(points)<=5 and "peak" in c and all(isinstance(x,(float,int)) and 0<=x<=1 for x in points):
            fx["follow"]=[max(0,float(c["peak"])-1.25),points]
    if profile.get("denoise"):fx["denoise"]=True
    if profile.get("privacy") in ("Upper left","Upper right","Lower left","Lower right"):fx["privacy"]=profile["privacy"]
    if profile.get("smooth"):fx["smooth"]=True
    if profile.get("censor"):fx["censor"]=profile["censor"]
    language=finishing.LANGS.get(profile.get("language"),"auto")
    if language!="auto" and (profile.get("animated") or profile.get("captions") or profile.get("mute_cues")):fx["language"]=language
    if not wide:
        height={"4:5":1350,"1:1":1080}.get(profile.get("format"))
        if height:fx["height"]=height
        if profile.get("zoom") and clip_marks(c):fx["zoom"]=True
        if profile.get("track"):
            points=positions(path,layout,c,stop,profile.get("speed")=="Performance")
            if points:fx["tracking"]=points
    if profile.get("slow") and len(clip_marks(c))>=2:fx["slow"]=True
    if c.get("layers"):
        import studio8
        fx.update(layers=studio8.check_layers(c["layers"]),render_width=meta["width"] if wide else 1080,
                  render_height=meta["height"] if wide else fx.get("height",1920))
    if profile.get("mute_cues") and profile.get("censor"):fx["mute_cues"]=True
    if profile.get("compact_speech") and (profile.get("captions") or profile.get("animated") or fx.get("mute_cues")):fx["compact_speech"]=True
    import edit12
    edit12.effects(c,profile,fx)
    __import__("creator13").voice(fx,profile)
    if profile.get("sfx10"):
        fx["sfx10"]=elapsed_at(c,(clip_marks(c) or [c.get("peak",(c["start"]+c["end"])/2)])[-1])
    if fx.get("language")=="sidecar":
        sidecar=path.with_suffix(".or.srt")
        if not sidecar.is_file():sidecar=path.with_suffix(".srt")
        if not sidecar.is_file():raise ValueError("Odia / source SRT needs a matching .or.srt or .srt file.")
        fx["sidecar10"]=sidecar.stat().st_mtime_ns
    out=output_path(folder,path,c,layout,wide,fx)
    out=creator.filename(out,path,c,profile)
    made=render_clip(path,meta,layout,c,out,progress,stop,landscape=wide,fx=fx)
    decorated=edit12.decorate(out,fx,stop,progress)
    if decorated!=out:out=decorated
    if profile.get("thumb") and not out.with_suffix(".jpg").exists():
        marks=clip_marks(c)
        at=elapsed_at(c,marks[-1]) if marks else 0
        at=min(max(0,probe(out)["duration"]-.08),at+.25)
        out.with_suffix(".jpg").write_bytes(snapshot(out,at,1080))
    if profile.get("captions") or profile.get("animated") or fx.get("mute_cues"):
        if language=="sidecar":
            source_srt(sidecar,out.with_suffix(".srt"),c,fx.get("slow"))
        else:captions(out,stop,language,compact=profile.get("compact_speech",False))
        edit12.clean_srt(out.with_suffix(".srt"),profile)
        __import__("creator13").timed_lines(out.with_suffix(".srt"),fx.get("short_cues13"))
        if fx.get("mute_cues"):
            import studio8
            if not out.with_suffix(".srt").is_file():raise ValueError("Audio masking needs a transcript. Install the Captions pack and check your audio.")
            out=studio8.mute_cues(out,profile["censor"],stop,progress)
        if profile.get("censor"):finishing.redact(out.with_suffix(".srt"),profile["censor"])
        if profile.get("animated") and out.with_suffix(".srt").is_file():
            margin=__import__("intelligence").caption_margin(c,layout) if profile.get("safe9",True) else .22
            out=creator.animate(out,stop,progress,margin=margin)
    import topics10
    data=topics10.finish(out,c,profile,wide)
    if data:
        original["_copy10"]=data
        if c.get("delivery_warning"):original["delivery_warning"]=c["delivery_warning"]
    if profile.get("kit") or profile.get("covers10"):
        for index in range(3 if profile.get("covers10") else 1):
            finishing.cover(out,c,c.get("game",profile.get("game","")),progress,stop,index,data)
    if profile.get("index12",True) and not profile.get("preview12") and made:
        __import__("library12").update(path,original,dict(export=out))
    return out,made

def montage(paths,dest,stop,progress=None,profile=None):
    if profile and (profile.get("continuous") or profile.get("narration") or profile.get("beat")):
        from soundtrack import assemble
        out=assemble(paths,dest,stop,progress,profile,join_montage)
    else:out=join_montage(paths,dest,stop,progress)
    if profile is not None and profile.get("copy10",True):
        import topics10
        games={topics10.read(p).get("game") for p in paths}
        total=probe(out)["duration"]
        c=dict(start=0,end=total,marks=[],montage10=True,game=next(iter(games)) if len(games)==1 else "Gameplay")
        timeline=topics10.chapters(paths,total) if not profile.get("beat") else ""
        profile["_montage10"]=topics10.finish(out,c,profile,True,timeline)
        if profile.get("kit") or profile.get("covers10"):
            for index in range(3 if profile.get("covers10") else 1):
                finishing.cover(out,c,c.get("game"),progress,stop,index,profile["_montage10"])
    return out

def join_montage(paths,dest,stop,progress=None,beats=None,offset=0):
    if len(paths)<2:raise ValueError("Select at least two clips.")
    stamp=hashlib.sha256(json.dumps([(str(p),p.stat().st_mtime_ns) for p in paths]).encode()).hexdigest()[:10]
    out=Path(dest)/f"Montage_{stamp}.mp4"
    if out.exists():return out
    items=[probe(p) for p in paths]
    w,h=items[0]["width"],items[0]["height"]
    # Normalize to the first clip's canvas and frame rate. Keep silent sections.
    from soundtrack import lengths
    durations=lengths(items,beats,offset)
    if not beats and compatible(items):
        try:
            return join_copy(paths,items,out,stop,progress)
        except (RuntimeError,ValueError):
            if stop and stop.is_set():raise Cancelled()
    with tempfile.TemporaryDirectory(dir=dest) as td:
        folder=Path(td)
        pieces=[]
        for i,(p,m) in enumerate(zip(paths,items)):
            if stop and stop.is_set():raise Cancelled()
            args=["-i",str(p)]
            if not m["audio"]:args+=["-f","lavfi","-i","anullsrc=r=48000:cl=stereo"]
            piece=folder/f"part{i:04}.ts"
            duration=durations[i]
            args+=["-map","0:v:0","-map","0:a:0" if m["audio"] else "1:a:0","-t",str(duration),
                   "-vf",f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={items[0]['rate']}",
                   "-af","aresample=48000,apad","-pix_fmt","yuv420p",
                   "-c:a","aac","-ar","48000","-ac","2",str(piece)]
            cb=(lambda f:progress((i+f)/len(items))) if progress else None
            device=acceleration.pick(FF)
            try:
                encode(args[:-1]+acceleration.profile(device)+args[-1:],duration,cb,stop)
            except RuntimeError as exc:
                if device=="CPU":raise
                acceleration.failed(device,exc)
                piece.unlink(missing_ok=True)
                encode(args[:-1]+acceleration.profile("CPU")+args[-1:],duration,cb,stop)
            pieces.append("file "+piece.name)
        index=folder/"join.txt"
        index.write_text("\n".join(pieces),encoding="ascii")
        tmp=folder/"joined.mp4"
        encode(["-f","concat","-safe","1","-i",str(index),"-c","copy","-movflags","+faststart",str(tmp)],
               sum(durations),None,stop)
        if abs(probe(tmp)["duration"]-sum(durations))>max(.25,.07*len(items)):
            raise RuntimeError("Incomplete montage.")
        tmp.rename(out)
    return out

def compatible(items):
    streams=items[0].get("signature",[])
    if [s.get("codec_name") for s in streams] not in (["h264"],["h264","aac"]):return False
    return all(s.get("extradata_hash") for s in streams) and all(
        item.get("signature")==streams for item in items)

def join_copy(paths,items,out,stop,progress):
    # Use generated relative filenames for concat. Never interpret user paths as directives.
    total=sum(m["duration"] for m in items)
    with tempfile.TemporaryDirectory(dir=out.parent) as td:
        folder=Path(td)
        lines=[]
        for i,p in enumerate(paths):
            if stop and stop.is_set():raise Cancelled()
            target=folder/f"part{i}.mp4"
            try:target.hardlink_to(p)
            except OSError:shutil.copyfile(p,target)
            lines.append(f"file {target.name}")
        listing=folder/"concat.txt"
        listing.write_text("\n".join(lines),encoding="ascii")
        result=folder/"joined.mp4"
        encode(["-f","concat","-safe","1","-i",str(listing),"-c","copy",
                "-movflags","+faststart",str(result)],total,progress,stop)
        check=probe(result)
        if abs(check["duration"]-total)>.15 or len(check["audio"])!=len(items[0]["audio"]):
            raise RuntimeError("Invalid stream-copy result")
        result.rename(out)
    return out

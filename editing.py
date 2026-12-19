"""Optional timing changes, face framing and finishing for local clips."""
import hashlib,json,math,shutil,subprocess as sp,tempfile,uuid
from pathlib import Path
import cv2
import numpy as np
import clipper,signals_hud as hud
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
        if profile.get("reaction") and levels:
            s=int(10*marks[-1])
            peak=max(levels[s+5:s+44],default=0)
            ref=levels[max(0,s-80):s] or [100]
            if peak>max(300,np.percentile(ref,75)*2.8):
                c["reaction"]=True
                c["rank"]=c.get("rank",0)+7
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

def positions(source,layout,clip,stop):
    embedded=layout.mode=="embedded" and layout.camera
    if not embedded and not (layout.mode=="separate" and layout.external):return []
    path=Path(source if embedded else layout.external)
    points=[]
    detector=None
    prev=.5
    for t in np.linspace(clip["start"],clip["end"]-.1,min(18,max(2,int((clip["end"]-clip["start"])/2)+1))):
        if stop and stop.is_set():raise Cancelled()
        frame=cv2.imdecode(np.frombuffer(snapshot(path,max(0,t+(0 if embedded else layout.offset)),960),np.uint8),1)
        if frame is None:continue
        if embedded:
            x,y,w,h=layout.camera
            fw,fh=frame.shape[1],frame.shape[0]
            frame=frame[int(y*fh):int((y+h)*fh),int(x*fw):int((x+w)*fw)]
        h,w=frame.shape[:2]
        if min(w,h)<36:continue
        if detector is None:detector=cv2.FaceDetectorYN.create(str(ROOT/"models/yunet.onnx"),"",(w,h),.6)
        faces=detector.detect(frame)[1]
        if faces is not None:
            x,y,fw,fh=max(faces,key=lambda f:f[2]*f[3])[:4]
            prev=.4*prev+.6*clamp(float((x+fw*.5)/w),.4,.6)
            points.append([round(float(t),3),round(prev,4)])
    return points

def track_filter(points,origin):
    expr=str(points[0][1])
    for (at,x),(end,y) in zip(points,points[1:]):
        if end>at:
            expr+=f"+({y-x:.5f})*clip((t+{origin:.5f}-{at})/{end-at:.5f},0,1)"
    return f"crop=trunc(iw*.8/2)*2:trunc(ih*.8/2)*2:'clip(iw*({expr})-ow/2,0,iw-ow)':(ih-oh)/2,"

def captions(path,stop):
    srt=path.with_suffix(".srt")
    if srt.exists() or not probe(path)["audio"]:return
    model=ROOT/"models"/"ggml-tiny.bin"
    if not model.is_file():raise RuntimeError("Install ggml-tiny.bin in models for offline captions.")
    with tempfile.TemporaryDirectory(dir=clipper.RUNTIME) as td:
        graph="whisper=model=../../models/ggml-tiny.bin:language=auto:use_gpu=false:queue=8:max_len=46:format=srt:destination=words.srt"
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

def deliver(path,meta,layout,c,folder,profile,progress,stop,wide=False):
    wide=wide or profile.get("format")=="Original landscape"
    fx={}
    if not wide:
        height={"4:5":1350,"1:1":1080}.get(profile.get("format"))
        if height:fx["height"]=height
        if profile.get("zoom") and clip_marks(c):fx["zoom"]=True
        if profile.get("track"):
            points=positions(path,layout,c,stop)
            if points:fx["tracking"]=points
    if profile.get("slow") and len(clip_marks(c))>=2:fx["slow"]=True
    out=output_path(folder,path,c,layout,wide,fx)
    made=render_clip(path,meta,layout,c,out,progress,stop,landscape=wide,fx=fx)
    if profile.get("thumb") and not out.with_suffix(".jpg").exists():
        marks=clip_marks(c)
        at=elapsed_at(c,marks[-1]) if marks else 0
        at=min(max(0,probe(out)["duration"]-.08),at+.25)
        out.with_suffix(".jpg").write_bytes(snapshot(out,at,1080))
    if profile.get("captions"):captions(out,stop)
    return out,made

def montage(paths,dest,stop,progress=None):
    if len(paths)<2:raise ValueError("Select at least two clips.")
    stamp=hashlib.sha256(json.dumps([(str(p),p.stat().st_mtime_ns) for p in paths]).encode()).hexdigest()[:10]
    out=Path(dest)/f"Montage_{stamp}.mp4"
    if out.exists():return out
    items=[probe(p) for p in paths]
    w,h=items[0]["width"],items[0]["height"]
    # Normalize to the first clip's canvas and frame rate. Keep silent sections.
    with tempfile.TemporaryDirectory(dir=dest) as td:
        folder=Path(td)
        pieces=[]
        for i,(p,m) in enumerate(zip(paths,items)):
            if stop and stop.is_set():raise Cancelled()
            args=["-i",str(p)]
            if not m["audio"]:args+=["-f","lavfi","-i","anullsrc=r=48000:cl=stereo"]
            piece=folder/f"part{i:04}.ts"
            duration=m["duration"]
            args+=["-map","0:v:0","-map","0:a:0" if m["audio"] else "1:a:0","-t",str(duration),
                   "-vf",f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={items[0]['rate']}",
                   "-af","aresample=48000,apad","-c:v","libx264","-crf","18","-preset","veryfast","-pix_fmt","yuv420p",
                   "-c:a","aac","-ar","48000","-ac","2",str(piece)]
            encode(args,duration,(lambda f:progress((i+f)/len(items))) if progress else None,stop)
            pieces.append("file "+piece.name)
        index=folder/"join.txt"
        index.write_text("\n".join(pieces),encoding="ascii")
        tmp=folder/"joined.mp4"
        encode(["-f","concat","-safe","1","-i",str(index),"-c","copy","-movflags","+faststart",str(tmp)],
               sum(m["duration"] for m in items),None,stop)
        if abs(probe(tmp)["duration"]-sum(m["duration"] for m in items))>max(.25,.07*len(items)):
            raise RuntimeError("Incomplete montage.")
        tmp.rename(out)
    return out

"""Local soundtrack, color, cover and publishing copy. Never uploads media."""
import hashlib,re,json,os,uuid
from pathlib import Path
from PySide6.QtGui import QPainter,QImage,QColor,QFont,QLinearGradient
from PySide6.QtCore import Qt,QRect
from studio_media import clip_marks,elapsed_at,probe,snapshot,Cancelled

GRADES={"Vivid":"eq=contrast=1.07:saturation=1.22:brightness=0.015",
        "Cinema":"eq=contrast=1.1:saturation=0.87,colorbalance=rs=-.03:bs=.06:rh=.08:bh=-.04",
        "Monochrome":"hue=s=0,eq=contrast=1.12"}
LANGS={"Detect automatically":"auto","Hindi":"hi","English":"en","Spanish":"es","Portuguese":"pt","Japanese":"ja","French":"fr","German":"de","Bengali":"bn","Tamil":"ta","Telugu":"te","Marathi":"mr","Hinglish (auto)":"auto","Gujarati":"gu","Punjabi":"pa","Malayalam":"ml","Kannada":"kn","Urdu":"ur","Nepali":"ne","Indonesian":"id","Korean":"ko","Arabic":"ar","Russian":"ru","Vietnamese":"vi","Thai":"th","Italian":"it","Turkish":"tr","Odia / source SRT":"sidecar"}

def options(profile):
    result={}
    from creator import clean
    for k in ("intro10","outro10"):
        if clean(profile.get(k,"")):result[k]=clean(profile[k])
    if profile.get("level10"):result["level10"]=True
    if profile.get("grade") in GRADES:result["grade"]=profile["grade"]
    if profile.get("fade"):result["fade"]=True
    music=profile.get("music","")
    if music:
        p=Path(music)
        if not p.is_file() or p.suffix.lower() not in (".wav",".mp3",".flac",".m4a",".ogg",".aac"):
            raise ValueError("Choose a local soundtrack in Studio → Editing, or clear it.")
        result["music"]=[str(p.resolve()),p.stat().st_mtime_ns,int(profile.get("music_gain","15").rstrip("%"))]
    return result

def filters(stages,args,fx,source_count,duration,sound):
    if fx.get("denoise") and sound:stages.append("[outa]highpass=f=70,afftdn=nf=-25:tn=1[outa]")
    if fx.get("layers"):
        import studio8
        sound,source_count=studio8.add_layers(stages,args,fx,source_count,duration,sound)
    if fx.get("privacy"):
        x="iw-ow" if "right" in fx["privacy"] else "0"
        y="ih-oh" if "Lower" in fx["privacy"] else "0"
        stages.extend(["[v]split[clean][mask]",f"[mask]crop=trunc(iw*.18)*2:trunc(ih*.12)*2:{x}:{y},boxblur=8:3[masked]",
                       f"[clean][masked]overlay={x.replace('iw-ow','W-w')}:{y.replace('ih-oh','H-h')}[v]"])
    if fx.get("grade") in GRADES:stages.append("[v]"+GRADES[fx["grade"]]+"[v]")
    if fx.get("fade"):
        fade=min(duration*.25,.26)
        stages.append(f"[v]fade=in:st=0:d={fade},fade=out:st={duration-fade}:d={fade}[v]")
    import edit12
    sound=edit12.filters(stages,args,fx,source_count,duration,sound)
    if fx.get("sting12"):source_count+=1
    if fx.get("music"):
        name,_,level=fx["music"]
        args.extend(["-stream_loop","-1","-t",f"{duration+.1:.5f}","-i",name])
        stages.append(f"[{source_count}:a:0]aresample=48000,asetpts=PTS-STARTPTS,atrim=end={duration},"
                      f"volume={level/100},afade=t=out:st={max(0,duration-.6)}:d=.6[bed]".replace("d=.6","d=0.6"))
        if sound:stages.append("[outa][bed]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95:latency=1[outa]")
        else:stages.append("[bed]anull[outa]")
        sound=True
    for k,y,when in [("intro10","h*0.16",f"lt(t,{min(duration*.42,1.8)})"),("outro10","h*0.74",f"gt(t,{max(duration*.58,duration-1.8)})")]:
        if fx.get(k):
            from creator import clean
            stages.append(f"[v]drawtext=font=Arial:expansion=none:text='{clean(fx[k])}':x=(w-tw)/2:y={y}:fontsize=w/25:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=10:enable='{when}'[v]")
    if "sfx10" in fx:
        delay=max(0,round(min(fx["sfx10"],duration-.2)*1000))
        stages.append(f"aevalsrc='0.06*sin(2*PI*660*t)+0.04*sin(2*PI*990*t)':s=48000:d=0.18,afade=t=in:d=0.008,afade=t=out:st=0.05:d=0.13,adelay={delay}:all=1[cued]")
        if sound:stages.append("[outa][cued]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.97:level=false:latency=1[outa]")
        else:stages.append(f"[cued]apad,atrim=end={duration}[outa]")
        sound=True
    if fx.get("level10") and sound:
        stages.append("[outa]loudnorm=I=-16:TP=-1.5:LRA=9,aresample=48000[outa]")
    return sound

def redact(path,terms):
    if not path.is_file():return
    tokens=[s.strip() for s in terms.split(",") if s.strip()]
    if not tokens:return
    pattern=re.compile(r"(?<!\w)(?:"+"|".join(re.escape(t) for t in tokens)+r")(?!\w)",re.I)
    original=path.read_text(encoding="utf-8-sig")
    replaced="\n".join(line if "-->" in line or line.isdigit() else pattern.sub("•••",line) for line in original.split("\n"))
    if replaced!=original:
        temp=path.with_name(uuid.uuid4().hex+".srt")
        temp.write_text(replaced,encoding="utf-8")
        temp.replace(path)

def copy_for(c,game):
    n=len(clip_marks(c))
    event=c.get("event","")
    if event in ("Motion","Sound","HUD change",""):event="Match highlight"
    if c.get("ace"):event="Ace round"
    elif n>1:event=f"{n} eliminations"
    elif c.get("funny"):event="A moment to remember"
    elif c.get("fail"):event="How did that happen?"
    if c.get("round"):event+=f"  /  Round {c['round']}"
    if game in ("Universal","Other · sound peaks","Auto detect",""):game="Gameplay"
    return event,game

def cover(path,c,game,progress,stop,index=0,data=None):
    event,game=copy_for(c,game)
    if data:event,game=data["thumbnail"],data["game"]
    dest=path.with_suffix([".cover.jpg",".cover2.jpg",".cover3.jpg"][index])
    copy=path.with_suffix(".post.txt")
    if data is None and not copy.exists():
        with copy.open("x",encoding="utf8") as f:
            f.write(f"{event} | {game}\n\n{game} highlights · {event}\n\n#"+re.sub(r"\W+","",game)+" #Gaming #Shorts\n")
    if dest.exists():return
    info=probe(path)
    marks=clip_marks(c)
    at=elapsed_at(c,marks[-1] if marks else c.get("peak",c["start"]))+.15
    if index:at=info["duration"]*(.26 if index==1 else .76)
    if stop and stop.is_set():raise Cancelled()
    image=QImage.fromData(snapshot(path,max(0,min(info["duration"]-.18,at)),1080))
    if image.isNull():raise RuntimeError("Could not decode the cover frame.")
    image=image.convertToFormat(QImage.Format_RGB32)
    painter=QPainter(image)
    try:
        h=image.height()
        shade=QLinearGradient(0,h*.36,0,h)
        shade.setColorAt(0,QColor(6,9,18,0))
        shade.setColorAt(1,QColor(6,9,18,247))
        painter.fillRect(image.rect(),shade)
        painter.fillRect(62,int(h*.61),72,8,QColor(["#ff7064","#56e5cf","#ffc35c"][index]))
        for title,size,y,color in [(game.upper(),33,.65,"#ffc1aa"),(event,74,.75,"#ffffff")]:
            font=QFont("Nirmala UI" if re.search(r"[\u0900-\u097f\u0b00-\u0b7f]",title) else "Segoe UI")
            font.setBold(True)
            font.setPixelSize(size)
            painter.setFont(font)
            while painter.fontMetrics().horizontalAdvance(title)>948 and size>20:
                size-=2
                font.setPixelSize(size)
                painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(QRect(60,int(h*y),960,max(46,int(h*.16))),Qt.AlignLeft|Qt.AlignVCenter,title)
    finally:painter.end()
    tmp=dest.with_name(uuid.uuid4().hex+".part.jpg")
    try:
        if not image.save(str(tmp),"JPG",94):raise RuntimeError("Could not save the cover image.")
        tmp.rename(dest)
    finally:tmp.unlink(missing_ok=True)

def transcript_dialog(w):
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPlainTextEdit,QFileDialog,QHBoxLayout,QMessageBox
    from intake import button
    if w.task:return
    path,_=QFileDialog.getOpenFileName(w,"Edit a transcript",str(w.export_dir),"Subtitles (*.srt)")
    if not path:return
    srt=Path(path)
    video=srt.with_suffix(".mp4")
    try:
        if srt.stat().st_size>4_000_000:raise ValueError("Open an SRT under 4 MB.")
        text=srt.read_text(encoding="utf-8-sig")
    except (OSError,ValueError) as exc:return w.alert(str(exc))
    d=QDialog(w)
    d.setWindowTitle("Edit captions")
    d.resize(690,580)
    box=QVBoxLayout(d)
    box.addWidget(QLabel("Edit the wording and keep the cue times. The original SRT stays intact."))
    edit=QPlainTextEdit(text)
    box.addWidget(edit)
    row=QHBoxLayout()
    box.addLayout(row)
    row.addWidget(button("Cancel",d.reject,"flat"))
    row.addStretch()
    row.addWidget(button("Save revision",d.accept))
    if video.is_file():row.addWidget(button("Save and render",lambda:d.done(2),"red"))
    choice=d.exec()
    if choice:
        import creator
        content=edit.toPlainText()
        if "Dialogue: " not in creator.karaoke(content,1920):return w.alert("No valid subtitle cues.")
        tag=hashlib.sha256(content.encode()).hexdigest()[:7]
        revision=srt.with_name(srt.stem+"-revision-"+tag+".srt")
        if not revision.exists():revision.write_text(content,encoding="utf8")
        w.note("Saved "+revision.name)
        if choice==2:
            w.launch("mix",lambda emit,stop:creator.animate(video,stop,lambda v:emit("percent",round(100*v)),revision))
    d.deleteLater()

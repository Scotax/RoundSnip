"""Command search, clip-level layers, speech masking and local export checks."""
import json,re,math,os,uuid
from pathlib import Path
import numpy as np
import cv2
import studio_media as m,signals_hud as hud
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QDialog,QLineEdit,QVBoxLayout,QListWidget,QLabel,QHBoxLayout,QComboBox,QDoubleSpinBox,
    QFormLayout,QFileDialog,QCheckBox,QMessageBox,QListWidgetItem,QWidget,QStackedWidget)
from intake import button

def commands(w):
    entries=[
        ("AI Studio · local search, multi-POV and exports",w.studio12),
        ("New recording",w.browse),("Add links to queue",w.add_links),("After export · YouTube",w.youtube),
        ("Autopilot · plan a batch",lambda:__import__("autopilot").dialog(w)),
        ("Post details · topics, titles and descriptions",lambda:w.studio.open_page(w.studio.posts_tab)),
        ("AI Director",w.assist),("Review highlights",w.review_highlights),("Analytics and training",lambda:w.review_highlights(True)),
        ("Projects · open",w.projects.open),("Library",w.projects.library),("Game library",lambda:__import__("game_lab").open_lab(w)),
        ("Studio · detection",lambda:w.studio.open_page(1)),("Editing settings",lambda:w.studio.open_page(2)),
        ("Queue",lambda:w.studio.open_page(0)),("System and add-ons",lambda:w.studio.open_page(w.studio.system_tab)),
        ("OBS capture",lambda:w.show_page(w.live)),("Inspect finished video",lambda:inspect_file(w)),
        ("Edit clip layers",lambda:layers(w)),("Split at playhead",lambda:split(w)),("Merge selected with next clip",lambda:merge(w)),
        ("Montage timeline",w.projects.arrange),("Preview final cut",w.projects.preview),("Review exports",w.review_saved),
        ("Export selected",w.export),("Toggle sidebar",lambda:w.rail.parentWidget().setVisible(w.rail.parentWidget().isHidden())),
        ("Keyboard shortcuts",w.keys_dialog),("Quick start",w.quickstart),
        ("Dashboard and project search",lambda:__import__("control9").dashboard(w)),
        ("Floating performance monitor",lambda:__import__("control9").monitor(w)),
        ("Compare before and after",lambda:__import__("control9").compare(w)),
        ("Accuracy by game",lambda:__import__("control9").metrics(w)),
        ("Review checked clips with local vision",lambda:__import__("control9").vision(w))]
    d=QDialog(w)
    d.setWindowTitle("Commands")
    box=QVBoxLayout(d)
    d.resize(520,418)
    query=QLineEdit()
    query.setPlaceholderText("Search commands and press Enter")
    box.addWidget(query)
    items=QListWidget()
    box.addWidget(items)
    def search(q):
        items.clear()
        for i,(name,_) in enumerate(entries):
            if all(k in name.casefold() for k in q.casefold().split()):
                item=QListWidgetItem(name)
                item.setData(Qt.UserRole,i)
                items.addItem(item)
        items.setCurrentRow(0)
    query.textChanged.connect(search)
    query.returnPressed.connect(d.accept)
    items.itemActivated.connect(lambda *_:d.accept())
    search("")
    if d.exec() and items.currentItem():
        i=items.currentItem().data(Qt.UserRole)
        if w.task and i not in (2,8,9,10,11):w.note("Finish the current job before editing.")
        else:entries[i][1]()
    d.deleteLater()

def split(w):
    from copy import deepcopy
    c=w.current()
    if w.task or not c:return w.note("Select a clip to split.")
    if c.get("layers"):return w.note("Remove timed layers before splitting a clip.")
    t=w.game.position()/1000
    if not any(a+.15<t<b-.15 for a,b in m.clip_spans(c)):return w.note("Set the playhead inside a kept section.")
    w.pause()
    w.projects.tick()
    second=deepcopy(c)
    second["id"]="split-"+uuid.uuid4().hex[:12]
    c["end"],second["start"]=t,t
    for clip in (c,second):
        clip.update(marks=m.clip_marks(clip),edited=True,full_round=False)
        clip["cuts"]=[(a,b) for a,b in clip.get("cuts",[]) if clip["start"]<a<b<clip["end"]]
        for key in ("verified","fingerprint","score","detection","why","duplicate","peak"):clip.pop(key,None)
    w.active.clips.insert(w.active.selected+1,second)
    w.populate()
    w.projects.tick()

def merge(w):
    c=w.current()
    if w.task or not c or w.active.selected+1>=len(w.active.clips):return w.note("Choose two adjacent clips in the same recording.")
    other=w.active.clips[w.active.selected+1]
    if c["start"]>other["start"] or other.get("layers"):return w.note("Use chronological order and remove layers from the second clip first.")
    w.pause()
    w.projects.tick()
    spans=sorted(m.clip_spans(c)+m.clip_spans(other))
    kept=[]
    for a,b in spans:
        if kept and a<=kept[-1][1]:kept[-1]=(kept[-1][0],max(b,kept[-1][1]))
        else:kept.append((a,b))
    marks=sorted(set(m.clip_marks(c)+m.clip_marks(other)))
    c.update(start=kept[0][0],end=kept[-1][1],marks=marks,full_round=False,
             cuts=[(a[1],b[0]) for a,b in zip(kept,kept[1:])])
    for key in ("verified","fingerprint","score","detection","why","duplicate","peak"):c.pop(key,None)
    w.active.clips.pop(w.active.selected+1)
    w.populate()
    w.projects.tick()

KINDS=["Video inset","Text","Music / sound","Privacy blur"]
def layers(w):
    from copy import deepcopy
    c=w.current()
    if w.task or not c:return w.note("Select a clip to add a layer.")
    w.pause()
    d=QDialog(w)
    d.setWindowTitle("Clip layers")
    d.resize(720,505)
    box=QVBoxLayout(d)
    box.setContentsMargins(22,18,22,18)
    title=QLabel("Clip layers")
    title.setObjectName("heading")
    box.addWidget(title)
    hint=QLabel("Times are seconds from the start of the finished cut. Positions move linearly between the two keyframes. Higher rows render first.")
    hint.setWordWrap(True)
    box.addWidget(hint)
    rows=deepcopy(c.get("layers",[]))
    listing=QListWidget()
    box.addWidget(listing,1)
    kind=QComboBox()
    kind.addItems(KINDS)
    text=QLineEdit()
    text.setPlaceholderText("Text or a local media file")
    def pick():
        filt="Audio (*.wav *.mp3 *.flac *.aac *.ogg *.m4a)" if kind.currentIndex()==2 else "Video (*.mp4 *.mkv *.webm *.mov)"
        p,_=QFileDialog.getOpenFileName(d,"Layer source","",filt)
        if p:text.setText(p)
    row=QHBoxLayout()
    box.addLayout(row)
    row.addWidget(kind)
    row.addWidget(text,1)
    row.addWidget(button("Browse…",pick))
    fields={}
    for specs in [[("start","Start",0,0,86400),("end","End",min(3,m.clip_length(c)),.05,86400),("size","Width %",32,10,90)],
                  [("x","From X %",6,0,100),("y","Y %",12,0,100),("gain","Volume %",35,0,150)],
                  [("x2","To X %",6,0,100),("y2","Y %",12,0,100)]]:
        row=QHBoxLayout()
        box.addLayout(row)
        for key,name,val,lo,hi in specs:
            field=fields[key]=QDoubleSpinBox()
            field.setDecimals(2)
            field.setRange(lo,hi)
            field.setValue(val)
            row.addWidget(QLabel(name))
            row.addWidget(field,1)
    def refresh():
        listing.clear()
        for r in rows:listing.addItem(f"{r['kind']}    ·    {r['start']:.2f} – {r['end']:.2f}s    ·    {Path(r['source']).name}")
    def change(i):
        if i<0:return
        r=rows[i]
        kind.setCurrentText(r["kind"])
        text.setText(r["source"])
        for k,f in fields.items():f.setValue(r[k])
    listing.currentRowChanged.connect(change)
    def add(replace=False):
        entry={k:item.value() for k,item in fields.items()}
        entry.update(kind=kind.currentText(),source=text.text().strip() if kind.currentIndex()!=3 else "")
        try:
            check_layers([entry])
            if entry["start"]>=m.clip_length(c):raise ValueError("This layer starts after the clip ends.")
            if replace and listing.currentRow()>=0:rows[listing.currentRow()]=entry
            elif len(rows)>=8:raise ValueError("Use up to eight layers.")
            else:rows.append(entry)
            refresh()
            hint.setText("Layer saved in this draft. Choose Apply to keep the edits.")
        except (ValueError,OSError) as e:hint.setText(str(e))
    def remove():
        if listing.currentRow()>=0:rows.pop(listing.currentRow());refresh()
    refresh()
    row=QHBoxLayout()
    box.addLayout(row)
    for label,fn in [("Add layer",add),("Replace selected",lambda:add(True)),("Remove",remove),("Cancel",d.reject)]:
        row.addWidget(button(label,fn))
    row.addWidget(button("Apply",d.accept,"red"))
    if d.exec():
        w.projects.tick()
        c["layers"]=rows
        w.projects.tick()
        w.note("Layers updated. Use Preview final cut to see the result.")
    d.deleteLater()

def check_layers(rows):
    import creator
    if not isinstance(rows,list) or len(rows)>8:raise ValueError("Invalid layers.")
    out=[]
    for item in rows:
        if not isinstance(item,dict) or item.get("kind") not in KINDS:raise ValueError("Invalid layer type.")
        row=dict(item)
        for k,maxval in [("start",86400),("end",86400),("x",100),("y",100),("x2",100),("y2",100),("size",90),("gain",150)]:
            if type(row.get(k)) not in (int,float) or not 0<=row[k]<=maxval:raise ValueError("Invalid layer position.")
        if row["end"]<=row["start"] or row["size"]<10:raise ValueError("Check the time range and layer width.")
        if row["kind"] in ("Video inset","Music / sound"):
            file=Path(row["source"])
            exts={".wav",".mp3",".flac",".aac",".ogg",".m4a"} if row["kind"]=="Music / sound" else m.EXTS
            if not file.is_file() or file.suffix.lower() not in exts:raise ValueError("Choose a valid audio or video file.")
            row.update(source=str(file.resolve()),mtime=file.stat().st_mtime_ns)
        if row["kind"]=="Text":
            row["source"]=creator.clean(row.get("source",""))
            if not row["source"]:raise ValueError("Enter a text label.")
        out.append(row)
    return out

def add_layers(stages,args,fx,idx,duration,sound):
    for i,r in enumerate(fx.get("layers",[])):
        a,b=r["start"],min(duration,r["end"])
        if b<=a:continue
        w=max(32,int(fx["render_width"]*r["size"]/200)*2)
        h=max(24,int(fx["render_height"]*.055)*2)
        gate=f"between(t,{a},{b})"
        def axis(k,variable):
            return f"({variable})*({r[k]}+({r[k+'2']}-{r[k]})*clip((t-{a})/{b-a},0,1))/100"
        x,y=axis("x","W-w"),axis("y","H-h")
        name=r["source"]
        if r["kind"]=="Music / sound":
            args.extend(["-t",str(b-a),"-i",name])
            stages.append(f"[{idx}:a:0]aresample=48000,asetpts=PTS-STARTPTS,adelay={round(a*1000)}:all=1,volume={r['gain']/100},apad,atrim=end={duration}[added{i}]")
            stages.append(f"[outa][added{i}]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.96:latency=1[outa]" if sound else f"[added{i}]anull[outa]")
            idx+=1
            sound=True
        elif r["kind"]=="Text":
            tx,ty=axis("x","w-text_w"),axis("y","h-text_h")
            stages.append(f"[v]drawtext=font=Arial:expansion=none:text='{name}':fontcolor=white:fontsize={max(14,w//9)}:borderw=2:bordercolor=black:x='{tx}':y='{ty}':enable='{gate}'[v]")
        elif r["kind"]=="Video inset":
            args.extend(["-t",str(b-a),"-i",name])
            stages.extend([f"[{idx}:v:0]scale={w}:-2,setsar=1,setpts=PTS-STARTPTS+{a}/TB[pip{i}]",
                           f"[v][pip{i}]overlay=x='{x}':y='{y}':enable='{gate}':eof_action=pass[v]"])
            idx+=1
        else:
            cx,cy=axis("x","iw-ow"),axis("y","ih-oh")
            stages.extend([f"[v]split[under{i}][region{i}]",f"[region{i}]crop={w}:{h}:'{cx}':'{cy}',boxblur=5:3[blur{i}]",
                           f"[under{i}][blur{i}]overlay=x='{x}':y='{y}':enable='{gate}'[v]"])
    return sound,idx

def mute_cues(path,words,stop,progress):
    if not path.with_suffix(".srt").is_file():return path
    srt=path.with_suffix(".srt").read_text(encoding="utf-8-sig")
    phrases=[w.strip().casefold() for w in words.split(",") if w.strip()]
    def seconds(h,m,s,ms):return int(h)*3600+int(m)*60+int(s)+int(ms)/1000
    terms=[]
    for cue in re.split(r"\n\s*\n",srt):
        match=re.search(r"(\d+):(\d\d):(\d\d)[,.](\d\d\d)\s+-->\s+(\d+):(\d\d):(\d\d)[,.](\d\d\d)",cue)
        if match and any(word in cue[match.end():].casefold() for word in phrases):
            a,b=seconds(*match.groups()[:4]),seconds(*match.groups()[4:])
            terms.append(f"between(t,{a},{b})")
    if not terms:return path
    if len(terms)>300:raise ValueError("Too many matching captions. Split the video first.")
    out=path.with_name(path.stem+"_muted.mp4")
    if not out.exists():
        tmp=path.with_name(uuid.uuid4().hex+".mp4")
        try:
            m.encode(["-i",str(path),"-c:v","copy","-af","volume=0:enable='"+"+".join(terms)+"'","-c:a","aac",str(tmp)],m.probe(path)["duration"],progress,stop)
            tmp.rename(out)
        finally:tmp.unlink(missing_ok=True)
    if not out.with_suffix(".srt").exists():out.with_suffix(".srt").write_text(srt,encoding="utf-8")
    return out

def inspect_media(path,stop):
    meta=m.probe(path)
    notices=[]
    last=None
    black=frozen=count=0
    rate=min(3,max(.05,48/meta["duration"]))
    for buf in hud.blocks(["-i",str(path),"-an","-vf",f"fps={rate},scale=96:54,format=gray","-frames:v","64","-f","rawvideo"],96*54,stop):
        if len(buf)!=96*54:continue
        frame=np.frombuffer(buf,np.uint8)
        count+=1
        black+=int(frame.mean()<7)
        if last is not None:frozen+=int(cv2.mean(cv2.absdiff(frame,last))[0]<.8)
        last=frame
    if not count:notices.append("No preview frames")
    if black:notices.append(f"{black}/{count} dark samples")
    if frozen:notices.append(f"{frozen} repeated frame pairs")
    if not meta["audio"]:notices.append("No audio track")
    else:
        levels=hud.waveform(path,meta,stop)
        if not levels or max(levels)<24:notices.append("Audio appears silent")
    return f"{meta['width']} × {meta['height']}    {meta['duration']:.1f}s    {path.stat().st_size/1e6:.1f} MB\n"+("\n".join(notices) or "No issues in sampled frames or audio.")

def inspect_file(w):
    if w.task:return
    name,_=QFileDialog.getOpenFileName(w,"Check a video",str(w.export_dir),"Video (*.mp4 *.mkv *.mov *.webm)")
    if name:w.launch("inspect",lambda emit,stop:__import__("edit12").quality(Path(name),stop))

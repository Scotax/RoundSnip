"""Shared selection across recordings and optional spaced public releases."""
import os,time,datetime,re
from pathlib import Path

def next_release(rule,jobs,now):
    if not rule.get("first10"):return 0
    previous=[j["publish"] for j in jobs if j.get("channel")==rule["channel"] and j.get("publish") and j.get("state")!="Cancelled"]
    when=max(rule["first10"],int(now)+900,max(previous,default=0)+rule["gap10"]*60)
    day=lambda x:datetime.datetime.fromtimestamp(x).date()
    while sum(day(v)==day(when) for v in previous)>=rule["daily10"]:
        date=day(when)+datetime.timedelta(days=1)
        start=datetime.datetime.fromtimestamp(rule["first10"]).time()
        when=int(datetime.datetime.combine(date,start).timestamp())
    return when

def temperature(info):
    v=re.search(r"(\d+)°C",info or "")
    return int(v[1]) if v else None

def cooling(info,already):
    value=temperature(info)
    return value is not None and value>=(78 if already else 85)

def battery():
    if os.name!="nt":return False
    import ctypes
    raw=(ctypes.c_ubyte*12)()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(raw) and raw[0]==0)

def config(profile,on_battery=False):
    mode=profile.get("power")
    if mode in ("Extreme Low-End","Potato PC"):
        profile.update(skip_face=True,speed="Performance")
        if mode=="Extreme Low-End":profile.update(precision="Fast",face_motion=False,deep=False,compact_speech=True)
    elif mode=="Maximum Accuracy":
        profile.update(precision="Precision",deep=True,verify10=True,strict9=True,locate_hud=True)
    elif mode=="Battery Saver" and on_battery:
        profile.update(speed="Performance",precision="Fast",face_motion=False,compact_speech=True)
    return profile

def collect(paths,urls,folder,options,emit,stop):
    import intake
    from studio_media import Cancelled
    files=list(dict.fromkeys(Path(p).resolve() for p in paths))
    skipped=0
    for i,url in enumerate(urls):
        if stop.is_set():raise Cancelled()
        job=intake.job_for(url,folder,dict(options,sections9=False))
        emit("status",f"Collecting recordings   ·   {i+1} / {len(urls)}")
        try:
            result=intake.download(job,emit,stop)
            path=Path(result["path"]).resolve()
            if path not in files:files.append(path)
        except Cancelled:raise
        except (RuntimeError,OSError,ValueError):
            if stop.is_set():raise Cancelled()
            skipped+=1
    if not files:raise ValueError("No recording could be opened. Check the Links pack and source access.")
    return files,skipped

def dialog(w):
    if w.task:return w.note("Finish the active job first.")
    from PySide6.QtWidgets import (QDialog,QFormLayout,QLineEdit,QLabel,QPlainTextEdit,QPushButton,QFileDialog,
        QSpinBox,QCheckBox,QComboBox)
    import games,director,intake
    d=QDialog(w);d.resize(650,486);d.setWindowTitle("Autopilot  /  Best moments across recordings")
    form=QFormLayout(d);files=[]
    explanation=QLabel("Choose one total across all sources. Review the selected clips in the editor before exporting.")
    explanation.setWordWrap(True);form.addRow(explanation)
    local=QPushButton("Add files…");status=QLabel("No files selected")
    def add():
        selected,_=QFileDialog.getOpenFileNames(d,"Choose recordings","","Recordings (*.mp4 *.mkv *.webm *.mov *.avi *.m4v *.ts)")
        files.extend(x for x in selected if x not in files)
        status.setText(f"{len(files)} local recordings")
    local.clicked.connect(add);form.addRow(local,status)
    queued=QCheckBox("Include local and downloaded queue sources")
    form.addRow(queued)
    urls=QPlainTextEdit(w.link.text().strip());urls.setPlaceholderText("One YouTube, Twitch or Kick video link per line")
    urls.setMaximumHeight(110);form.addRow("Video links",urls)
    game=QComboBox();game.addItems(games.names());game.setCurrentText(games.AUTO);form.addRow("Game",game)
    prompt=QLineEdit(w.request8.text().strip() or "Best varied highlights")
    form.addRow("Find",prompt)
    count=QSpinBox();count.setRange(1,100);count.setValue(20);form.addRow("Clip limit",count)
    mixes=QCheckBox("Prepare a montage on export");mixes.setChecked(True);form.addRow(mixes)
    note=QLabel("Links download at the selected quality. Each input is scanned once. Your current project is saved before switching.")
    note.setWordWrap(True);form.addRow(note)
    start=QPushButton("Find moments");start.setObjectName("red");form.addRow(start)
    def run():
        inputs=list(files)
        if queued.isChecked():
            inputs.extend(j["path"] for j in w.studio.jobs if j.get("path") and not j.get("proxy9") and Path(j["path"]).is_file())
        links,_,invalid=intake.parse_many(urls.toPlainText(),set())
        if invalid or any("/playlist?" in url for url in links):
            return note.setText("Use individual supported video links. Remove invalid entries and playlists.")
        if not inputs and not links:return note.setText("Select recordings or enter video links.")
        recipe=director.parse(prompt.text())
        recipe.update(count=count.value(),valid=True)
        recipe["settings"].update(montage=mixes.isChecked())
        options=dict(w.studio.options(),**recipe["settings"])
        options.update(game=game.currentText())
        if recipe["game"]!=games.UNIVERSAL:options["game"]=recipe["game"]
        if set(recipe["events"])&{"Reaction","Funny"}:options["reaction"]=True
        if set(recipe["events"])&{"Clutch","Headshot"}:options["deep"]=True
        folder=w.export_dir
        d.accept()
        def work(emit,stop):
            sources,skipped=collect(inputs,links,folder,options,emit,stop)
            return sources,skipped,options,recipe
        w.launch("autopilot10",work)
    start.clicked.connect(run)
    d.exec()

def original_time(spans,elapsed):
    for a,b in spans:
        if elapsed<=b-a:return a+max(0,elapsed)
        elapsed-=b-a
    return spans[-1][1]

def compare(d,box,labels,files):
    from PySide6.QtMultimedia import QMediaPlayer,QVideoSink,QAudioOutput
    from PySide6.QtCore import Qt,QUrl,QTimer
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QPushButton,QSlider,QHBoxLayout,QLabel
    original,rendered,spans=files
    players=[]
    def display(label,frame):
        if not frame.isValid():return
        img=frame.toImage()
        if not img.isNull():label.setPixmap(QPixmap.fromImage(img).scaled(label.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
    for label,path in zip(labels,(original,rendered)):
        player=QMediaPlayer(d);sink=QVideoSink(player);player.setVideoSink(sink)
        sink.videoFrameChanged.connect(lambda frame,target=label:display(target,frame))
        if players:
            audio=QAudioOutput(player);audio.setVolume(.6);player.setAudioOutput(audio)
        label.setText("Opening video…")
        players.append(player)
    left,right=players
    controls=QHBoxLayout();box.addLayout(controls)
    play=QPushButton("Loading…");play.setEnabled(False);controls.addWidget(play)
    bar=QSlider(Qt.Horizontal);bar.setRange(0,1000);controls.addWidget(bar,1)
    total=sum(b-a for a,b in spans)
    def sync(force=False):
        if not right.duration():return
        f=right.position()/right.duration()
        pos=round(1000*original_time(spans,total*f))
        if force or abs(pos-left.position())>160:left.setPosition(pos)
        if not bar.isSliderDown():bar.setValue(round(1000*f))
    def seek(v):
        right.setPosition(round(right.duration()*v/1000));sync(True)
    bar.setEnabled(False)
    bar.sliderMoved.connect(seek)
    def toggle():
        if right.isPlaying():right.pause();left.pause()
        else:
            if right.position()>=right.duration()-100:seek(0)
            sync(True);left.play();right.play()
    play.clicked.connect(toggle)
    timer=QTimer(d);timer.timeout.connect(sync);timer.start(120)
    def state(_):
        play.setText("Pause" if right.isPlaying() else "Play together")
        if not right.isPlaying():left.pause()
    right.playbackStateChanged.connect(state)
    ready=set()
    def loaded(status,i):
        if status==QMediaPlayer.InvalidMedia:
            labels[i].setText("Preview unavailable")
            play.setEnabled(False)
            return
        if i in ready or status!=QMediaPlayer.LoadedMedia:return
        ready.add(i)
        players[i].pause()
        players[i].setPosition(round(spans[0][0]*1000) if i==0 else 1)
        if len(ready)==2:
            play.setText("Play together")
            play.setEnabled(True)
            bar.setEnabled(True)
    for i,(player,path) in enumerate(zip(players,(original,rendered))):
        player.mediaStatusChanged.connect(lambda status,n=i:loaded(status,n))
        player.setSource(QUrl.fromLocalFile(str(path)))
    box.addWidget(QLabel("Source muted   /   Rendered audio   ·   Slow motion can shift the action slightly."))
    d.exec()
    timer.stop()
    for player in players:player.stop();player.setSource(QUrl())
    d.deleteLater()

"""Persistent download, scan and export queue. All state changes happen on the GUI thread."""
from pathlib import Path
from time import monotonic
import hashlib
import json
import os
import uuid,time

from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QDesktopServices,QColor
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QTabWidget,QLabel,QPushButton,
    QComboBox,QCheckBox,QListWidget,QListWidgetItem,QWidget,QAbstractItemView,QFileDialog,
    QMessageBox,QSystemTrayIcon,QProgressBar,QFrame,QScrollArea,QLineEdit,QFormLayout)
import acceleration
import clipper
import editing
import automation
import updater,intake,games,game_lab,director,finishing
import creator,extensions,insights
from studio_media import clip_length,FF,EXTS,Layout,Cancelled,render_clip,output_path

def btn(label,fn,style="small"):
    b=QPushButton(label)
    b.setObjectName(style)
    b.setAutoDefault(False)
    b.clicked.connect(lambda _=False:fn())
    return b

def label(text,style="sub"):
    w=QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(True)
    w.setObjectName(style)
    return w

def row(layout,*items):
    line=QHBoxLayout()
    layout.addLayout(line)
    for w in items:
        if w is None:line.addStretch()
        else:line.addWidget(w)
    return line

def atomic(file,value):
    file.parent.mkdir(parents=True,exist_ok=True)
    tmp=file.with_name(uuid.uuid4().hex+".tmp")
    try:
        tmp.write_text(json.dumps(value,ensure_ascii=False,indent=1),encoding="utf8")
        tmp.replace(file)
    finally:
        tmp.unlink(missing_ok=True)

def fingerprint(path):
    s=path.stat()
    return str(path.resolve()).casefold(),s.st_size,s.st_mtime_ns

def source_folder(path,dest):
    token=hashlib.sha256(str(path.resolve()).casefold().encode()).hexdigest()[:6]
    return Path(dest)/(path.stem[:44].rstrip(" .")+" "+token)

def load_jobs(file):
    try:
        data=json.loads(file.read_text(encoding="utf8"))
        jobs=[j for j in data if isinstance(j,dict) and all(k in j for k in ("id","path","state","folder"))]
        for j in jobs:
            if j["state"] in ("Scanning","Rendering","Ready","Downloading","Review HD"):
                j.update(state="Pending" if j.get("url") and not j.get("path") else "Waiting",detail="Interrupted · restart from cached steps")
        return jobs
    except (OSError,TypeError,ValueError):
        return []

class QueueList(QListWidget):
    def __init__(self,control):
        super().__init__()
        self.control=control
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
    def dropEvent(self,event):
        super().dropEvent(event)
        self.control.reorder()

class Studio(QDialog):
    def __init__(self,win,task_cls,inspect):
        super().__init__(win)
        self.win=win
        self.task_cls=task_cls
        self.inspect=inspect
        self.setWindowTitle("RoundSnip   /   Studio")
        self.resize(938,678)
        self.setMinimumSize(820,548)
        self.feed_worker=None
        self.feed_next=0
        self.file=clipper.RUNTIME/"queue.json"
        self.jobs=load_jobs(self.file)
        self.work={}
        self.ready={}
        self.mode="Stopped"
        self.prefs=win.settings
        self.tray=QSystemTrayIcon(win.windowIcon(),self)
        self.tray.activated.connect(lambda *_:(win.showNormal(),win.raise_(),win.activateWindow()))
        self.layout_main=QVBoxLayout(self)
        self.layout_main.setContentsMargins(24,20,24,20)
        self.layout_main.setSpacing(12)
        self.tabs=QTabWidget()
        self.layout_main.addWidget(self.tabs,1)
        page=QWidget()
        self.tabs.addTab(page,"Queue")
        box=QVBoxLayout(page)
        box.setContentsMargins(0,14,0,0)
        box.setSpacing(11)
        self.status=label("","title")
        self.status.setWordWrap(False)
        row(box,self.status,None,btn("Schedule",lambda:intake.schedule(self),"flat"),btn("Add files",self.add,"outline"),
            btn("Add links",lambda:intake.bulk(self),"outline"),btn("Start queue",self.start,"red"))
        self.hint=label("Drag to reorder. Each recording gets a separate folder under the selected export folder.")
        box.addWidget(self.hint)
        self.offset9=0
        self.page9=label("")
        row(box,btn("‹ Prev",lambda:self.page_jobs(-1)),self.page9,btn("Next ›",lambda:self.page_jobs(1)),None,
            btn("Estimate link",lambda:__import__("selective").estimate(self)),btn("Review HD sections",self.review_hd,"outline"))
        self.list=QueueList(self)
        self.list.itemDoubleClicked.connect(lambda _:self.review())
        box.addWidget(self.list,1)
        self.info=label("Select a job to see its details.")
        self.list.currentRowChanged.connect(self.details)
        row(box,self.info,None,btn("Prioritize",self.prioritize),btn("Queue estimate",self.estimate),btn("Recycle download…",self.recycle))
        row(box,btn("Pause all",self.pause),btn("Pause / resume",lambda:intake.toggle(self)),btn("Settings",lambda:intake.configure(self)),btn("Cancel",self.cancel),btn("Retry",self.retry),
            btn("Clear finished",self.clear),None,btn("Edit source",self.edit),btn("Review",self.review,"outline"))
        self.device=QComboBox()
        self.device.addItems(["Auto","NVIDIA","AMD","Intel","CPU"])
        self.device.setCurrentText(self.prefs.value("engine","Auto",type=str))
        acceleration.choice=self.device.currentText()
        self.device.currentTextChanged.connect(self.set_device)
        self.hardware=label("Testing encoder…","good")
        self.retry_box=self.check("retry","Retry failures",True)
        self.parallel=self.check("parallel","Parallel processing",True)
        self.alerts=self.check("alerts","Notify",True)
        row(box,label("Encoder"),self.device,self.hardware,None,self.parallel,self.retry_box,self.alerts)
        self.bottom=label("Closing this panel keeps the queue running.")
        self.preferences()
        self.automate()
        self.updates()
        import topics10
        self.posts_tab=self.tabs.count()
        self.form=self.page("Post details")
        self.form.addRow(label("Automatic topic, title & description","title"))
        self.toggle("copy10","Save editable .post.txt and .post.json files beside every export",True)
        self.select("copy_language","Writing language",topics10.LANGUAGES)
        self.select("copy_tone","Voice",topics10.TONES)
        self.text_field("copy_brand","Channel name",48)
        self.text_field("copy_footer","Description footer or link",320)
        self.toggle("covers10","Create three thumbnail choices from different frames")
        self.form.addRow(btn("Review an export’s details…",lambda:topics10.edit_dialog(self),"primary"))
        self.form.addRow(label("Local suggestions include five alternative titles, tags, a playlist and a comment idea. No transcript or path is included. Review the result before sharing. YouTube uploads are controlled separately."))
        self.system()
        self.form=self.page("Sources")
        self.form.addRow(label("Link downloads","title"))
        self.toggle("sections9","Scan 480p first and review HD sections before downloading")
        self.select("day_limit","Daytime speed 07–23",["Inherit","1M","2M","5M","10M","20M"])
        self.select("quality","Maximum quality",["1080p","720p","480p","1440p","2160p"])
        self.select("bandwidth","Speed limit (MB/s)",["Unlimited","1M","2M","5M","10M","20M"])
        self.text_field("window","Download range (optional)",40)
        self.fields["window"].setPlaceholderText("00:02:00-00:05:30 · clear for entire videos")
        self.select("workers","Concurrent stages",["3","2","1"])
        self.select("retry_limit","Retries per job",["1","2","3"])
        self.toggle("channel_learning","Use saved rankings named after the channel")
        self.toggle("by_game","Group new exports by detected game")
        self.toggle("organize","Organize queue exports by channel and date",True)
        self.form.addRow(btn("Import links or playlists",lambda:intake.bulk(self),"outline"))
        self.form.addRow(btn("Queue channel archive…",lambda:intake.archive(self),"outline"))
        self.form.addRow(btn("Channel monitoring and streamer profiles",lambda:intake.sources(self),"outline"))
        self.form.addRow(label("Public YouTube and Kick recordings only. Keep the app open for scheduled work. Links, job settings and history are stored on this device."))
        row(self.layout_main,self.bottom,btn("Back to editor",self.hide,"outline")).setStretch(0,1)
        self.pulse=QTimer(self)
        self.pulse.timeout.connect(self.refresh_active)
        self.pulse.start(1000)
        self.pulse.timeout.connect(self.tick)
        self.hardware_task=None
        self.refresh()
        QTimer.singleShot(0,self.detect)

    def detect(self):
        if self.hardware_task:return
        worker=self.task_cls(lambda emit,stop:acceleration.pick(FF))
        self.hardware_task=worker
        def done():
            self.hardware.setText(worker.result or "CPU")
            self.hardware_task=None
            worker.deleteLater()
        worker.finished.connect(done)
        worker.start()

    def set_device(self,text):
        self.prefs.setValue("engine",text)
        acceleration.choice=text
        acceleration.disabled.clear()
        acceleration.last_error=""
        self.detect()

    def check(self,key,title,default=False):
        w=QCheckBox(title)
        w.setChecked(self.prefs.value(key,default,type=bool))
        w.toggled.connect(lambda value:self.prefs.setValue(key,value))
        return w

    def open_page(self,index=0):
        self.refresh()
        self.tabs.setCurrentIndex(index)
        self.show()
        self.raise_()
        self.activateWindow()

    def save(self):
        try:atomic(self.file,self.jobs)
        except OSError as exc:self.bottom.setText(f"Could not save the queue. {exc}")
        self.refresh()

    def page_jobs(self,delta):
        self.offset9=max(0,min(max(0,(len(self.jobs)-1)//100)*100,self.offset9+delta*100))
        self.list.clear()
        self.refresh()

    def review_hd(self):
        job=self.selected()
        if not job or job["state"]!="Review HD":
            return self.bottom.setText("Choose a job marked Review HD after the 480p scan.")
        __import__("selective").preview(self,job)

    def reorder(self):
        start=self.offset9
        order={self.list.item(i).data(Qt.UserRole):i for i in range(self.list.count())}
        self.jobs[start:start+100]=sorted(self.jobs[start:start+100],key=lambda j:order.get(j["id"],100))
        self.save()

    def selected(self):
        i=self.list.currentRow()
        return self.jobs[self.offset9+i] if i>=0 and self.offset9+i<len(self.jobs) else None

    def details(self,*_):
        j=self.selected()
        if j:
            self.info.setText((j.get("detail") or j["folder"])[-200:])
            self.info.setToolTip(j["path"]+"\n"+j["folder"])

    def refresh_active(self):
        if self.isVisible() and self.work:self.refresh()

    def refresh(self):
        self.offset9=min(self.offset9,max(0,(len(self.jobs)-1)//100)*100)
        visible=self.jobs[self.offset9:self.offset9+100]
        self.page9.setText(f"{self.offset9+1 if visible else 0} – {self.offset9+len(visible)} of {len(self.jobs)}")
        if self.list.count()!=len(visible):
            self.list.clear()
            for j in visible:self.list.addItem(QListWidgetItem())
        for i,j in enumerate(visible):
            data=self.work.get(j["id"])
            state=j["state"]
            suffix=j.get("summary","")
            if j.get("retry_at",0)>time.time():suffix=f"Retry in {int(j['retry_at']-time.time())+1}s"
            if data:
                pct=data["pct"]
                remaining=(monotonic()-data["start"])*(100-pct)/max(pct,1)
                eta=f"   ~{int(remaining)//60}:{int(remaining)%60:02d} left" if 2<pct<100 else ""
                suffix=f"{pct}%{eta}"
            item=self.list.item(i)
            item.setData(Qt.UserRole,j["id"])
            title=j.get("title") or (Path(j["path"]).name if j["path"] else j.get("url",""))
            game=j.get("detected") or j.get("options",{}).get("game","")
            display=f"{self.offset9+i+1:02}     {state}     ·     {title[:48]}     ·     {game}     {suffix}"
            if item.text()!=display:item.setText(display)
            item.setToolTip((j.get("url") or j["path"])+"\n"+j.get("detail",""))
            light=self.fields["theme"].currentText()=="Light"
            colors=({"Done":"#137356","Failed":"#ac3028","Downloading":"#264cb0"} if light else
                    {"Done":"#87e6bc","Failed":"#ff9789","Downloading":"#88c5ff","Paused":"#e7c377","Cancelled":"#91939f"})
            color=QColor(colors.get(state,"#202434" if light else "#f2f2f5"))
            if item.foreground().color()!=color:item.setForeground(color)
        done=sum(j["state"]=="Done" for j in self.jobs)
        self.status.setText(f"{self.mode}   ·   {done}/{len(self.jobs)} complete")
        if not self.jobs:self.info.setText("Add recordings to scan and export them automatically.")
        elif self.list.currentRow()<0:self.info.setText("Select a job for settings or details. Drag to reorder.")
        else:self.details()
        if acceleration.last_error:
            self.hardware.setToolTip(acceleration.last_error)
            self.hardware.setText("CPU fallback")
        if hasattr(self.win,"queue_btn"):
            pending=sum(j["state"] in ("Pending","Waiting","Ready","Scanning","Rendering","Downloading","Paused") for j in self.jobs)
            self.win.queue_btn.setText("Queue"+(f"  {pending}" if pending else ""))

    def add_and_show(self):
        self.open_page(0)
        self.add()

    def add(self):
        paths,_=QFileDialog.getOpenFileNames(self,"Queue recordings",str(Path.home()/"Videos"),
            "Recordings (*.mp4 *.mkv *.webm *.mov *.ts *.m4v)")
        self.enqueue(paths)

    def preferences(self):
        self.fields={}
        self.form=self.page("Detection")
        self.toggle("repair12","Check gaps for missed highlights · recovered results need review",True)
        self.toggle("sequence12","Keep the setup, action and reaction together",True)
        self.toggle("index12","Remember cuts in the local AI Studio library",True)
        self.toggle("words12","Include recognized speech in local library searches",False)
        self.toggle("verify10","Verify HUD counters, ownership and game-specific events",True)
        self.toggle("align10","Match reaction delay and extend the ending when needed",True)
        self.form.addRow(label("Find highlights","title"))
        self.select("game","Recording",["VALORANT",*[n for n in games.names() if n!="VALORANT"]])
        self.form.addRow(btn("Game library and HUD examples",lambda:game_lab.open_lab(self.win),"outline"))
        self.form.addRow(label("Only VALORANT and Apex have native game detectors. Auto uses filenames and saved HUD examples, then Universal activity detection. Other profiles can learn icons from a paused recording. Team counts and reactions are estimates."))
        self.select("precision","Activity scan",["Adaptive","Balanced","Fast","Precision"])
        self.toggle("mixed","Find game changes using two repeated Game HUD example matches")
        self.toggle("locate_hud","Suggest HUD regions from persistent edges · slower on long videos")
        self.toggle("strict9","Hold unconfirmed event icons for review",True)
        self.toggle("extend9","Keep delayed reactions and finish subtitle cues",True)
        self.form.addRow(label("Adaptive checks up to 24 detail windows based on recording length. Mixed mode uses activity detection with your saved HUD profiles."))
        self.select("cut_mode","Clip timing",games.precision.MODES)
        self.select("evidence_floor","Minimum evidence",["0 · all","35 · some","50 · supported","70 · strong","85 · very strong"])
        self.form.addRow(label("Fast samples two frames per second. Balanced verifies up to five promising activity windows. Precision checks up to 36 at higher resolution. Gaming and Performance use the fast pass."))
        self.select("floor","Minimum highlight score",["0 · all","40 · interesting","55 · strong","70 · best","80 · exceptional","90 · rare"])
        self.toggle("dedup","Skip repeated plays in the initial selection",True)
        self.toggle("quiet","Leave low-activity screens unchecked",True)
        self.toggle("speech","Index dialogue from a matching SRT or the local Captions pack")
        self.toggle("face_motion","Look for facecam movement near highlights")
        self.toggle("adapt","Use my personal ranking model")
        self.toggle("per_game","Keep separate ranking preferences for each game")
        self.text_field("taste","Viewer / streamer profile",48)
        self.form.addRow(btn("Review highlights and teach preferences",lambda:(self.hide(),self.win.review_highlights())))
        self.toggle("fails","VALORANT · suggest loud fights ending in a death for review")
        self.toggle("skip_face","Gameplay only · skip face detection")
        self.select("reaction_track","Reaction audio",["Mix / first track","Second track","Third track"])
        self.toggle("deep","Detailed HUD and sound analysis",False)
        self.form.addRow(label("Optional second pass for headshot and clutch cues, kill medals, sound peaks and player names. It takes longer on the first scan."))
        self.player=QLineEdit(self.prefs.value("profile/player","",type=str))
        self.player.setPlaceholderText("Exact in-game name without #tag")
        self.player.setMaxLength(25)
        self.player.textChanged.connect(lambda text:self.prefs.setValue("profile/player",text))
        self.fields["player"]=self.player
        self.form.addRow("Player name",self.player)
        self.form.addRow(label("Name matching adds suggestions for review. A missed match never deletes your other kills. Automatic replay detection still works with this field empty."))
        self.toggle("confident","Exclude uncertain suggestions from automatic exports")
        self.form.addRow(label("Detection settings apply when you open a recording or add a queue job. Reopen an existing recording to rescan."))
        self.form=self.page("Editing")
        self.form.addRow(label("Export style","title"))
        self.select("format","Canvas",["9:16","4:5","1:1","Original landscape"])
        self.styles=QComboBox()
        self.styles.addItems(creator.STYLES)
        self.form.addRow(self.styles,btn("Apply style",self.style_apply))
        self.form.addRow(btn("Import style…",lambda:self.share_style(False)),btn("Export style…",lambda:self.share_style(True)))
        self.toggle("story","Story cut · intro title, shorter waits and round result")
        self.toggle("counter","Animated elimination counter")
        self.toggle("dynamic","Close up on facecam after the last elimination")
        self.toggle("duck","Lower game sound while a separate mic track is active")
        self.toggle("blur","Blur the inset area throughout the clip")
        self.toggle("guides","Show safe margins in the editor only")
        self.text_field("brand","Watermark",36)
        self.fields["brand"].setPlaceholderText("Use {game} to insert the detected game")
        self.toggle("safe9","Move animated captions away from the camera and known HUD areas",True)
        self.select("variants9","Also export",["Single version","Square","Landscape","Square and landscape"])
        self.select("duration9","Maximum per clip",["Original","15 s","30 s","45 s","60 s","90 s"])
        self.select("naming","Filenames",["Default","Round first","Compact","Auto title"])
        self.toggle("zoom","Punch in around kills")
        self.toggle("smooth","Ease zoom in and out around marked events")
        self.toggle("smartframe","Bias vertical crop toward motion on activity clips")
        self.toggle("denoise","Reduce steady background noise in the mix")
        self.select("privacy","Blur output corner",["Off","Upper left","Upper right","Lower left","Lower right"])
        self.text_field("censor","Hide caption words",140)
        self.fields["censor"].setPlaceholderText("Words to mask, separated by commas")
        self.toggle("mute_cues","Mute the full mix during matching captions · keeps original file")
        self.toggle("slow","Slow the last kill in multikill clips to ⅔ speed")
        self.toggle("track","Follow the face within the camera box")
        self.select("voice13","Voice over game sound",["Editor mix","Second track","Third track"])
        self.toggle("clear13","Reduce low rumble and tame voice peaks in the mix")
        self.select("words13","Target words per subtitle",["Original","3","5","7"])
        self.toggle("captions","Transcribe the exported mix into a local SRT file")
        self.toggle("animated","Burn animated captions into an extra MP4 · needs Captions")
        self.select("language","Caption language",list(finishing.LANGS))
        self.form.addRow(btn("Turn captions and cue muting off",lambda:self.set_options(dict(captions=False,animated=False,mute_cues=False))))
        self.form.addRow(btn("Edit SRT and render a new version",lambda:(self.hide(),finishing.transcript_dialog(self.win))))
        self.toggle("thumb","Save a JPEG thumbnail beside each clip")
        self.toggle("kit","Creator kit · cover image, title, description and tags")
        self.select("grade","Color",["Original",*finishing.GRADES])
        self.toggle("fade","Fade in and out at each clip boundary")
        self.toggle("level10","Level the final mix and limit peaks")
        self.form.addRow(label("AI Studio finishing","title"))
        self.toggle("hook12","Use a context-aware opening label")
        self.toggle("stats12","Show verified health and ammunition readings")
        self.toggle("pulse12","Highlight flash on the action")
        self.select("strength12","Effect intensity",["60%","25%","40%","80%","100%"])
        self.toggle("blur12","Blend frames for motion blur")
        self.toggle("echo12","Compress and filter voice audio")
        self.toggle("replay12","Append an instant replay")
        self.toggle("freeze12","Hold the key frame at the end")
        self.toggle("loop12","End on a preview of the opening")
        self.toggle("caption_clean12","Clean filler words and repeated words from subtitles")
        self.text_field("terms12","Caption corrections",420)
        self.fields["terms12"].setPlaceholderText("jayt=Jett, van doll=Vandal")
        self.text_field("sting12","Effect sound",480)
        def fx_pick():
            path,_=QFileDialog.getOpenFileName(self,"Choose a short effect","","Sounds (*.wav *.mp3 *.ogg *.m4a *.aac *.flac)")
            if path:self.fields["sting12"].setText(path)
        self.form.addRow(btn("Choose effect…",fx_pick),btn("Clear effect",self.fields["sting12"].clear))
        self.toggle("sfx10","Add a soft two-note cue at the highlight")
        self.text_field("intro10","Opening text",36)
        self.text_field("outro10","Closing text",36)
        self.text_field("music","Soundtrack",480)
        self.form.addRow(btn("Choose audio…",self.pick_music),btn("Clear music",self.fields["music"].clear))
        self.select("music_gain","Music gain",["15%","5%","10%","25%","40%","65%","100%"])
        self.toggle("continuous","Continuous music on the montage instead of individual cuts")
        self.toggle("beat","Snap montage cuts to detected music beats")
        self.text_field("music_offset","Montage music start (s)",8)
        self.text_field("narration","Montage voiceover",480)
        self.form.addRow(btn("Choose voiceover…",self.voice),btn("Clear voiceover",self.fields["narration"].clear))
        self.text_field("voice_delay","Voiceover delay (s)",8)
        self.select("voice_gain","Voice gain",["100%","75%","50%","25%","125%","150%"])
        self.form.addRow(label("Montage tracks need at least two cuts and montage export. Beat mode may shorten the tail of a cut. Check the final file before sharing."))
        self.form.addRow(label("Play the exported file to see effects. The editor shows source timing and the vertical layout."))
        self.form.addRow(label("Apply on the next scan","title"))
        self.toggle("approach","Find a quieter approach 4–13 seconds before the first kill")
        self.toggle("silence","Remove long quiet pauses between fights")
        self.toggle("reaction","Boost clips with loud post-kill reactions in the ranking")
        self.toggle("wave","Show the audio waveform on the timeline")
        self.presets=QComboBox()
        self.presets.setEditable(True)
        self.presets.addItems(self.prefs.value("presets/names",[],type=list))
        self.presets.lineEdit().setPlaceholderText("Name this preset")
        self.form.addRow("Presets",self.presets)
        buttons=QHBoxLayout()
        buttons.addWidget(btn("Save current",self.save_preset))
        buttons.addWidget(btn("Load preset",self.load_preset))
        self.form.addRow(buttons)

    # Allow only presentation choices in shareable styles. Local paths, free text,
    # monitoring preferences, queue actions and download settings stay private.
    def style_data(self,data=None):
        keys=("format","story","counter","dynamic","duck","blur","guides","zoom","slow","track",
              "captions","animated","language","thumb","kit","grade","fade","music_gain")
        if data is None:
            opts=self.options()
            return {"roundsnip_style":1,"settings":{k:opts[k] for k in keys}}
        if not isinstance(data,dict) or data.get("roundsnip_style")!=1:raise ValueError
        settings=data.get("settings")
        if not settings or not isinstance(settings,dict):raise ValueError
        for key,value in settings.items():
            if key not in keys:raise ValueError
            ctrl=self.fields[key]
            if isinstance(ctrl,QCheckBox):
                if type(value)!=bool:raise ValueError
            elif not isinstance(value,str) or ctrl.findText(value,Qt.MatchExactly)<0:raise ValueError
        return settings

    def share_style(self,export):
        try:
            if export:
                name,_=QFileDialog.getSaveFileName(self,"Export editing style","RoundSnip-style.json","Editing style (*.json)")
                if name:
                    atomic(Path(name),self.style_data())
                    self.bottom.setText("Style saved without recordings, paths or watermark text.")
            else:
                name,_=QFileDialog.getOpenFileName(self,"Import editing style","","Editing style (*.json)")
                if not name:return
                path=Path(name)
                if path.stat().st_size>16000:raise ValueError
                values=self.style_data(json.loads(path.read_text(encoding="utf-8-sig")))
                changed={k:v for k,v in values.items() if v!=self.options().get(k)}
                if not changed:return self.bottom.setText("You already use these settings.")
                names={"kit":"Creator kit","thumb":"Thumbnail","dynamic":"Facecam close-up","duck":"Audio ducking"}
                summary="\n".join(names.get(k,k.replace("_"," ").capitalize())+"   ·   "+("On" if v is True else "Off" if v is False else v) for k,v in changed.items())
                if QMessageBox.question(self,"Apply these style changes?",summary)==QMessageBox.Yes:
                    self.set_options(changed)
                    self.bottom.setText("Editing style applied. Save a preset to reuse it.")
        except (ValueError,RecursionError,OSError) as exc:
            self.bottom.setText("Unable to save the style." if export else "Choose a valid RoundSnip style JSON file.")

    def save_preset(self):
        name=self.presets.currentText().strip()
        if not name or "/" in name or "\\" in name:return
        if self.presets.findText(name)<0:self.presets.addItem(name)
        self.prefs.setValue("presets/names",[self.presets.itemText(i) for i in range(self.presets.count())])
        self.prefs.setValue("presets/"+name+"/settings",json.dumps(self.options()))
        self.bottom.setText("Saved "+name)

    def automate(self):
        self.form=self.page("Automation")
        self.intake=automation.Intake()
        self.extra12={}
        self.previous=None
        self.gpu_task=None
        self.gpu=""
        self.ticks=0
        self.usage=label("","good")
        self.form.addRow(self.usage)
        self.form.addRow(label("Watch for new recordings","title"))
        default=str(Path.home()/"Videos"/"NVIDIA"/"Valorant")
        self.watch_path=QLineEdit(self.prefs.value("watch/folder",default,type=str))
        self.watch_path.setReadOnly(True)
        self.form.addRow(btn("Choose folder…",self.pick_watch),self.watch_path)
        self.watch=self.check("watch/enabled","Automatically queue and export new videos while RoundSnip is open")
        self.watch.toggled.connect(self.reset_watch)
        self.form.addRow(self.watch)
        self.watch_note=label("")
        self.form.addRow(self.watch_note)
        self.text_field("more12","Other folders",1200)
        self.fields["more12"].setPlaceholderText("Additional recording folders separated by |")
        def add_folder():
            path=QFileDialog.getExistingDirectory(self,"Another recording folder")
            if path:
                f=self.fields["more12"]
                f.setText("|".join(dict.fromkeys([*filter(None,f.text().split("|")),path])))
        self.form.addRow(btn("Add watch folder…",add_folder))
        self.select("hours12","Run queue",["Any time","Overnight 22–07","Daytime 07–22"])
        self.select("daily12","Completed jobs per day",["Unlimited","5","10","25","50","100"])
        self.reset_watch()
        self.form.addRow(label("Finishing","title"))
        from workspace import PICKS
        self.form.addRow(label("AI Director","title"))
        self.text_field("local_model","Optional local language model",90)
        self.text_field("vision9","Optional local vision model",90)
        self.select("model_port","Local server port",["11434","1234","8080"])
        self.form.addRow(label("If you run a local chat completions server, enter its model name to show a rewrite button in Auto edit. Only your typed request is sent to 127.0.0.1 when you click it. Leave blank for the offline parser."))
        self.text_field("recipe","Queue auto edit",450)
        self.form.addRow(btn("Clear queue recipe",self.fields["recipe"].clear))
        self.form.addRow(label("Example • Top 3 highlights with zoom and titles. This overrides auto selection for new jobs."))
        self.select("picks","Auto selection",PICKS)
        self.form.addRow(label("Applies to the queue and Create highlights. With Keep checklist, Create highlights picks the top three per recording. Under 60 s uses source time before effects."))
        self.form.addRow(btn("Learn editing defaults from current selections",self.learn_style))
        self.toggle("learned","Use learned lead-in and ending for story cuts")
        self.toggle("montage","Also make a montage of the selected clips")
        self.form.addRow(label("The editor combines checked clips in list order. The queue creates one montage per recording."))
        self.toggle("personal","Use my learned preferences when I click Rank")
        self.form.addRow(btn("Learn from the current checklist",self.train))
        self.form.addRow(label("Use checked and unchecked clips as examples. Only numeric weights are saved locally."))
        self.off=QCheckBox("Offer to shut down Windows after this queue finishes")
        self.form.addRow(self.off)
        self.form.addRow(label("One batch only. Requires confirmation at the end."))

    def pick_watch(self):
        p=QFileDialog.getExistingDirectory(self,"Watch for new recordings",self.watch_path.text())
        if p:
            self.watch_path.setText(p)
            self.prefs.setValue("watch/folder",p)
            self.reset_watch()

    def updates(self):
        self.updater_task=None
        form=self.page("Updates")
        form.addRow(label("RoundSnip   "+updater.VERSION,"title"))
        form.addRow(label("Use a public GitHub repository you trust. Leave this field empty for local-only use. Updates are downloaded as ZIP files. Extract and run Setup to install a new version."))
        self.repo=QLineEdit(self.prefs.value("release/repo","",type=str))
        self.repo.setPlaceholderText("owner/repository")
        form.addRow("Release source",self.repo)
        self.auto_update=self.check("release/auto","Check at startup and download newer Windows builds")
        self.repo.textChanged.connect(self.source_changed)
        form.addRow(self.auto_update)
        form.addRow(btn("Check for updates",self.check_now,"outline"))
        self.update_info=label("No channel configured." if not self.repo.text() else "Ready to check.")
        form.addRow(self.update_info)
        self.show_download=btn("Open downloads",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(clipper.RUNTIME/"updates"))))
        self.show_download.setEnabled((clipper.RUNTIME/"updates").exists())
        form.addRow(self.show_download)
        if self.auto_update.isChecked() and self.repo.text():QTimer.singleShot(1500,self.check_now)

    def source_changed(self,value):
        self.auto_update.setChecked(False)
        self.prefs.setValue("release/repo",value.strip())

    def check_now(self):
        if self.updater_task:return
        repo=self.repo.text().strip()
        self.update_info.setText("Checking release files…")
        task=self.task_cls(lambda _,stop:updater.latest(repo,stop))
        self.updater_task=task
        def complete():
            self.update_info.setText(task.problem or ("Verified "+task.result.name if task.result else "Up to date."))
            if task.result:
                self.show_download.setEnabled(True)
                self.win.note("Update ready · Studio → Updates")
            self.updater_task=None
            task.deleteLater()
        task.finished.connect(complete)
        task.start()

    def reset_watch(self,*_):
        self.intake=automation.Intake()
        self.watch_note.setText("Watching is off.")
        self.poll_folder()

    def poll_folder(self):
        if not self.watch.isChecked():return
        try:
            path=Path(self.watch_path.text())
            if not path.is_dir():
                self.watch_note.setText("Choose an existing recordings folder.")
                return
            if path.resolve()==self.win.export_dir.resolve() or path.resolve().is_relative_to(self.win.export_dir.resolve()):
                self.watch_note.setText("Choose a watch folder outside the export folder.")
                return
            incoming=list(self.intake.poll(path))
            for entry in dict.fromkeys(self.fields["more12"].text().split("|")):
                if not entry.strip():continue
                extra=Path(entry.strip()).resolve()
                if not extra.is_dir() or extra==path.resolve() or extra.is_relative_to(self.win.export_dir.resolve()):continue
                if extra not in self.extra12:self.extra12[extra]=automation.Intake()
                incoming.extend(self.extra12[extra].poll(extra))
            self.watch_note.setText(f"Watching for new files · {len(self.intake.waiting)} settling. Files must stay unchanged for 30 seconds.")
            if incoming and self.enqueue(incoming) and self.mode=="Stopped":self.start()
        except OSError as exc:self.watch_note.setText(str(exc))

    def train(self):
        try:
            n=automation.train([c for r in self.win.records for c in r.clips])
            self.fields["personal"].setChecked(True)
            self.bottom.setText(f"Learned ranking weights from {n} clips.")
        except ValueError as exc:self.bottom.setText(str(exc))

    def tick(self):
        self.ticks+=1
        if self.ticks%3==1:
            was_held=getattr(self,"hold_links",False) or getattr(self,"pause9",False)
            full=(self.fields["fullscreen"].isChecked() or self.fields["hold_links"].isChecked() or self.fields["pause9"].isChecked() or self.fields["power"].currentText()=="Gaming Shield") and automation.fullscreen()
            self.auto_gaming=self.fields["fullscreen"].isChecked() and full
            self.hold_links=self.fields["hold_links"].isChecked() and full
            self.pause9=(self.fields["pause9"].isChecked() or self.fields["power"].currentText()=="Gaming Shield") and full
            self.set_gaming()
            if was_held and not self.pause9 and self.mode=="Running":self.pump()
        intake.tick(self)
        if self.mode=="Running" and any(j.get("retry_at") and j["retry_at"]<=time.time() and j["state"] in ("Pending","Ready","Waiting") for j in self.jobs):self.pump()
        if self.ticks%5==0:
            self.poll_folder()
            if self.mode=="Running" and getattr(self,"wait12",False):self.pump()
        if self.ticks%300==1 and not self.work and not self.win.task:
            if self.fields["sweep9"].isChecked():__import__("control9").sweep()
            limit=self.fields["cache"].currentText()
            if limit!="Unlimited":
                try:insights.cleanup(int(limit.split()[0]),True)
                except OSError:pass
        if not self.isVisible() and not (self.mode=="Running" and self.fields["cool10"].isChecked()):return
        stats,self.previous=automation.resources(self.previous)
        self.usage.setText(stats+"    "+self.gpu)
        if self.tabs.currentIndex()==0:
            self.hint.setText("Drag to reorder. Each recording gets its own folder.     "+self.usage.text())
        if self.ticks%5==1 and not self.gpu_task:
            worker=self.task_cls(lambda *_:automation.gpu_load())
            self.gpu_task=worker
            def finished():
                self.gpu=worker.result or ""
                self.gpu_task=None
                held=getattr(self,"hot10",False)
                self.hot10=self.fields["cool10"].isChecked() and __import__("autopilot").cooling(self.gpu,held)
                if held and not self.hot10 and self.mode=="Running":self.pump()
                worker.deleteLater()
            worker.finished.connect(finished)
            worker.start()

    def load_preset(self):
        name=self.presets.currentText().strip()
        values=json.loads(self.prefs.value("presets/"+name+"/settings","{}",type=str))
        for k,v in values.items():
            w=self.fields.get(k)
            if isinstance(w,QComboBox):w.setCurrentText(v)
            elif isinstance(w,QLineEdit):w.setText(v)
            elif isinstance(w,QCheckBox):w.setChecked(v)
        self.bottom.setText("Loaded "+name if values else "Select a saved preset.")

    def page(self,title):
        area=QScrollArea()
        area.setWidgetResizable(True)
        content=QWidget()
        area.setWidget(content)
        self.tabs.addTab(area,title)
        form=QFormLayout(content)
        form.setContentsMargins(12,22,18,14)
        form.setVerticalSpacing(13)
        form.setHorizontalSpacing(24)
        return form

    def toggle(self,key,title,default=False):
        w=self.check("profile/"+key,title,default)
        self.fields[key]=w
        self.form.addRow(w)
        return w

    def select(self,key,title,items):
        w=QComboBox()
        w.addItems(items)
        w.setCurrentText(self.prefs.value("profile/"+key,items[0],type=str))
        w.currentTextChanged.connect(lambda text:self.prefs.setValue("profile/"+key,text))
        self.form.addRow(title,w)
        self.fields[key]=w
        return w

    def set_options(self,values):
        for k,v in values.items():
            w=self.fields.get(k)
            if isinstance(w,QComboBox):w.setCurrentText(v)
            elif isinstance(w,QLineEdit):w.setText(v)
            elif isinstance(w,QCheckBox):w.setChecked(bool(v))

    def text_field(self,key,title,length):
        w=QLineEdit(self.prefs.value("profile/"+key,"",type=str))
        w.setMaxLength(length)
        w.textChanged.connect(lambda text:self.prefs.setValue("profile/"+key,text))
        self.fields[key]=w
        self.form.addRow(title,w)

    def voice(self):
        name,_=QFileDialog.getOpenFileName(self,"Add voiceover",str(Path.home()/"Music"),"Audio (*.wav *.mp3 *.m4a *.flac *.ogg *.aac)")
        if name:self.fields["narration"].setText(name)

    def pick_music(self):
        name,_=QFileDialog.getOpenFileName(self,"Choose local music",str(Path.home()/"Music"),"Audio (*.wav *.mp3 *.m4a *.flac *.ogg *.aac)")
        if name:self.fields["music"].setText(name)

    def style_apply(self):
        values=creator.STYLES[self.styles.currentText()]
        self.set_options({key:values.get(key,False) for key in creator.STYLING})
        self.bottom.setText("Applied "+self.styles.currentText()+" to future exports.")

    def learn_style(self):
        import statistics
        from studio_media import clip_marks
        clips=[c for r in self.win.records for c in r.clips if c["checked"] and clip_marks(c)]
        if not clips:
            self.bottom.setText("Select at least one clip with events.")
            return
        lead=statistics.median(clip_marks(c)[0]-c["start"] for c in clips)
        tail=statistics.median(c["end"]-clip_marks(c)[-1] for c in clips)
        self.prefs.setValue("learn/lead",max(1,min(15,lead)))
        self.prefs.setValue("learn/tail",max(1,min(12,tail)))
        self.fields["learned"].setChecked(True)
        opts=self.options()
        self.bottom.setText(f"Learned story timing · {opts['lead']:.1f} s before / {opts['tail']:.1f} s after.")

    def system(self):
        self.system_tab=self.tabs.count()
        self.form=self.page("System")
        self.form.addRow(label("Playback and processing","title"))
        self.select("power","Processing mode",["Custom","Potato PC","Gaming","Balanced","Turbo","Overnight","Extreme Low-End","Maximum Accuracy","Battery Saver","Auto Adaptive","Ultra Lite","Gaming Shield","Quiet"])
        self.select("speed","Preview",["Balanced","Performance","Quality"])
        self.form.addRow(label("Performance limits painting to 360p / 15 fps, samples fewer camera frames and serializes queue work. Balanced uses 540p / 30 fps. Quality uses 1080p / 60 fps. Exports keep source timing."))
        self.toggle("proxy","Build a temporary smaller playback file on import")
        self.toggle("cool10","Wait before starting new queue stages at 85°C on supported NVIDIA GPUs",True)
        self.toggle("adaptive","Avoid parallel queue work when memory is low",True)
        self.select("reserve9","Keep RAM free",["Auto","2 GB","4 GB","8 GB","12 GB"])
        self.toggle("pause9","Wait for full-screen play to finish before starting another stage")
        self.toggle("accelerate9","Try OpenCL on supported face detectors, with CPU fallback")
        self.toggle("sweep9","Clean abandoned RoundSnip temporary renders after 48 hours",True)
        self.toggle("gaming","Gaming mode · serialize jobs and lower media worker priority")
        self.fields["gaming"].toggled.connect(self.set_gaming)
        self.fields["power"].currentTextChanged.connect(self.set_gaming)
        self.fields["speed"].currentTextChanged.connect(self.set_gaming)
        self.set_gaming()
        self.select("hotkey","OBS bookmark",["F8","F7","F9","F10"])
        self.select("replay","Seconds to keep",["30","60","90","120"])
        self.select("cache","Analysis cache",["500 MB","100 MB","1000 MB","Unlimited"])
        self.form.addRow(btn("Run local benchmark",self.benchmark))
        self.form.addRow(btn("Storage usage",self.storage),btn("Clear detector caches",self.cleanup))
        self.form.addRow(label("Optional add-ons","title"))
        self.packs=label("")
        self.form.addRow(self.packs)
        self.pack_status()
        self.form.addRow(btn("Install verified add-on ZIP…",self.install_pack))
        self.form.addRow(btn("Download compact captions · 32 MB",self.download9))
        self.toggle("compact_speech","Prefer the compact caption model when both are installed")
        self.form.addRow(label("Select the separate Captions or Links ZIP. Files stay on this PC. Restart after installation if needed."))
        self.select("accent","Accent",["Coral","Blue","Violet"])
        self.select("theme","Appearance",["Dark","Light","OLED"])
        self.select("workspace9","Workspace",["Studio","Beginner","Focus"])
        self.fields["workspace9"].currentTextChanged.connect(self.theme)
        self.form.addRow(btn("Choose accent color…",lambda:__import__("control9").accent(self)))
        self.form.addRow(btn("Floating performance monitor",lambda:__import__("control9").monitor(self.win)))
        self.toggle("compact","Compact controls and hidden home sidebar")
        self.toggle("reduced","Reduce motion · show still previews")
        self.fields["compact"].toggled.connect(self.theme)
        self.toggle("fullscreen","Use Gaming mode while another full-screen app is active")
        self.toggle("hold_links","Defer new queue downloads while a full-screen app is active")
        self.form.addRow(btn("Keyboard shortcuts",self.win.keys_dialog))
        self.toggle("tray","Minimize to the system tray")
        self.fields["accent"].currentTextChanged.connect(lambda *_:self.prefs.remove("appearance/color9"))
        for key in ("accent","theme"):self.fields[key].currentTextChanged.connect(self.theme)
        self.theme()

    def preview_speed(self):
        mode=self.fields["power"].currentText()
        if getattr(self,"auto_gaming",False) or self.fields["gaming"].isChecked() or mode in ("Gaming","Potato PC","Extreme Low-End","Overnight","Ultra Lite","Gaming Shield","Quiet") or mode=="Battery Saver" and __import__("autopilot").battery():return "Performance"
        return {"Balanced":"Balanced","Turbo":"Quality","Maximum Accuracy":"Quality"}.get(mode,self.fields["speed"].currentText())
    def set_gaming(self,on=None):
        acceleration.gaming=self.preview_speed()=="Performance"
        acceleration.opencl=self.fields["accelerate9"].isChecked() and not acceleration.gaming

    def theme(self,*_):
        from PySide6.QtWidgets import QApplication
        css=(clipper.ROOT/"studio.qss").read_text(encoding="utf8").replace("@ROOT",clipper.ROOT.as_posix())
        accent={"Coral":"#ff6456","Blue":"#6fa6ff","Violet":"#bc91ff"}[self.fields["accent"].currentText()]
        import re
        custom=self.prefs.value("appearance/color9","",type=str)
        if re.fullmatch(r"#[a-fA-F0-9]{6}",custom):accent=custom
        css=css.replace("#ff6456",accent)
        if self.fields["theme"].currentText()=="OLED":
            css+="QMainWindow,QStackedWidget,QDialog,QFrame#rail,QFrame#header {background:black;} QFrame#box{background:#101013;}"
        if self.fields["theme"].currentText()=="Light":
            css+="""
QWidget {color:#202434;}
QPlainTextEdit,QDateTimeEdit {background:white;color:#172238;}
QMainWindow,QStackedWidget,QDialog,QMessageBox {background:#eceff5;}
QFrame#box,QFrame#header,QListWidget,QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QMenu,QAbstractItemView {background:#ffffff;color:#202434;border-color:#bac3d2;}
QLabel#sub,QLabel#tiny,QLabel#time,QTabBar::tab,QTabBar::tab:selected,QTabBar::tab:hover {color:#505970;}
QLabel#good {color:#146343;}
QFrame#rail {background:#e2e5ed;}
QPushButton#nav {color:#34415b;}
QPushButton#nav:hover,QPushButton#activeNav {background:#ccd9ed;color:#15234a;}
QFrame#drop {background:#fff;}
QListWidget::item {background:#f0f3fa;color:#202434;}
QListWidget::item:selected,QMenu::item:selected {background:#d7e5fb;color:#202434;}
QPushButton,QPushButton#small,QPushButton#outline,QPushButton#flat,QPushButton#link {background:#e0e6f0;color:#172238;border-color:#acb9cb;}
QPushButton:hover {background:#cfdbeb;}
QPushButton#red {background:#284578;color:white;}
QPushButton:disabled {color:#808999;}
QToolTip {color:white;}
"""
        compact=self.fields["compact"].isChecked()
        if hasattr(self.win,"rail"):
            workspace=self.fields["workspace9"].currentText()
            self.win.rail.parentWidget().setVisible(not compact and workspace!="Focus")
            from PySide6.QtWidgets import QPushButton
            for b in self.win.rail.parentWidget().findChildren(QPushButton):
                if b.text() in ("Analytics","OBS capture","Downloads","Shortcuts"):b.setVisible(workspace!="Beginner")
        if compact:css+="QPushButton,QPushButton#outline,QPushButton#red,QPushButton#small {padding:5px 10px;font-size:13px;} QListWidget::item{padding:5px;}"
        app=QApplication.instance()
        if app.styleSheet()!=css:app.setStyleSheet(css)

    def benchmark(self):
        if self.work or self.win.task or self.hardware_task:return self.bottom.setText("Finish active processing before benchmarking.")
        self.bottom.setText("Testing a short generated clip locally…")
        def measure(emit,stop):
            import tempfile
            from studio_media import run,probe
            with tempfile.TemporaryDirectory() as td:
                path=Path(td)/"test.mp4"
                run([FF,"-v","error","-f","lavfi","-i","testsrc2=size=1280x720:rate=30:duration=6","-c:v","libx264","-preset","ultrafast",str(path)])
                meta=probe(path)
                t=monotonic()
                games.scan(path,meta,games.profile("Universal"),stop,emit)
                first=monotonic()-t
                t=monotonic()
                games.scan(path,meta,games.profile("Universal"),stop,emit)
                return first,monotonic()-t
        worker=self.task_cls(measure)
        self.hardware_task=worker
        def done():
            self.hardware_task=None
            worker.deleteLater()
            if not worker.result:return self.bottom.setText(worker.problem or "Benchmark stopped.")
            first,cached=worker.result
            mode="Potato PC" if first>4 or automation.low_memory() else "Balanced" if first>1 else "Turbo"
            self.bottom.setText(f"720p sample · 6 s in {first:.2f} s · cached {cached:.3f} s · suggested {mode}")
            if self.isVisible() and QMessageBox.question(self,"Benchmark",self.bottom.text()+f"\nApply {mode} for future jobs?")==QMessageBox.Yes:
                self.fields["power"].setCurrentText(mode)
        worker.finished.connect(done)
        worker.start()

    def storage(self):
        import shutil,link_import
        folder=Path(self.win.export_dir).resolve()
        try:
            volume=next(p for p in (folder,*folder.parents) if p.is_dir())
            free=shutil.disk_usage(volume).free/1e9
            downloads=sum(f.stat().st_size for f in link_import.RECORDINGS.glob("*")
                          if f.is_file() and not f.is_symlink() and f.suffix.lower() in EXTS)
            models=sum(f.stat().st_size for f in (clipper.ROOT/"models").glob("*") if f.is_file())
            info=(f"Models    {models/1e6:.1f} MB\n"
                  f"Export drive    {free:.1f} GB free\n"
                  f"Local recordings folder    {downloads/1e9:.2f} GB\n"
                  f"Detector caches    {insights.cleanup(0)/1e6:.1f} MB\n\n"
                  "Clearing detector caches keeps recordings, exports and projects.")
            QMessageBox.information(self,"Storage usage",info)
        except (StopIteration,OSError):self.bottom.setText("Cannot read storage usage. Check your export folder.")

    def cleanup(self):
        if self.work or self.win.task:
            self.bottom.setText("Wait until processing finishes.")
            return
        size=insights.cleanup(0)
        if QMessageBox.question(self,"Clear detector cache",f"Clear {size/1e6:.1f} MB of generated tracking, replay, timing and signal data? Projects and videos are kept.")==QMessageBox.Yes:
            remaining=insights.cleanup(0,True)
            self.bottom.setText(f"Cleared {(size-remaining)/1e6:.1f} MB.")

    def pack_status(self):
        self.packs.setText("    ·    ".join(k+(" installed" if extensions.installed(k) else " optional") for k in extensions.PACKS))

    def download9(self):
        if self.win.task or self.work:return
        if extensions.installed("CaptionsLite"):return self.bottom.setText("Compact captions are installed.")
        if QMessageBox.question(self,"Download CaptionsLite","Download the 32 MB quantized Whisper Tiny model from huggingface.co and verify its checksum? Your recordings stay local.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.hide()
            self.win.launch("pack",extensions.get_compact)

    def install_pack(self):
        if self.win.task or self.work:return
        name,_=QFileDialog.getOpenFileName(self,"Select RoundSnip add-on",str(Path.home()/"Downloads"),"RoundSnip (*.zip)")
        if name:
            self.hide()
            self.win.note("Verifying add-on…")
            self.win.launch("pack",lambda _,stop:extensions.install(name,stop))

    def options(self):
        options={k:(w.isChecked() if isinstance(w,QCheckBox) else w.text().strip()
                   if isinstance(w,QLineEdit) else w.currentText()) for k,w in self.fields.items()}
        options["speed"]=self.preview_speed()
        import autopilot
        autopilot.config(options,options.get("power")=="Battery Saver" and autopilot.battery())
        if options.get("learned"):
            for k,d in (("lead",5),("tail",4)):options[k]=self.prefs.value("learn/"+k,d,type=float)
        return __import__("cut13").resources(__import__("local12").power(options))

    def enqueue(self,paths):
        count=0
        opts=self.options()
        existing={tuple(j["source"]) for j in self.jobs if isinstance(j.get("source"),(tuple,list)) and j["state"] not in ("Failed","Cancelled")}
        for name in paths:
            p=Path(name)
            if p.suffix.lower() not in EXTS or not p.is_file():continue
            key=list(fingerprint(p))
            if tuple(key) in existing:continue
            existing.add(tuple(key))
            self.jobs.append(dict(id=uuid.uuid4().hex,path=str(p.resolve()),state="Waiting",
                 source=key,folder=str(source_folder(p,self.win.export_dir)),attempt=0,
                 options=opts.copy()))
            count+=1
        self.save()
        self.bottom.setText(f"Added {count} recording(s). Already queued or completed files are skipped.")
        self.pump()
        return count

    def start(self):
        if not self.work and not any(j["state"] in ("Pending","Waiting","Ready") for j in self.jobs):
            self.bottom.setText("Add a recording or retry a job first.")
            return
        self.mode="Running"
        self.bottom.setText("You can close this panel while the queue runs.")
        self.pump()

    def pause(self):
        self.mode="Paused"
        for state in self.work.values():
            state["task"].cancel.set()
        self.bottom.setText("Press Start queue to resume. Completed clips are kept.")
        self.refresh()

    def cancel(self):
        j=self.selected()
        if not j or j["state"]=="Done":return
        if j["id"] in self.work:
            self.work[j["id"]]["cancel"]=True
            self.work[j["id"]]["task"].cancel.set()
        else:
            self.ready.pop(j["id"],None)
            j.update(state="Cancelled")
        self.save()
        self.pump()

    def retry(self):
        j=self.selected()
        if j and j["id"] not in self.work and j["state"] in ("Failed","Cancelled","Done"):
            j.update(state="Pending" if j.get("url") and not j.get("path") else "Waiting",attempt=0,detail="",summary="")
            self.save()
            self.start()

    def clear(self):
        self.jobs[:]=[j for j in self.jobs if j["state"] not in ("Done","Cancelled")]
        self.save()

    def edit(self):
        j=self.selected()
        if j and not j.get("path"):return self.bottom.setText("Download this recording first.")
        if j and not self.win.task:
            self.hide()
            self.win.import_files([Path(j["path"])],options=j.get("options"))

    def review(self):
        j=self.selected()
        if j and j["state"]=="Review HD":return self.review_hd()
        if j:
            paths=[Path(p) for p in j.get("outputs",[]) if Path(p).is_file()]
            if paths:
                self.hide()
                self.win.show_review(paths,0)
            else:self.bottom.setText("No finished clips yet. Use Edit source for manual review.")

    def prioritize(self):
        i=self.list.currentRow()
        if i<0 or self.offset9+i==0:return
        self.jobs.insert(0,self.jobs.pop(self.offset9+i))
        self.offset9=0
        self.list.setCurrentRow(0)
        self.save()
        self.pump()

    def estimate(self):
        import shutil
        pending=[j for j in self.jobs if j["state"] in ("Waiting","Scanning","Ready","Rendering","Pending","Downloading")]
        timed=[j["elapsed"] for j in self.jobs if j.get("elapsed") and j["state"]=="Done"]
        sec=sum(timed)*len(pending)/len(timed) if timed else None
        eta=f"About {round(sec/60,1)} min in sequence" if sec else "Available after the first completed job"
        try:
            folder=self.win.export_dir
            free=shutil.disk_usage(next(p for p in (folder,*folder.parents) if p.is_dir())).free/1e9
            total=sum(Path(j["path"]).stat().st_size for j in pending if j.get("path") and Path(j["path"]).is_file())
            ready=sum(clip_length(c) for r in self.ready.values() for c in r.clips)
            QMessageBox.information(self,"Queue estimate",f"Waiting or active    {len(pending)}\nKnown source size    {total/1e9:.2f} GB\nFree at destination    {free:.1f} GB\nScanned cuts at 10 Mbps    {ready*1.25:.0f} MB\n\n{eta}\nEstimates exclude extra versions, montages and unknown downloads.")
        except (OSError,StopIteration):self.bottom.setText("Check your export folder.")

    def recycle(self):
        import link_import
        from PySide6.QtCore import QFile
        j=self.selected()
        if not j or j["state"]!="Done" or not j.get("url") or not j.get("outputs"):
            return self.bottom.setText("Select a completed link with exported clips first.")
        try:
            file=Path(j["path"])
            if (file.is_symlink() or file.resolve().parent!=link_import.RECORDINGS.resolve() or
                file.suffix.lower()!=".mkv" or list(fingerprint(file))!=j["source"] or
                not all(Path(out).is_file() and Path(out).stat().st_size for out in j["outputs"]) or
                any(r.path.resolve()==file.resolve() for r in self.win.records) or
                any(x is not j and x.get("path")==j["path"] and x["state"] not in ("Done","Cancelled") for x in self.jobs)):
                raise ValueError
            if QMessageBox.question(self,"Recycle the original download?",f"Move {file.name} to the Recycle Bin? Saved projects that reference it need the original. Exported clips stay in place.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            if not QFile.moveToTrash(str(file))[0]:raise OSError
            j.update(path="",detail="Download recycled. Retry to download again.")
            self.save()
        except (OSError,KeyError,ValueError):self.bottom.setText("Cannot recycle this source. Check active projects and completed exports.")

    def pump(self):
        if self.mode!="Running":
            self.refresh()
            return
        when=self.fields["hours12"].currentText()
        cap=self.fields["daily12"].currentText()
        daytime=7<=time.localtime().tm_hour<22
        if ((when.startswith("Daytime") and not daytime) or (when.startswith("Overnight") and daytime) or
                (cap!="Unlimited" and sum(j.get("done12")==time.strftime("%Y-%m-%d") for j in self.jobs)>=int(cap))):
            self.wait12=True
            self.bottom.setText("Waiting for the queue window or daily allowance.")
            self.refresh()
            return
        self.wait12=False
        if getattr(self,"hot10",False) and self.fields["cool10"].isChecked():
            self.bottom.setText("GPU cooling · queue resumes below 78°C")
            self.refresh()
            return
        if getattr(self,"pause9",False):
            self.bottom.setText("Waiting for full-screen play to finish.")
            self.refresh()
            return
        for state,phase in [("Ready","Rendering"),("Waiting","Scanning"),("Pending","Downloading")]:
            if any(d["phase"]==phase for d in self.work.values()):continue
            if self.work:
                if cap!="Unlimited" or not self.parallel.isChecked() or self.preview_speed()=="Performance" or len(self.work)>=int(self.fields["workers"].currentText()):break
                if self.fields["adaptive"].isChecked() and (automation.low_memory() or __import__("control9").reserve(self)):break
            if phase=="Scanning" and len(self.ready)>=2:continue
            if phase=="Downloading" and getattr(self,"hold_links",False):continue
            if phase=="Downloading" and sum(j["state"]=="Waiting" and bool(j.get("url")) for j in self.jobs)>=3:continue
            job=next((j for j in self.jobs if j["state"]==state and j.get("retry_at",0)<=time.time()),None)
            if job:self.launch(job,phase)
        if not self.work and getattr(self,"hold_links",False) and any(j["state"]=="Pending" for j in self.jobs):
            self.bottom.setText("Waiting for the full-screen app to close before downloading.")
        elif not self.work and not any(j.get("retry_at",0)>time.time() and j["state"] in ("Pending","Ready","Waiting") for j in self.jobs):
            self.mode="Stopped"
            self.complete()
        self.refresh()

    def complete(self):
        msg=f"{sum(j['state']=='Done' for j in self.jobs)} finished · {sum(j['state']=='Failed' for j in self.jobs)} failed"
        self.bottom.setText(msg)
        self.win.note("Queue   ·   "+msg)
        if self.alerts.isChecked() and self.jobs and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
            self.tray.showMessage("RoundSnip queue",msg)
        if self.off.isChecked():
            self.off.setChecked(False)
            pub=getattr(self.win,"publisher",None)
            if pub and (pub.task or any(j["state"] in ("Waiting","Retrying","Uploading") for j in pub.jobs)):
                self.win.note("Shutdown skipped while YouTube uploads are pending.")
                return
            if self.jobs and all(j["state"]=="Done" for j in self.jobs) and not self.win.task:
                reply=QMessageBox.question(self,"Queue complete","Shut down Windows now? Save any open work first.",
                          QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
                if reply==QMessageBox.Yes and not self.work and not self.win.task:
                    import subprocess
                    subprocess.Popen([str(Path(os.environ["SystemRoot"])/"System32"/"shutdown.exe"),"/s","/t","0"],
                                     creationflags=subprocess.CREATE_NO_WINDOW)

    def scan(self,job,emit,stop):
        def receive(kind,val):
            if kind=="clips":
                r,r.doc,r.clips=val
            elif kind=="detected":
                r,cam=val
                r.layout.mode,r.layout.camera="embedded",cam
            elif kind=="failed":raise RuntimeError(str(val[1]))
            elif kind in ("status","percent"):emit(kind,val)
        options=job.get("options",{}).copy()
        recipe=director.parse(options.get("recipe",""))
        if recipe["valid"]:
            options.update(recipe["settings"])
            if recipe["game"]!=games.UNIVERSAL:options["game"]=recipe["game"]
            if set(recipe["events"])&{"Reaction","Funny"}:options["reaction"]=True
            if set(recipe["events"])&{"Clutch","Headshot"}:options["deep"]=True
        records=self.inspect([Path(job["path"])],receive,stop,profile=options)
        if stop.is_set():raise Cancelled()
        if not records:raise RuntimeError("Could not open this recording.")
        if not records[0].clips:raise RuntimeError("No events matched. Try Universal or open Edit source.")
        if recipe["valid"]:
            if recipe["camera"]:records[0].layout.position=recipe["camera"]
            chosen=director.plan(records,recipe,options)
            for c in records[0].clips:c["checked"]=any(c is x for r,x in chosen)
        else:insights.select(records[0].clips,options.get("picks",""),options.get("personal"))
        records[0].clips=[c for c in records[0].clips if c["checked"]]
        if not records[0].clips:raise RuntimeError("All suggestions need review. Use Edit source.")
        return records[0]

    def export(self,job,emit,stop):
        r=self.ready[job["id"]]
        folder=Path(job["folder"])
        outputs=[]
        fresh=[]
        extras=[]
        sections=__import__("selective").acquire(job,r,emit,stop) if job.get("proxy9") else {}
        settings=r.profile.copy()
        if len(r.clips)>1 and settings.get("montage") and (settings.get("continuous") or settings.get("beat") or settings.get("narration")):
            settings["music"]=""
        for i,c in enumerate(r.clips):
            if stop.is_set():raise Cancelled()
            emit("status",f"Clip {i+1} of {len(r.clips)}")
            source,meta,cut=sections.get(i,(r.path,r.meta,c))
            out,created=editing.deliver(source,meta,r.layout,cut,folder,settings,
                    lambda f:emit("percent",round(100*(i+f)/len(r.clips))),stop)
            outputs.append(str(out))
            if created:fresh.append((out,dict(c,_copy10=cut.get("_copy10",{}),delivery_warning=cut.get("delivery_warning","")),"Clip"))
            for variant in __import__("intelligence").variants(settings):
                if stop.is_set():raise Cancelled()
                extra,_=editing.deliver(source,meta,r.layout,cut,folder,variant,None,stop)
                extras.append(str(extra))
        if r.profile.get("montage") and len(outputs)>1:
            emit("status","Building montage…")
            prior=set(folder.glob("*.mp4"))
            outputs.append(str(editing.montage([Path(x) for x in outputs],folder,stop,profile=r.profile)))
            if Path(outputs[-1]) not in prior:fresh.append((Path(outputs[-1]),dict(_copy10=r.profile.get("_montage10",{})),"Montage"))
        if fresh:emit("fresh_exports",fresh)
        return outputs+extras

    def launch(self,job,phase):
        key=job["id"]
        job.pop("retry_at",None)
        job.update(state=phase,detail="",summary="")
        fn={"Scanning":self.scan,"Rendering":self.export,"Downloading":intake.download}[phase]
        def run(emit,stop):
            if phase=="Downloading":return fn(job,emit,stop)
            if list(fingerprint(Path(job["path"])))!=job["source"]:
                raise ValueError("Recording changed. Add the finished file again.")
            return fn(job,emit,stop)
        task=self.task_cls(run)
        data=dict(task=task,phase=phase,start=monotonic(),pct=0,cancel=False)
        self.work[key]=data
        def update(kind,value):
            if kind=="fresh_exports":data["fresh"]=value
            if kind=="status":job["detail"]=str(value)
            if kind=="percent":data["pct"]=max(0,min(int(value),100))
        def finish():
            self.work.pop(key,None)
            job["elapsed"]=round(job.get("elapsed",0)+monotonic()-data["start"],2)
            resume={"Rendering":"Ready","Scanning":"Waiting","Downloading":"Pending"}[phase]
            if data["cancel"]:
                job.update(state="Cancelled",detail="Cancelled")
            elif data.get("hold"):
                job.update(state="Paused",detail="Resume when ready.")
            elif task.cancel.is_set():
                job.update(state=resume,detail="Paused")
            elif task.problem:
                retry=self.retry_box.isChecked() and job.get("attempt",0)<int(self.fields["retry_limit"].currentText())
                if retry:job["retry_at"]=time.time()+3*2**job.get("attempt",0)
                job.update(state=resume if retry else "Failed",
                           detail=str(task.problem),attempt=job.get("attempt",0)+1)
            elif phase=="Downloading":
                intake.finish_download(self,job,task.result)
            elif phase=="Scanning":
                self.ready[key]=task.result
                job["detected"]=task.result.profile.get("game","")
                if job["options"].get("by_game") and not job.get("grouped") and job["detected"]:
                    import re
                    folder=Path(job["folder"])
                    game=re.sub(r"[^\w .-]","_",job["detected"]).strip(". ")
                    job.update(folder=str(folder.parent/("Game - "+game)/folder.name),grouped=True)
                job.update(state="Review HD" if job.get("proxy9") else "Ready",summary=f"{len(task.result.clips)} clips")
                if job.get("proxy9"):job["detail"]="Double-click to choose HD sections."
            else:
                job.update(state="Done",done12=time.strftime("%Y-%m-%d"),outputs=task.result,detail=job["folder"],summary=f"{len(task.result)} clips")
                for out,c,kind in data.get("fresh",[]):self.win.completed_export(out,c,kind)
            if job["state"] not in ("Ready","Review HD"):self.ready.pop(key,None)
            self.save()
            task.deleteLater()
            self.pump()
        task.update.connect(update,Qt.QueuedConnection)
        task.finished.connect(finish,Qt.QueuedConnection)
        self.save()
        task.start()

    def busy_on_close(self):
        if self.work:self.pause()
        if getattr(self,"size_task",None):
            self.size_task.cancel.set()
            return True
        if self.updater_task:self.updater_task.cancel.set()
        if self.feed_worker:self.feed_worker.cancel.set()
        return bool(self.work or self.feed_worker or self.hardware_task or self.gpu_task or self.updater_task)

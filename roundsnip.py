"""RoundSnip • local Windows desktop editor for VALORANT."""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path
import os
import queue,time
import sys
import tempfile
import threading
import traceback

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
os.environ.setdefault("QT_LOGGING_RULES","qt.multimedia.*=false")
from PySide6.QtCore import Qt, QThread, Signal, QUrl, QSignalBlocker, QSettings
from PySide6.QtGui import QPixmap,QImage, QIcon, QDesktopServices, QKeySequence, QShortcut, QPalette, QColor
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QFrame, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QComboBox, QStackedWidget, QFileDialog, QListWidget,
    QListWidgetItem, QSpinBox, QDoubleSpinBox, QSlider,
    QCheckBox, QLineEdit, QTabWidget, QMessageBox, QProgressBar, QSizePolicy, QScrollArea)
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink, QAudioOutput

import clipper
import acceleration
import creator,insights,workspace,extensions,batch
from PySide6.QtWidgets import QMenu,QSystemTrayIcon
from PySide6.QtCore import QEvent,QTimer
from batch import Studio
import facecam
import feed_timing
import replay_hud
import signals_hud as hud
import editing
import automation
import live_capture as live
import link_import as links
import intake,games,game_lab,scout
from review_player import ReviewPlayer, saved_order
from studio_media import (ROOT, SHORTS, EXTS, FEED, LEAD_IN, REACTION, KEEP_GAP,
                          Layout, Cancelled, probe, snapshot,
                          highlights, render_clip, output_path, clamp, round_groups,
                          clip_length, clip_marks, clip_spans, skip_to, indexed_preview, show_feed)
from studio_preview import Monitor, Timeline, Brand, Illustration

CENTER = Qt.AlignmentFlag.AlignCenter
CHECK = Qt.CheckState.Checked
VIDEO_FILTER = "Recordings (*.mp4 *.mkv *.mov *.webm *.ts *.m4v)"
DEFAULT_EXPORT = SHORTS/"Full rounds"


def line(text, style="", wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(style)
    w.setWordWrap(wrap)
    return w


def button(text, fn, style=""):
    w = QPushButton(text)
    w.setObjectName(style)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.clicked.connect(lambda checked=False: fn())
    return w


def panel(parent=None, style="", gap=10, pad=0, row=False, weight=0):
    widget = QFrame()
    widget.setObjectName(style)
    layout = (QHBoxLayout if row else QVBoxLayout)(widget)
    layout.container = widget  # Retain the Python owner until a parent adopts the widget.
    layout.setContentsMargins(pad,pad,pad,pad)
    layout.setSpacing(gap)
    if parent is not None:
        parent.addWidget(widget,weight)
    return layout


def strip(parent, gap=8):
    l = QHBoxLayout()
    l.setSpacing(gap)
    parent.addLayout(l)
    return l


def combo(labels):
    box=QComboBox()
    box.addItems(labels)
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(4)
    box.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    return box


def fieldrow(parent,title,widget):
    row=strip(parent)
    row.addWidget(line(title,"sub"))
    row.addWidget(widget,1)
    return widget


def integer(low,high,value):
    w=QSpinBox()
    w.setRange(low,high)
    w.setValue(value)
    return w


def seconds(low=0,high=86400):
    w=QDoubleSpinBox()
    w.setRange(low,high)
    w.setDecimals(2)
    w.setSingleStep(.25)
    w.setSuffix(" s")
    w.setKeyboardTracking(False)
    return w


def slider(low,high,start):
    w=QSlider(Qt.Orientation.Horizontal)
    w.setRange(low,high)
    w.setValue(start)
    return w


def stamp(t):
    t=max(0,int(t))
    return (f"{t//3600}:" if t>=3600 else "")+f"{t//60%60:02}:{t%60:02}"


def setval(w,value):
    with QSignalBlocker(w):
        if isinstance(w,QComboBox):
            w.setCurrentIndex(value)
        else:
            w.setValue(value)


class LinkInput(QLineEdit):
    multiple=Signal(str)

    def keyPressEvent(self,e):
        if e.matches(QKeySequence.Paste):
            value=QApplication.clipboard().text()
            if len(value.strip().split())>1 or "/playlist?" in value or "," in value:
                self.multiple.emit(value)
                return
        super().keyPressEvent(e)

    """Handle keyboard and context-menu pastes without reading the clipboard."""
    def __init__(self):
        super().__init__()
        self.previous=""
        self.textEdited.connect(self.user_edit)
        self.textChanged.connect(self.remember)

    def remember(self,text):
        self.previous=text

    def user_edit(self,text):
        # Handle a multi-line paste from the native context menu as well as Ctrl+V.
        if (len(text)-len(self.previous)>5 and (len(text.split())>1 or "/playlist?" in text or "," in text)):
            QTimer.singleShot(0,lambda:self.multiple.emit(text))
            return
        # Typed links use Enter. A paste can also replace a previously selected URL.
        if len(text)-len(os.path.commonprefix((text,self.previous)))<5:
            return
        try:
            links.parse_link(text)
        except ValueError:
            return
        self.returnPressed.emit()


def recent():
    paths=[]
    videos=Path.home()/"Videos"
    for folder in [links.RECORDINGS,Path.home()/"Downloads",videos,videos/"Captures",videos/"NVIDIA"/"Valorant"]:
        try:
            for p in folder.iterdir():
                if p.suffix.lower() in EXTS and p.is_file() and p.stat().st_size>1024**2:
                    paths.append((p.stat().st_mtime,p.stat().st_size,p))
        except OSError:
            pass
    return sorted(paths,key=lambda r:("valo" in r[2].name.lower(),r[0]),reverse=True)[:3]


@dataclass
class Recording:
    path: Path
    meta: dict
    layout: Layout = field(default_factory=Layout)
    clips: list = field(default_factory=list)
    doc: dict | None = None
    initial: bytes = b""
    cam_meta: dict | None = None
    detected_camera: tuple | None = None
    edited: bool = False
    playback_path: Path | None = None
    options: dict = field(default_factory=lambda:dict(minimum=1,before=LEAD_IN,after=REACTION,gap=KEEP_GAP,
                                                       full_round=True,skip_idle=True,include_extra=False))
    selected: int = 0
    message: str = ""
    levels: list = field(default_factory=list)
    profile: dict = field(default_factory=dict)


class Task(QThread):
    update = Signal(str, object)
    def __init__(self,fn):
        super().__init__()
        self.fn=fn
        self.cancel=threading.Event()
        self.result=self.problem=None

    def run(self):
        try:
            self.result=self.fn(self.update.emit,self.cancel)
        except Cancelled:
            self.problem="Stopped"
        except Exception as exc:
            if sys.stderr is not None and not isinstance(exc,(ValueError,RuntimeError,OSError)):
                traceback.print_exc()
            self.problem=str(exc) or "Processing failed"


def inspect_files(paths,emit,stop,scan=True,preview_folder=None,profile=None):
    profile=profile or {}
    records=[]
    defaults=profile.copy()
    for i,path in enumerate(paths):
        profile=defaults.copy()
        if stop.is_set():
            break
        emit("status",f"Opening {i+1} of {len(paths)}   ·   {path.name[:56]}")
        try:
            meta=probe(path)
            r=Recording(path,meta,profile=profile.copy())
            r.source_id=list(batch.fingerprint(path))
            d=meta["duration"]
            r.initial=snapshot(path,min(3,d*.25))
            game=profile.get("game","VALORANT")
            if game==games.AUTO:
                import cv2,numpy as np
                image=cv2.imdecode(np.frombuffer(r.initial,np.uint8),cv2.IMREAD_GRAYSCALE)
                game=__import__("cut13").recognize(path,meta,image,stop,emit) if scan and profile.get("speed")!="Performance" else games.detect(path.stem,image)
                profile["game"]=game
            if game not in games.NATIVE and not game.startswith("Other") or meta["height"]>meta["width"]:
                r.layout.feed_w=0
            r.profile=profile.copy()
            pack=games.current(game)
        except Exception as exc:
            emit("warning",f"{path.name}   ·   {exc}")
            continue
        if preview_folder and profile.get("proxy"):
            emit("status","Preparing a smaller playback copy…")
            try:r.playback_path=insights.proxy(path,meta,preview_folder,profile.get("speed","Balanced"),stop,emit)
            except Cancelled:break
            except (OSError,RuntimeError,ValueError) as exc:emit("warning","Using original · "+str(exc))
        if preview_folder and r.playback_path is None and "mpegts" in meta["container"]:
            emit("status","Preparing smooth playback   ·   Indexing the recording…")
            try:
                r.playback_path=indexed_preview(path,meta,preview_folder,
                                               lambda f:emit("percent",round(f*100)),stop)
            except Cancelled:
                break
            except (OSError,RuntimeError) as exc:
                emit("warning",f"Using the original recording for playback. {exc}")
        records.append(r)
        emit("source",r)
        try:
            rect=None if profile.get("skip_face") else insights.faces(path,d,stop)
            if rect:
                r.detected_camera=rect
                emit("detected",(r,rect))
            if stop.is_set():
                break
            game=profile.get("game","VALORANT")
            extra_scan=(game not in games.NATIVE and not game.startswith("Other")) or game=="VALORANT" and (profile.get("deep") or profile.get("player"))
            if (not scan or not extra_scan) and any(profile.get(k) for k in ("wave","approach","reaction","silence","fails")):
                emit("status","Reading audio levels…")
                r.levels=hud.waveform(path,meta,stop)
            def reactions(clips):
                if not profile.get("reaction"):return
                track={"Second track":1,"Third track":2}.get(profile.get("reaction_track"),0)
                if track>=len(meta["audio"]):track=0
                levels=hud.waveform(path,meta,stop,track) if track else r.levels
                insights.reactions(clips,levels)
            def deliver_scan(clips,doc=None):
                scout.apply(r,clips,stop,emit)
                if profile.get("index12") and not profile.get("local12"):
                    try:__import__("library12").record(r.path,r.meta,clips,profile.get("words12",False))
                    except (OSError,ValueError,TypeError) as exc:emit("warning","Library update skipped · "+str(exc)[:90])
                emit("clips",(r,doc,clips))
            if not scan:
                emit("clips",(r,None,[dict(start=0,end=d,marks=[],checked=True)]))
                continue
            def progress(t,total):
                if stop.is_set():
                    raise Cancelled()
                emit("percent",round(100*(i+t/max(1,total))/len(paths)))
                emit("status",f"Finding personal kills   ·   {i+1}/{len(paths)}     {stamp(t)} / {stamp(total)}")
            def replay_progress(t,total):
                emit("percent",round(100*(i+t/max(1,total))/len(paths)))
                emit("status",f"Matching replay kills   ·   {stamp(t)} / {stamp(total)}")
            game=profile.get("game","VALORANT")
            if profile.get("mixed") or profile.get("locate_hud"):
                import intelligence
                intelligence.configure(path,meta,pack,r.profile,stop,emit)
            if pack.get("_segments"):
                clips,r.levels=games.scan(path,meta,pack,stop,emit,profile.get("speed")=="Performance",profile.get("precision","Adaptive"),profile.get("repair12",False))
                reactions(clips)
                deliver_scan(clips)
                continue
            if game=="Apex Legends":
                data=clipper.analyze(path,"apex",progress=progress,hwaccel=acceleration.choice!="CPU")
                times={e["id"]:e["t"] for e in data["events"]}
                clips=clipper.plan_clips(data["events"],d,n=1,before=6,after=4,gap=8)
                for c in clips:
                    c.update(checked=True,marks=[times[i] for i in c["event_ids"]],rank=12*len(c["event_ids"]))
                games.enrich_native(path,meta,clips,pack,stop,emit)
                reactions(clips)
                deliver_scan(clips)
                continue
            if game not in games.NATIVE and not game.startswith("Other"):
                emit("status","Reading motion, sound and HUD · "+game)
                clips,r.levels=games.scan(path,meta,pack,stop,emit,profile.get("speed")=="Performance",profile.get("precision","Balanced"),profile.get("repair12",False))
                reactions(clips)
                deliver_scan(clips)
                continue
            if game.startswith("Other"):
                if not r.levels:r.levels=hud.waveform(path,meta,stop)
                deliver_scan(hud.action_peaks(r.levels,d))
                continue
            emit("status","Checking for a VALORANT replay…")
            try:
                doc=replay_hud.analyze(path,meta,clipper.RUNTIME/"replay",replay_progress,stop)
            except (OSError,RuntimeError,ValueError) as exc:
                emit("warning",f"Replay check failed. Trying the standard HUD. {exc}")
                doc=None
            if doc is None:
                progress(0,d)
                doc=clipper.analyze(path,"valorant",progress=progress,hwaccel=acceleration.choice!="CPU")
            if stop.is_set():
                break
            def checking(j,total):
                emit("status",f"Checking kills and round endings   ·   {j}/{total}")
                emit("percent",round(100*j/total))
            if not doc.get("replay"):
                doc=feed_timing.refine(path,meta,doc,clipper.RUNTIME/"timing",checking,stop)
            if stop.is_set():
                break
            if profile.get("deep") or profile.get("player"):
                try:
                    info=hud.inspect_hud(path,meta,profile.get("player",""),stop,emit)
                    if not r.levels:r.levels=hud.waveform(path,meta,stop)
                    doc=hud.apply(doc,info,r.levels,bool(profile.get("player")))
                except (OSError,RuntimeError,ValueError) as exc:
                    emit("warning",f"Using the first scan. {exc}")
            if profile.get("cut_mode")=="Full round":r.options.update(full_round=True,skip_idle=False)
            clips=hud.enrich(highlights(doc,**r.options),doc)
            editing.range_edit(clips,doc,r.levels,dict(profile,reaction=False))
            reactions(clips)
            if profile.get("fails"):
                clips.extend(insights.missed_plays(doc,r.levels,d))
                clips.sort(key=lambda c:c["start"])
            games.enrich_native(path,meta,clips,pack,stop,emit)
            if profile.get("confident"):
                for c in clips:c["checked"]=c.get("confidence",1)>=.7
            deliver_scan(clips,doc)
        except Cancelled:
            break
        except Exception as exc:
            emit("failed",(r,str(exc)))
    return records


class RoundSnip(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle("RoundSnip 13.0  •  Local editor")
        self.settings=settings or QSettings(str(clipper.RUNTIME/"roundsnip.ini"),QSettings.Format.IniFormat)
        self.export_dir=Path(self.settings.value("export/folder",str(DEFAULT_EXPORT),type=str))
        self.resize(1270,810)
        self.setMinimumSize(1060,705)
        self.setAcceptDrops(True)
        self.records=[]
        self.preview_tmp=None
        self.active=self.task=None
        self.kind=""
        self.last_saved=None
        self.pending_seek=None
        self.end_at=None
        self.trim_lock=False
        self.game=QMediaPlayer(self)
        self.audio=QAudioOutput(self)
        self.audio.setVolume(.65)
        self.game.setAudioOutput(self.audio)
        self.game_sink=QVideoSink(self)
        self.game.setVideoSink(self.game_sink)
        self.webcam=QMediaPlayer(self)
        self.web_sink=QVideoSink(self)
        self.webcam.setVideoSink(self.web_sink)
        self.web_audio=QAudioOutput(self)
        self.webcam.setAudioOutput(self.web_audio)
        self.mix_timer=QTimer(self)
        self.mix_timer.setSingleShot(True)
        self.mix_timer.timeout.connect(self.apply_mix)
        outer=panel()
        self.setCentralWidget(outer.parentWidget())
        outer.setSpacing(0)
        head=panel(outer,"header",12,14,True)
        head.setContentsMargins(26,14,26,14)
        self.brand=Brand()
        head.addWidget(self.brand)
        self.setWindowIcon(QIcon(self.brand.grab()))
        head.addWidget(line("RoundSnip","word"))
        head.addWidget(line("13.0","pill"))
        self.project_menu=QMenu(self)
        project=button("Project",lambda:None,"outline")
        project.setMenu(self.project_menu)
        head.addWidget(project)
        self.project_menu.addAction("Local AI Studio",self.studio12)
        self.project_menu.addAction("Auto edit",lambda:self.assist())
        self.project_menu.addAction("Highlight review",self.review_highlights)
        self.project_menu.addAction("Keyboard shortcuts",self.keys_dialog)
        self.home_btn=button("‹  Home",self.go_home,"flat")
        head.addWidget(self.home_btn)
        self.files=combo([])
        self.files.currentIndexChanged.connect(self.choose)
        self.files.setMaximumWidth(210)
        self.files.setMinimumWidth(84)
        self.files.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        head.addWidget(self.files,1)
        head.addStretch()
        self.status_light=line("●  Local processing","good")
        self.status_light.hide()
        head.addWidget(button("Highlights",self.review_highlights,"outline"))
        self.queue_btn=button("Queue",lambda:self.studio.open_page(0),"outline")
        head.addWidget(self.queue_btn)
        head.addWidget(button("Studio",lambda:self.studio.open_page(1),"outline"))
        self.youtube_btn=button("YouTube",self.youtube,"outline")
        head.addWidget(self.youtube_btn)
        self.project_menu.addAction("Review exports",self.review_saved)
        self.project_menu.addAction("YouTube uploads",self.youtube)
        self.project_menu.addAction("Dashboard and search",lambda:__import__("control9").dashboard(self))
        self.project_menu.addAction("Floating monitor",lambda:__import__("control9").monitor(self))
        self.project_menu.addAction("Review checked clips with local vision…",lambda:__import__("control9").vision(self))
        self.project_menu.addAction("Before and after",lambda:__import__("control9").compare(self))
        self.project_menu.addAction("Commands",self.commands)
        self.project_menu.addAction("Edit clip layers",lambda:__import__("studio8").layers(self))
        self.project_menu.addAction("Split at playhead",lambda:__import__("studio8").split(self))
        self.project_menu.addAction("Merge with next clip",lambda:__import__("studio8").merge(self))
        self.project_menu.addAction("Inspect finished video",lambda:__import__("studio8").inspect_file(self))
        self.project_menu.addAction("Open export folder",self.folder)
        self.project_menu.addAction("Game library",lambda:game_lab.open_lab(self))
        self.export_btn=button("Export selected",self.export,"red")
        head.addWidget(self.export_btn)
        self.pages=QStackedWidget()
        outer.addWidget(self.pages,1)
        self.home=self.build_home()
        self.editor=self.build_editor()
        self.live=self.build_live()
        for page in [self.home,self.editor,self.live]:
            self.pages.addWidget(page)
        footer=panel(outer,"header",12,10,True)
        footer.setContentsMargins(26,9,26,10)
        self.early_btn=button("Live picks",lambda:__import__("control9").early(self),"small")
        self.early_btn.hide()
        footer.addWidget(self.early_btn)
        self.status=line("Ready","sub")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        footer.addWidget(self.status,1)
        self.progress=QProgressBar()
        self.progress.setFixedWidth(150)
        self.progress.setTextVisible(False)
        footer.addWidget(self.progress)
        self.open_last=button("Play export",lambda:self.review_saved(self.last_saved),"small")
        footer.addWidget(self.open_last)
        self.stop_btn=button("Stop",self.stop,"small")
        footer.addWidget(self.stop_btn)
        self.folder_btn=button("Export folder…",self.choose_folder,"small")
        self.folder_name=line("","sub")
        footer.addWidget(self.folder_btn)
        footer.addWidget(self.folder_name)
        self.show_destination()
        self.game_sink.videoFrameChanged.connect(self.game_frame)
        self.web_sink.videoFrameChanged.connect(self.web_frame)
        self.webcam.mediaStatusChanged.connect(self.camera_loaded)
        self.game.positionChanged.connect(self.on_position)
        self.game.mediaStatusChanged.connect(self.media_changed)
        self.game.playbackStateChanged.connect(self.play_state)
        self.game.errorOccurred.connect(lambda code,err:self.note("Playback error   ·   "+err))
        self.webcam.errorOccurred.connect(lambda code,err:self.note("Camera error   ·   "+err))
        self.show_page(self.home)
        self.publisher=None
        self.studio=Studio(self,Task,inspect_files)
        selected=self.studio.fields["game"]
        self.home_game.setCurrentText(selected.currentText())
        self.home_game.currentTextChanged.connect(selected.setCurrentText)
        selected.currentTextChanged.connect(self.home_game.setCurrentText)
        self.projects=workspace.Workspace(self,self.project_menu)
        self.auto_plan=None
        self.studio.fields["guides"].toggled.connect(self.preview_format)
        self.studio.fields["format"].currentTextChanged.connect(self.preview_format)
        for key in ("zoom","dynamic","counter"):
            self.studio.fields[key].toggled.connect(self.refresh_preview)
        self.studio.fields["brand"].textChanged.connect(self.refresh_preview)
        self.preview_format()
        self.state()
        self.shortcuts=[]
        self.keys={}
        for key,fn in [("Space",self.play),("Ctrl+O",self.browse),("Ctrl+E",self.export),("Ctrl+H",self.review_highlights),("Ctrl+J",self.assist),("Ctrl+K",self.commands)]:
            s=QShortcut(QKeySequence(self.settings.value("hotkeys/"+key,key,type=str)),self)
            self.keys[key]=s
            s.activated.connect(fn)
            self.shortcuts.append(s)

    def studio12(self):
        if self.task:return self.note("Wait for the current operation or stop it first.")
        __import__("studio12").open_studio(self)

    def commands(self):
        import studio8
        studio8.commands(self)

    def youtube(self):
        if not self.publisher:
            from publish import Publisher
            self.publisher=Publisher(self)
        self.publisher.show()

    def completed_export(self,path,clip,kind):
        if self.publisher:self.publisher.exported(path,clip,kind)

    def review_highlights(self,analytics=False):
        import workbench
        workbench.review(self,analytics)

    def keys_dialog(self):
        import workbench
        workbench.keys_dialog(self)

    def build_home(self):
        from studio_preview import Horizon
        shell=panel(gap=0,row=True)
        nav=self.rail=panel(shell,"rail",4,14)
        nav.parentWidget().setFixedWidth(180)
        nav.addSpacing(12)
        nav.addWidget(line("WORKSPACE","tiny"))
        nav.addSpacing(6)
        for name,fn in [("Home",self.go_home),("AI Studio",self.studio12),("Highlights",self.review_highlights),("AI Director",self.assist),
                        ("Game library",lambda:game_lab.open_lab(self)),("Projects",lambda:self.projects.open()),
                        ("Analytics",lambda:self.review_highlights(True))]:
            nav.addWidget(button(name,fn,"activeNav" if name=="Home" else "nav"))
        nav.addSpacing(10)
        nav.addWidget(line("TOOLS","tiny"))
        nav.addWidget(button("Post details",lambda:self.studio.open_page(self.studio.posts_tab),"nav"))
        nav.addWidget(button("Review exports",self.review_saved,"nav"))
        nav.addWidget(button("Downloads",lambda:self.studio.open_page(self.studio.tabs.count()-1),"nav"))

        nav.addWidget(button("OBS capture",lambda:self.show_page(self.live),"nav"))
        nav.addStretch()
        nav.addWidget(button("Shortcuts",self.keys_dialog,"nav"))
        nav.addWidget(button("Settings",lambda:self.studio.open_page(self.studio.system_tab),"nav"))
        page=panel(shell,gap=0,weight=1)
        page.addStretch()
        center=panel(page,gap=14,pad=20)
        center.parentWidget().setMaximumWidth(1010)
        center.parentWidget().setMinimumWidth(800)
        page.setAlignment(center.parentWidget(),Qt.AlignmentFlag.AlignHCenter)
        top=strip(center)
        top.addWidget(line("Create highlights","heading"))
        top.addSpacing(10)
        top.addWidget(button("AI Studio",self.studio12,"red"))
        top.addStretch()
        self.resume=button("Resume",lambda:self.show_page(self.editor),"outline")
        self.resume.hide()
        top.addWidget(self.resume)
        top.addWidget(button("Recover",lambda:self.projects.restore(self.projects.file),"flat"))
        top.addWidget(button("Dashboard",lambda:__import__("control9").dashboard(self),"flat"))
        top.addWidget(button("Quick start",self.quickstart,"flat"))
        card=panel(center,"drop",0,1,True)
        self.drop=card.parentWidget()
        card.setContentsMargins(1,1,1,1)
        start=panel(card,gap=8,pad=22,weight=6)
        start.addWidget(line("LOCAL VIDEO","eyebrow"))
        start.addWidget(line("Drop a recording here","hero"))
        start.addWidget(line("Find highlights, refine the cut and prepare your post.","heroSub"))
        start.addSpacing(6)
        row=strip(start,10)
        row.addWidget(button("Browse videos",self.browse,"red"))
        row.addWidget(button("Already trimmed",lambda:self.browse(False),"outline"))
        row.addWidget(button("Queue files",lambda:self.studio.add_and_show(),"outline"))
        row.addStretch()
        card.addWidget(Horizon(),5)
        row=strip(center,12)
        row.addWidget(line("Game","sub"))
        self.home_game=combo(games.names())
        self.home_game.setMinimumWidth(222)
        row.addWidget(self.home_game,1)
        row.addWidget(button("Game library",lambda:game_lab.open_lab(self),"outline"))
        row.addStretch()
        row.addWidget(button("Commands",self.commands,"outline"))
        row.addWidget(button("Add multiple links",self.add_links,"red"))
        linkrow=panel(center,"box",9,11,True)
        self.link=LinkInput()
        self.link.setClearButtonEnabled(True)
        self.link.setPlaceholderText("Paste YouTube, Twitch or Kick links")
        self.link.setAccessibleName("YouTube, Twitch or Kick URLs")
        self.link.returnPressed.connect(self.start_import)
        self.link.multiple.connect(self.add_links)
        linkrow.addWidget(self.link,1)
        self.download=button("Download && scan",self.start_import,"outline")
        linkrow.addWidget(self.download)
        linkrow.addWidget(button("Recordings",self.recordings_folder,"flat"))
        prompt=strip(center,10)
        self.request8=QLineEdit()
        self.request8.setPlaceholderText("Describe an edit, e.g. make 5 vertical shorts with captions")
        self.request8.setClearButtonEnabled(True)
        self.request8.setAccessibleName("AI Director request")
        self.request8.returnPressed.connect(self.assist)
        prompt.addWidget(self.request8,1)
        prompt.addWidget(button("AI Director",self.assist,"outline"))
        flow=panel(center,"box",10,11,True)
        flow.addWidget(line("AUTOPILOT","eyebrow"))
        flow.addWidget(line("Pick the best moments across files and links.","heroSub"),1)
        flow.addWidget(button("Plan a batch",lambda:__import__("autopilot").dialog(self),"outline"))
        flow.addWidget(button("Post details",lambda:self.studio.open_page(self.studio.posts_tab),"flat"))
        rec=recent()
        if rec:
            title=strip(center)
            title.addWidget(line("Recent recordings","title"))
            title.addStretch()
            title.addWidget(line("Recordings  /  Videos  /  Downloads","sub"))
            items=panel(center,"box",3,8)
            for when,size,path in rec[:2]:
                row=strip(items,10)
                row.addSpacing(8)
                row.addWidget(line("MP4" if path.suffix.lower()==".mp4" else path.suffix[1:].upper(),"tiny"))
                name=path.name if len(path.name)<55 else path.name[:46]+"…"+path.suffix
                open_video=button(name,lambda p=path:self.import_files([p]),"flat")
                open_video.setToolTip(str(path))
                row.addWidget(open_video)
                row.addStretch()
                size_label=f"{size/1e9:.2f} GB" if size>=1e9 else f"{size/1e6:.1f} MB"
                row.addWidget(line(f"{size_label}     {datetime.fromtimestamp(when):%d %b}","sub"))
                row.addWidget(button("Open",lambda p=path:self.import_files([p]),"link"))
                row.addSpacing(10)
        page.addStretch()
        return shell.parentWidget()

    def quickstart(self):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self,"First highlight","1. Choose your game or Auto detect for named recordings.\n2. Browse local videos or add public links to the queue.\n3. Open Highlights to review scores and change the checklist.\n4. Try Auto edit with “Best 3 clips with zoom and titles”.\n5. Preview the final cut before exporting.\n\nUse Studio → Detection for speech, personal learning and game examples.")

    def build_editor(self):
        main=panel(pad=18,gap=14,row=True)
        left=panel(main,"box",8,15,weight=10)
        self.source_panel=left.parentWidget()
        row=strip(left)
        row.addWidget(line("Recording","title"))
        row.addStretch()
        self.video_label=line("","sub")
        row.addWidget(self.video_label)
        self.source=Monitor()
        self.source.changed.connect(self.drawn)
        left.addWidget(self.source,1)
        self.draw_tool=combo(["Draw facecam","Draw kill feed"])
        self.draw_tool.currentIndexChanged.connect(self.tool_changed)
        row=strip(left)
        row.addWidget(self.draw_tool,1)
        row.addWidget(button("Find face",self.find_face,"small"))
        row.addWidget(button("Reset feed",self.reset_feed,"small"))
        self.timeline=Timeline()
        self.timeline.seek.connect(self.seek)
        self.timeline.edge.connect(lambda key,t:getattr(self,key).setValue(t))
        self.timeline.setToolTip("Drag green handles to trim · double-click to zoom in or out · wheel to nudge 0.1 s")
        left.addWidget(self.timeline)
        row=strip(left)
        self.play_btn=button("Play",self.play,"small")
        self.play_btn.setFixedWidth(62)
        row.addWidget(self.play_btn)
        self.clock=line("","time")
        row.addWidget(self.clock)
        row.addStretch()
        row.addWidget(button("−1 s",lambda:self.seek(self.now()-1),"small"))
        row.addWidget(button("+1 s",lambda:self.seek(self.now()+1),"small"))
        self.review=button("Play cut",self.play_cut,"small")
        row.addWidget(self.review)
        sep=QFrame()
        sep.setObjectName("separator")
        left.addWidget(sep)
        row=strip(left)
        row.addWidget(line("Trim","title"))
        self.cut_duration=line("","sub")
        row.addWidget(self.cut_duration)
        row.addStretch()
        row.addWidget(button("+  Manual clip",self.add_manual,"flat"))
        row=strip(left)
        self.start,self.end=seconds(),seconds()
        self.setin=button("Set in",lambda:self.mark_time(True),"small")
        self.setout=button("Set out",lambda:self.mark_time(False),"small")
        for w in (self.setin,self.start,self.setout,self.end):
            row.addWidget(w, int(w in [self.start,self.end]))
        self.start.valueChanged.connect(self.trim)
        self.end.valueChanged.connect(self.trim)
        mid=panel(main,"box",10,15,weight=6)
        row=strip(mid)
        row.addWidget(line("Preview","title"))
        row.addStretch()
        self.canvas_label=line("9 : 16","pill")
        row.addWidget(self.canvas_label)
        self.vertical=Monitor(True)
        self.vertical.changed.connect(self.drawn)
        mid.addWidget(self.vertical,1)
        self.canvas_info=line("1080 × 1920   •   MP4","tiny")
        mid.addWidget(self.canvas_info,0,CENTER)
        mid.addWidget(button("Preview final cut",lambda:self.projects.preview(),"small"))
        right=panel(main,"box",10,12)
        right.parentWidget().setFixedWidth(304)
        tabs=self.tabs=QTabWidget()
        right.addWidget(tabs,1)
        hits=panel(gap=8)
        hits.setContentsMargins(0,9,0,0)
        tabs.addTab(hits.parentWidget(),"Clips")
        self.summary=line("Finding kills…","title")
        hits.addWidget(self.summary)
        self.summary_tip=line("","sub",True)
        hits.addWidget(self.summary_tip)
        filters=strip(hits)
        self.filter=combo(["All clips","1K","2K","3K","4K","ACE","Clutch?","Headshot?","Review","Favorites","Reactions","Funny","1 vs N?","Possible fails"])
        self.filter.currentIndexChanged.connect(self.filter_hits)
        filters.addWidget(self.filter,1)
        filters.addWidget(button("Rank",self.rank_hits,"small"))
        row=strip(hits)
        row.addWidget(button("Select all",lambda:self.check_all(True),"link"))
        row.addWidget(button("Clear",lambda:self.check_all(False),"flat"))
        self.only_visible=button("Only shown",self.check_visible,"small")
        self.only_visible.setToolTip("For this recording, include only clips matching this filter.")
        self.only_visible.hide()
        row.addWidget(self.only_visible)
        row.addStretch()
        self.hits=QListWidget()
        from PySide6.QtCore import QSize
        self.hits.setIconSize(QSize(48,27))
        self.hits.currentRowChanged.connect(self.select_clip)
        self.hits.itemChanged.connect(self.check_item)
        self.hits.itemDoubleClicked.connect(lambda _:self.review_cuts())
        hits.addWidget(self.hits,1)
        self.review_all=button("Review clips",self.review_cuts,"red")
        hits.addWidget(self.review_all)
        self.options=button("Clip timing",self.adjust_group,"outline")
        hits.addWidget(self.options)
        self.wide=QCheckBox("Also save landscape cuts")
        hits.addWidget(self.wide)
        tools=panel(gap=9)
        tools.setContentsMargins(0,12,0,0)
        tabs.addTab(tools.parentWidget(),"Create")
        self.stats=line("","sub",True)
        tools.addWidget(self.stats)
        for title,fn in [("Favorite", "favorite"),("Tag funny moment","funny"),("Correct events","correct"),
                         ("Select highlights…","pick"),("Arrange montage…","arrange"),("Preview final cut","preview")]:
            tools.addWidget(button(title,lambda f=fn:getattr(self.projects,f)(),"small"))
        tools.addWidget(line("Export the top highlights from each recording with the Story style and a montage. Set selection in Studio → Automation.","sub",True))
        tools.addWidget(button("Auto edit…",self.assist,"outline"))
        tools.addWidget(button("Create highlights",lambda:self.projects.create(),"red"))
        tools.addStretch()
        layout=panel(gap=10)
        layout.setContentsMargins(1,14,1,2)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(layout.parentWidget())
        tabs.addTab(scroll,"Layout")
        title=strip(layout)
        title.addWidget(line("Facecam","title"))
        title.addStretch()
        self.default_btn=button("Default",self.reset_layout,"small")
        self.default_btn.setToolTip("Restore the original facecam, zoom and kill feed for this recording.")
        title.addWidget(self.default_btn)
        self.mode=combo(["Gameplay only","In recording","Separate file"])
        self.mode.currentIndexChanged.connect(self.set_mode)
        layout.addWidget(self.mode)
        self.cam_file=button("Choose webcam file",self.pick_camera,"outline")
        layout.addWidget(self.cam_file)
        self.offset=seconds(-86400,86400)
        fieldrow(layout,"Sync offset",self.offset)
        self.offset.valueChanged.connect(self.config_changed)
        layout.addWidget(line("Webcam time = game time + offset. Use a shared sound to check sync.","sub",True))
        self.position=fieldrow(layout,"Camera",combo(["On top","Below"]))
        self.position.currentIndexChanged.connect(self.config_changed)
        layout.addWidget(line("Framing","title"))
        self.zoom=fieldrow(layout,"Game zoom",slider(100,170,100))
        self.feed=fieldrow(layout,"Feed width",slider(0,1050,756))
        for w in (self.zoom,self.feed):
            w.valueChanged.connect(self.config_changed)
        layout.addWidget(line("Redraw either box on the recording. Set feed width to zero to hide it.","sub",True))
        self.copy_layout=button("Apply layout to all files",self.apply_all,"outline")
        layout.addWidget(self.copy_layout)
        layout.addStretch()
        audio=panel(gap=12)
        audio.setContentsMargins(0,14,0,0)
        tabs.addTab(audio.parentWidget(),"Audio")
        audio.addWidget(line("Game audio","title"))
        self.game_track=combo([])
        audio.addWidget(self.game_track)
        self.gain=fieldrow(audio,"Volume",slider(0,150,100))
        audio.addSpacing(9)
        audio.addWidget(line("Microphone","title"))
        self.mic_track=combo([])
        audio.addWidget(self.mic_track)
        self.mic_gain=fieldrow(audio,"Volume",slider(0,150,100))
        for w in (self.game_track,self.mic_track):
            w.currentIndexChanged.connect(self.config_changed)
        for w in (self.gain,self.mic_gain):
            w.valueChanged.connect(self.config_changed)
        audio.addWidget(line("Each track is mixed once. Choose Off for both to export a silent clip.","sub",True))
        audio.addWidget(line("Playback monitors one track per file. Use Test mix to hear the exact output.","sub",True))
        self.mix_btn=button("Test mix",self.test_mix,"outline")
        audio.addWidget(self.mix_btn)
        audio.addStretch()
        return main.parentWidget()

    def build_live(self):
        main=panel(pad=32,gap=20,row=True)
        main.addStretch()
        setup=panel(main,"box",12,24)
        setup.parentWidget().setFixedWidth(500)
        setup.addWidget(line("Local OBS capture","heading"))
        self.live_game=fieldrow(setup,"Game",combo(["VALORANT","GTA VI","Bookmarks only",*[x for x in games.names() if x not in ("GTA VI","VALORANT",games.AUTO)]]))
        self.obs_info=line("Start the receiver first. In OBS choose Custom, then send your scene with these settings.","sub",True)
        setup.addWidget(self.obs_info)
        self.address=QLineEdit("rtmp://127.0.0.1:19358/live")
        self.address.setReadOnly(True)
        setup.addWidget(self.address)
        self.key=line("Stream key     valorant")
        self.key.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        setup.addWidget(self.key)
        self.live_cam=fieldrow(setup,"Facecam",combo(["Auto • top","Auto • below","Gameplay only","Last embedded crop"]))
        self.live_min=fieldrow(setup,"Kills per round (min)",integer(1,5,1))
        self.live_game.currentTextChanged.connect(lambda x:self.live_min.setEnabled(x=="VALORANT"))
        setup.addWidget(line("VALORANT uses round detection. Other profiles use activity and HUD examples. Bookmarks save the recent play on the next segment.","sub",True))
        self.live_start=button("Start live clipping",self.begin_live,"red")
        setup.addWidget(self.live_start)
        self.live_note=line("Ready","good",True)
        setup.addWidget(button("Bookmark recent play",lambda:self.projects.bookmark(),"small"))
        setup.addWidget(self.live_note)
        self.live_files=QListWidget()
        self.live_files.setMaximumHeight(105)
        self.live_files.itemDoubleClicked.connect(lambda item:self.review_saved(item.data(Qt.ItemDataRole.UserRole)))
        setup.addWidget(self.live_files)
        preview=panel(main,"box",14,16)
        preview.parentWidget().setFixedWidth(332)
        preview.addWidget(line("Latest segment","title"))
        self.live_monitor=Monitor(True)
        self.live_monitor.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        preview.addWidget(self.live_monitor,1)
        preview.addWidget(line("Updates after each scan","sub"),0,CENTER)
        main.addStretch()
        return main.parentWidget()

    def begin_live(self):
        destination=self.destination()
        if not destination:
            return
        cfg=Layout(position="bottom" if self.live_cam.currentIndex()==1 else "top")
        if self.live_cam.currentIndex()==3:
            if not self.active or self.active.layout.mode!="embedded":
                self.alert("Open a recording and draw the webcam box first.")
                return
            cfg=deepcopy(self.active.layout)
        settings=dict(before=LEAD_IN,after=REACTION,gap=KEEP_GAP,minimum=self.live_min.value(),full_round=True)
        auto=self.live_cam.currentIndex() in [0,1]
        settings["game12"]=self.live_game.currentText()
        if settings["game12"]!="VALORANT":cfg.feed_w=0
        self.live_files.clear()
        self.live_note.setText("Connecting…")
        self.bookmarks=queue.SimpleQueue()
        self.launch("live",lambda emit,s:live.capture(live.OBS,destination,cfg,emit,settings,s,auto,bookmarks=self.bookmarks))

    def show_page(self,page):
        self.pages.setCurrentWidget(page)
        self.home_btn.setVisible(page!=self.home)
        for w in (self.files,self.export_btn):
            w.setVisible(page==self.editor)

    def go_home(self):
        if self.task:
            return
        self.pause()
        self.resume.setVisible(bool(self.active))
        self.show_page(self.home)
        self.note("Ready")

    def open_path(self,path):
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve())))

    def folder(self):
        self.open_path(self.destination())

    def show_destination(self):
        path=str(self.export_dir)
        self.folder_name.setText(self.folder_name.fontMetrics().elidedText(path,Qt.TextElideMode.ElideLeft,235))
        self.folder_name.setToolTip(path)
        self.folder_btn.setToolTip("Change where RoundSnip saves MP4 files.\n"+path)

    def destination(self):
        try:
            if self.export_dir==DEFAULT_EXPORT:
                self.export_dir.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryFile(dir=self.export_dir):
                pass
            return self.export_dir
        except OSError:
            self.alert("The export folder is missing or read-only. Choose another with Export folder…")

    def choose_folder(self):
        selected=QFileDialog.getExistingDirectory(self,"Choose export folder",
                    str(self.export_dir if self.export_dir.is_dir() else ROOT))
        if not selected:
            return
        old=self.export_dir
        self.export_dir=Path(selected).resolve()
        if not self.destination():
            self.export_dir=old
            return
        self.settings.setValue("export/folder",str(self.export_dir))
        self.settings.sync()
        self.show_destination()
        self.last_saved=None
        self.state()
        self.note("New exports will be saved to "+str(self.export_dir))
        if self.settings.status()!=QSettings.Status.NoError:
            self.note("Folder changed for this session. The setting could not be saved.")

    def recordings_folder(self):
        links.RECORDINGS.mkdir(exist_ok=True)
        self.open_path(links.RECORDINGS)

    def assist(self):
        import director
        director.dialog(self,self.request8.text().strip())

    def add_links(self,value=""):
        if not self.task:intake.bulk(self.studio,value or self.link.text())

    def start_import(self):
        if self.task:
            return
        value=self.link.text().strip()
        if len(value.split())>1 or "/playlist?" in value or "," in value:return self.add_links(value)
        try:
            source=links.parse_link(value)
        except ValueError as exc:
            self.note(str(exc))
            self.link.setFocus()
            return
        if not extensions.installed("Links") and not __import__("shutil").which("yt-dlp"):
            self.note("Install the Links ZIP in Studio → System.")
            self.studio.open_page(self.studio.system_tab)
            return
        self.note(f"Checking {source.site}…")
        opts=self.studio.options()
        self.launch("link",lambda emit,stop:links.import_link(value,emit,stop,options=opts))

    def review_saved(self,selected=None):
        folder=Path(selected).parent if selected else self.export_dir
        files=sorted((p for p in list(folder.glob("*.mp4"))+
                      ([] if selected else [Path(out) for j in self.studio.jobs
                          if Path(j["folder"]).parent==folder for out in j.get("outputs",[]) if Path(out).is_file()])
                      if not p.name.endswith(".part.mp4")),
                     key=lambda p:p.stat().st_mtime_ns,reverse=True)
        if not files:
            self.note("No exported clips in this folder yet.")
            return
        files=saved_order(list(dict.fromkeys(files)))
        index=files.index(Path(selected)) if selected and Path(selected) in files else 0
        self.show_review(files,index)

    def review_cuts(self):
        if self.current() and not self.task:
            self.show_review(None,self.active.selected)

    def show_review(self,files,index):
        viewer=ReviewPlayer(self,files,index)
        viewer.exec()
        viewer.deleteLater()

    def note(self,text):
        self.status.setText(text)
        self.status.setToolTip(text)

    def alert(self,text):
        QMessageBox.warning(self,"RoundSnip",str(text)[:750])

    def state(self):
        busy=bool(self.task)
        self.home_btn.setEnabled(not busy)
        self.stop_btn.setVisible(busy)
        self.stop_btn.setEnabled(busy)
        self.progress.setVisible(busy)
        self.open_last.setVisible(bool(self.last_saved))
        self.live_start.setEnabled(not busy)
        self.home.setEnabled(not busy)
        self.download.setText("Importing…" if self.kind=="link" else "Download && scan")
        self.review_all.setEnabled(not busy and bool(self.current()))
        self.folder_btn.setEnabled(self.kind not in ("export","live"))
        for w in (self.live_cam,self.live_game):
            w.setEnabled(not busy)
        self.live_min.setEnabled(not busy and self.live_game.currentText()=="VALORANT")
        self.options.setEnabled(not busy and bool(self.active and self.active.doc))
        self.mix_btn.setEnabled(not busy and bool(self.current()))
        count=sum(c["checked"] for r in self.records for c in r.clips)
        self.export_btn.setText(f"Export selected  ({count})")
        self.export_btn.setEnabled(bool(count) and not busy)
        self.status_light.setText({"link":"●  Importing link","live":"●  Live capture"}.get(self.kind,"●  Local processing"))
        if self.active:
            clips=self.active.clips
            seconds=sum(clip_length(c) for c in clips if c["checked"])
            self.stats.setText(f"{len(clips)} clips · {sum(len(clip_marks(c)) for c in clips)} events · "
                f"{sum(bool(c.get('clutch') or c.get('opponents')) for c in clips)} possible clutches\n"
                f"Selected here · {seconds:.1f} s · ~{seconds*1.25:.0f} MB at 10 Mbps before effects")
        self.copy_layout.setEnabled(len(self.records)>1)
        # Keep the batch settings stable while processing a snapshot of checked cuts.
        self.editor.setEnabled(self.kind not in ("export","mix"))

    def launch(self,kind,fn):
        if kind=="scan":self.early=[];self.early_btn.hide()
        if self.task:
            return
        self.kind=kind
        self.warnings=[]
        self.task=Task(fn)
        self.task.update.connect(self.receive)
        self.task.finished.connect(self.finished)
        self.progress.setRange(0,0)
        self.state()
        self.task.start()

    def stop(self):
        if self.task:
            self.task.cancel.set()
            self.stop_btn.setEnabled(False)
            self.note("Finishing received segments…" if self.kind=="live" else "Stopping…")

    def receive(self,kind,value):
        if kind=="status":
            self.note(value)
            if self.kind=="live":
                self.live_note.setText(value)
        elif kind=="percent":
            self.progress.setRange(0,100)
            self.progress.setValue(value)
        elif kind=="candidates":
            self.early=(getattr(self,"early",[])+value)[-300:]
            self.early_btn.setText(f"Live picks  {len(self.early)}")
            self.early_btn.show()
        elif kind=="source":
            self.records.append(value)
            self.files.addItem(value.path.name)
            self.files.setItemData(len(self.records)-1,str(value.path),Qt.ItemDataRole.ToolTipRole)
            self.state()
        elif kind=="detected":
            r,rect=value
            r.detected_camera=rect
            if not r.edited:
                r.layout.mode,r.layout.camera="embedded",rect
                if r is self.active:
                    self.update_controls()
        elif kind=="clips":
            r,doc,clips=value
            if getattr(self,"library12",None) and r.path in self.library12:
                clips=self.library12[r.path]
                r.profile["game"]=clips[0].get("game",r.profile.get("game",""))
            r.doc=doc
            if r.profile.get("dedup",True):
                previous=[x for other in self.records if other is not r for x in other.clips if x.get("fingerprint")]
                for c in clips:
                    if not c.get("fingerprint"):continue
                    matches=[x for x in previous if scout.duplicate(c,x,False) and not x.get("duplicate")]
                    if not matches:continue
                    if c.get("checked") and all(scout.rank(c)>scout.rank(x) and not x.get("favorite") for x in matches):
                        for x in matches:x.update(duplicate=True,checked=False)
                        if self.active is not r and self.active:self.populate()
                    else:c.update(duplicate=True,checked=False)
            r.clips=clips+[c for c in r.clips if not c["marks"]]
            if r is self.active:
                self.populate()
        elif kind=="warning":
            self.warnings.append(value)
        elif kind=="failed":
            r,err=value
            r.message=err
            self.warnings.append(err)
            if r is self.active:
                self.populate()
        elif kind=="live_frame":
            jpg,m,cfg=value
            self.live_monitor.set_video(m,cfg)
            self.live_monitor.frame=QImage.fromData(jpg)
            self.live_monitor.update()
        elif kind=="published_file":self.completed_export(*value)
        elif kind=="saved":
            self.last_saved=value
            self.open_last.show()
            if self.kind=="live":
                item=QListWidgetItem(value.name)
                item.setData(Qt.ItemDataRole.UserRole,str(value))
                self.live_files.insertItem(0,item)
                self.live_note.setText(f"{self.live_files.count()} clips saved   ·   Listening…")

    def finished(self):
        task,kind=self.task,self.kind
        if kind=="scan":self.library12=None
        self.task=None
        self.kind=""
        self.state()
        task.deleteLater()
        if kind=="scan" and not self.records:
            self.show_page(self.home)
        if task.problem:
            if kind=="scan":self.auto_plan=None
            self.note(task.problem)
            if kind=="live":
                self.live_note.setText("Capture ended")
            if task.problem!="Stopped":
                self.alert(task.problem)
            return
        if kind=="autopilot10":
            if not task.cancel.is_set():
                sources,skipped,options,recipe=task.result
                if skipped:self.alert(f"{skipped} link(s) could not be collected. Continuing with {len(sources)} recording(s).")
                self.auto_plan=(recipe,False)
                self.import_files(sources,options=options)
            return
        if kind=="vision9":
            __import__("control9").vision_result(self,task.result)
            return
        if kind=="compare9":
            __import__("control9").compare_result(self,task.result)
            return
        if kind=="inspect":
            QMessageBox.information(self,"Video check",task.result)
            return
        if kind=="pack":
            self.studio.pack_status()
            self.note(task.result+" add-on installed.")
            return
        if kind=="restore":
            self.projects.loaded(task.result)
            return
        if kind=="link":
            if task.cancel.is_set():
                self.note("Import stopped")
                return
            source=task.result
            self.link.clear()
            self.import_files([source.path])
            return
        if kind=="scan":
            self.projects.tick(True)
            count=sum(len(r.clips) for r in self.records)
            self.note(("Stopped" if task.cancel.is_set() else "Ready")+f"   ·   {count} clips from {len(self.records)} recording(s)   ·   Review before exporting")
            if self.active and self.current() is None:
                self.summary.setText("No clips yet")
                self.summary_tip.setText("Find a missed moment in the recording, then choose + Manual clip.")
        elif kind=="face":
            rec,rect=task.result
            if rect:
                rec.layout.camera,rec.layout.mode=rect,"embedded"
                rec.edited=True
                if rec is self.active:
                    self.update_controls()
                self.note("Facecam found   ·   Drag on the recording to refine the box")
            else:
                self.note("No reliable face found. Drag a box over the webcam on the recording.")
        elif kind=="export":
            made,skipped=task.result
            self.note(f"Exported {made} files to {self.export_dir.name}   ·   {skipped} existing files skipped")
        elif kind=="mix":
            self.note("Playing the rendered audio mix")
            self.show_review([task.result],0)
        elif kind=="live":
            self.live_note.setText(f"Capture ended   ·   {task.result} saved")
            self.note(self.live_note.text())
        if self.warnings:
            self.alert("\n".join(self.warnings))
        if kind=="scan" and self.auto_plan:
            import director
            recipe,export=self.auto_plan
            self.auto_plan=None
            if self.records and not task.cancel.is_set():director.apply(self,recipe,export and not self.warnings)

    def browse(self,scan=True):
        if self.task:
            return
        names,_=QFileDialog.getOpenFileNames(self,"Open recordings",str(Path.home()/"Downloads"),VIDEO_FILTER)
        self.import_files([Path(n) for n in names],scan)

    def dragEnterEvent(self,e):
        if not self.task and any(Path(u.toLocalFile()).suffix.lower() in EXTS
                                 or any(links.domain(u.host().lower(),h) for h in links.SOCIAL)
                                 for u in e.mimeData().urls()):
            e.acceptProposedAction()
            self.hover(True)

    def hover(self,enabled):
        self.drop.setProperty("hover",enabled)
        self.drop.style().polish(self.drop)

    def dragLeaveEvent(self,e):
        self.hover(False)

    def dropEvent(self,e):
        self.hover(False)
        paths=[Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        remote=[u.toString() for u in e.mimeData().urls() if not u.isLocalFile()]
        if len(remote)>1 or (paths and remote):
            if paths:self.studio.enqueue(paths)
            self.add_links("\n".join(remote))
            e.acceptProposedAction()
            return
        if not paths and e.mimeData().urls() and not self.task:
            self.go_home()
            self.link.setText(e.mimeData().urls()[0].toString())
            self.start_import()
            e.acceptProposedAction()
            return
        self.import_files([p for p in paths if p.suffix.lower() in EXTS])
        e.acceptProposedAction()

    def import_files(self,paths,scan=True,options=None):
        if self.task or not paths:
            return
        self.projects.tick(True)
        self.projects.reset()
        self.pause()
        self.active=None
        self.game.setSource(QUrl())
        self.webcam.setSource(QUrl())
        self.clear_previews()
        self.preview_tmp=tempfile.TemporaryDirectory(prefix="RoundSnip-",ignore_cleanup_errors=True)
        preview_folder=Path(self.preview_tmp.name)
        self.records.clear()
        self.resume.hide()
        self.files.clear()
        self.hits.clear()
        self.last_saved=None
        self.tabs.setCurrentIndex(0)
        self.filter.setCurrentIndex(0)
        self.show_page(self.editor)
        self.note("Opening recording…")
        profile=options or self.studio.options()
        self.launch("scan",lambda emit,s:inspect_files(list(dict.fromkeys(paths)),emit,s,scan,preview_folder,profile))

    def clear_previews(self):
        if self.preview_tmp:
            self.preview_tmp.cleanup()
            self.preview_tmp=None

    def choose(self,idx):
        if idx<0:
            return
        self.pause()
        r=self.active=self.records[idx]
        self.video_label.setText(f"{r.profile.get('game','')}   ·   {r.meta['width']} × {r.meta['height']}")
        for canvas in (self.source,self.vertical):
            canvas.set_video(r.meta,r.layout)
            canvas.frame=QImage.fromData(r.initial)
        self.timeline.focused=False
        self.timeline.duration=r.meta["duration"]
        self.timeline.levels=r.levels if r.profile.get("wave") else []
        self.timeline.position=0
        self.timeline.update()
        self.pending_seek=None
        url=QUrl.fromLocalFile(str((r.playback_path or r.path).resolve()))
        if self.game.source()!=url:
            self.game.setSource(url)
            self.game.pause()
        self.update_controls()
        self.populate()

    def now(self):
        return self.game.position()/1000

    def refresh_preview(self,*_):
        if self.active:
            self.on_position(self.game.position())
            self.vertical.update()

    def preview_format(self,*_):
        fmt=self.studio.fields["format"].currentText()
        self.vertical.height_px={"1:1":1080,"4:5":1350}.get(fmt,1920)
        self.canvas_label.setText(fmt if ":" in fmt else "Source")
        self.canvas_info.setText("Landscape · use final preview" if ":" not in fmt else f"1080 × {self.vertical.height_px}  •  MP4")
        self.vertical.guides=self.studio.fields["guides"].isChecked()
        self.vertical.update()

    def preview_image(self,frame,channel):
        height,fps=insights.PERFORMANCE[self.studio.preview_speed()]
        now=time.monotonic()
        if self.game.isPlaying() and now-self.projects.last_frame.get(channel,-1)<.95/fps:return None
        self.projects.last_frame[channel]=now
        image=frame.toImage()
        if image.height()>height:image=image.scaledToHeight(height,Qt.FastTransformation)
        return image

    def game_frame(self,frame):
        if frame.isValid() and self.active:
            image=self.preview_image(frame,"game")
            if image is not None and not image.isNull():
                self.source.frame=self.vertical.frame=image
                if self.current() and abs(self.now()-self.current()["start"])<.5:
                    item=self.hits.item(self.active.selected)
                    if item and item.icon().isNull():
                        with QSignalBlocker(self.hits):item.setIcon(QIcon(QPixmap.fromImage(image.scaledToWidth(96))))
                self.redraw()

    def web_frame(self,frame):
        if frame.isValid():
            image=self.preview_image(frame,"web")
            if image is None:return
            self.vertical.camera=image
            self.vertical.update()

    def camera_loaded(self,status):
        if self.active and status==QMediaPlayer.MediaStatus.LoadedMedia:
            self.webcam.setPosition(max(0,round((self.now()+self.active.layout.offset)*1000)))
            self.mix_audio()

    def redraw(self):
        self.source.update()
        self.vertical.update()

    def play_state(self,state):
        self.play_btn.setText("Pause" if state==QMediaPlayer.PlaybackState.PlayingState else "Play")

    def media_changed(self,status):
        if status in (QMediaPlayer.MediaStatus.LoadedMedia,QMediaPlayer.MediaStatus.BufferedMedia):
            if self.pending_seek is not None:
                t=self.pending_seek
                self.pending_seek=None
                self.seek(t)
            self.mix_audio()

    def on_position(self,pos):
        if not self.active:
            return
        t=pos/1000
        c=self.current()
        style=self.studio.fields
        marks=clip_marks(c) if c else []
        self.vertical.guides=style["guides"].isChecked()
        self.vertical.punch=style["zoom"].isChecked() and any(m-.38<=t<=m+.52 for m in marks)
        self.vertical.reaction=bool(style["dynamic"].isChecked() and marks and marks[-1]+.18<t<marks[-1]+2.38)
        self.vertical.count=sum(m<=t for m in marks) if style["counter"].isChecked() and any(m<=t<m+2 for m in marks) else 0
        self.vertical.brand=creator.clean(style["brand"].text())
        self.vertical.show_feed=not c or self.source.tool=="feed" or show_feed(c,t)
        self.clock.setText(f"{stamp(t)}  /  {stamp(self.active.meta['duration'])}")
        self.timeline.position=t
        self.timeline.update()
        if self.end_at is not None and t>=self.end_at:
            self.pause()
        elif self.end_at is not None and c and self.game.isPlaying():
            target=skip_to(c,t)
            if target>t+.0005:
                self.seek(target)
                self.end_at=c["end"]
                return
        if self.active.layout.mode=="separate":
            target=pos+round(self.active.layout.offset*1000)
            if abs(self.webcam.position()-target)>160 and target>=0:
                self.webcam.setPosition(target)

    def seek(self,t):
        if not self.active:
            return
        self.end_at=None
        t=clamp(t,0,max(0,self.active.meta["duration"]-.05))
        if self.game.mediaStatus()==QMediaPlayer.MediaStatus.LoadingMedia:
            self.pending_seek=t
            return
        self.game.setPosition(round(t*1000))
        if self.active.layout.mode=="separate":
            self.webcam.setPosition(max(0,round((t+self.active.layout.offset)*1000)))
        self.on_position(round(t*1000))

    def pause(self):
        self.end_at=None
        self.game.pause()
        self.webcam.pause()

    def play(self):
        if not self.active or self.pages.currentWidget()!=self.editor:
            return
        if self.game.isPlaying():
            self.pause()
        else:
            c=self.current()
            if c and abs(self.now()-c["start"])<.05:
                self.end_at=c["end"]
            self.game.play()
            if self.active.layout.mode=="separate":
                self.webcam.play()

    def play_cut(self):
        c=self.current()
        if c:
            self.pause()
            self.seek(c["start"])
            self.end_at=c["end"]
            self.play()

    def current(self):
        if self.active and 0 <= self.active.selected < len(self.active.clips):
            return self.active.clips[self.active.selected]

    def summary_text(self,c):
        n=len(clip_marks(c))
        tag="ACE" if n>=5 else f"{n}K" if n else "Peak" if "peak" in c else "Cut"
        if c.get("event"):tag=(tag+" " if n else "")+c["event"][:14]
        if c.get("opponents"):tag+=f" 1v{c['opponents']}"+(" CL?" if c.get("clutch") else "?")
        elif c.get("clutch"):tag+="  CL?"
        if c.get("reaction"):tag+=" Reaction?"
        if c.get("favorite"):tag="Fav "+tag
        if c.get("funny"):tag+=" Fun"
        if c.get("fail"):tag="Fail?"
        if c.get("confidence",1)<.7:tag+="  ?"
        score=f"{c['score']}  " if "score" in c else ""
        if c.get("duplicate"):tag+=" · Repeat"
        if c.get("excluded"):tag+=" · "+c["excluded"]
        if c.get("round"):
            return score+f" M{c['match']} R{c['round']:02d}   ·   {tag}    {stamp(c['start'])}    {clip_length(c):.1f}s"
        return score+f" {tag}    {stamp(c['start'])} – {stamp(c['end'])}    {clip_length(c):.1f}s"

    def rank_hits(self):
        if not self.active:return
        personal=self.studio.options().get("personal")
        self.active.clips.sort(key=lambda c:(-automation.predicted(c) if personal else -scout.rank(c),c["start"]))
        self.active.selected=0
        self.populate()

    def filter_hits(self,*_):
        self.only_visible.setVisible(self.filter.currentIndex()!=0)
        if not self.active:return
        mode=self.filter.currentIndex()
        event=self.filter.currentData()
        for i,c in enumerate(self.active.clips):
            item=self.hits.item(i)
            if not item:continue
            n=len(clip_marks(c))
            visible=(mode==0 or (1<=mode<=4 and n==mode) or (mode==5 and n>=5) or
                    (mode==6 and c.get("clutch")) or (mode==7 and c.get("heads")) or
                    (mode==8 and c.get("confidence",1)<.7) or (mode==9 and c.get("favorite")) or
                    (mode==10 and c.get("reaction")) or (mode==11 and c.get("funny")) or (mode==12 and c.get("opponents")) or (mode==13 and c.get("fail")))
            if event:visible=c.get("event")==event or event in c.get("also",[])
            visible=bool(visible)
            item.setHidden(not visible)
        shown=[i for i in range(self.hits.count()) if not self.hits.item(i).isHidden()]
        self.only_visible.setEnabled(bool(shown))
        if shown and self.hits.currentRow() not in shown:self.hits.setCurrentRow(shown[0])
        self.summary.setText(f"{len(shown)} of {self.hits.count()} clips" if mode else f"{self.hits.count()} clips")

    def populate(self):
        r=self.active
        if not r:
            return
        with QSignalBlocker(self.filter):
            tag=self.filter.currentData()
            while self.filter.count()>14:self.filter.removeItem(14)
            events={item for c in r.clips for item in [c.get("event"),*c.get("also",[])] if item}
            for name in sorted(events):self.filter.addItem(name,name)
            if tag:self.filter.setCurrentIndex(max(0,self.filter.findData(tag)))
        with QSignalBlocker(self.hits):
            self.hits.clear()
            for c in r.clips:
                item=QListWidgetItem(self.summary_text(c))
                item.setCheckState(CHECK if c["checked"] else Qt.CheckState.Unchecked)
                item.setToolTip("Kills   "+"  ·  ".join(map(stamp,clip_marks(c))) if c["marks"] else "Manual cut")
                if c.get("reason"):item.setToolTip(c["reason"])
                if c.get("also"):item.setToolTip(item.toolTip()+" · "+", ".join(sorted(set(c["also"]))))
                if c.get("detection") is not None:
                    item.setToolTip(item.toolTip()+f"\nDetection evidence {c['detection']}/100")
                if c.get("partial"):
                    item.setToolTip(item.toolTip()+"\nReplay skips ahead or ends before the result.")
                if "confidence" in c:
                    item.setToolTip(item.toolTip()+f"\nEvidence score {c['confidence']:.0%} · {c['heads']} possible headshots\n"+c["evidence"])
                if "score" in c:
                    item.setToolTip(f"Highlight {c['score']}/100   ·   "+c.get("why","")+"\n"+item.toolTip())
                self.hits.addItem(item)
            if r.clips:
                r.selected=clamp(r.selected,0,len(r.clips)-1)
                self.hits.setCurrentRow(r.selected)
        self.summary.setText(f"{len(r.clips)} clips" if r.clips else ("Scanning…" if self.task and r.doc is None else "No clips yet"))
        tip="Double-click a clip to review it."
        if r.doc:
            groups=round_groups(r.doc)
            scored=sum(len(es) for _,_,label,es in groups if label)
            extras=sum(len(es) for _,_,label,es in groups if not label)
            if scored:
                if r.doc.get("replay"):
                    partial=sum(bool(c.get("partial")) for c in r.clips)
                    tip=f"Replay · {scored} kills matched to the main player."
                    if partial:
                        tip+=f" {partial} rounds have no recorded ending."
                elif r.options.get("full_round",True):
                    tip=f"{r.options['before']}s before the first kill through the round result."
                else:
                    tip=f"{scored} kills in rounds. {r.options['before']}s before each fight."
                if extras:
                    tip+=f" {extras} outside rounds " + ("included." if r.options["include_extra"] else "hidden in Clip timing.")
            elif extras:
                tip="No round markers for these kills. Nearby kills are grouped by time."
        if r.message:
            tip="Scan failed. You can still trim manually."
        elif r.clips and r.profile.get("game") not in (*games.NATIVE,None):
            tip="Activity suggestions and matched examples. Hover to see the evidence."
        elif not r.clips:
            tip="Review the recording or add a manual cut." if r.doc else "Searching the original kill feed."
        self.summary_tip.setText(tip)
        self.timeline.clips=r.clips
        self.timeline.levels=r.levels if r.profile.get("wave") else []
        self.timeline.setFixedHeight(52 if self.timeline.levels else 30)
        self.select_clip(r.selected if r.clips else -1)
        if r.clips:self.filter_hits()
        self.state()

    def select_clip(self,index):
        if not self.active:
            return
        self.active.selected=index
        c=self.current()
        self.timeline.active=c
        self.timeline.update()
        for widget in [self.start,self.end,self.review,self.setin,self.setout]:
            widget.setEnabled(bool(c))
        self.cut_duration.setText("")
        if c:
            self.pause()
            self.seek(c["start"])
            self.trim_lock=True
            for w,k in [(self.start,"start"),(self.end,"end")]:
                w.setMaximum(self.active.meta["duration"])
                w.setValue(c[k])
            self.trim_lock=False
            self.cut_duration.setText(f"{clip_length(c):.2f} s")

    def trim(self):
        c=self.current()
        if not c or self.trim_lock:
            return
        a,b=self.start.value(),min(self.end.value(),self.active.meta["duration"])
        if b-a < .1:
            setval(self.start,c["start"])
            setval(self.end,c["end"])
            self.note("The end must be at least 0.1 s after the start.")
            return
        c.update(start=a,end=b)
        self.cut_duration.setText(f"{clip_length(c):.2f} s")
        self.hits.item(self.active.selected).setText(self.summary_text(c))
        self.hits.item(self.active.selected).setToolTip("Kills   "+"  ·  ".join(map(stamp,clip_marks(c))) if c["marks"] else "Manual cut")
        self.timeline.update()
        self.seek(a if self.sender()==self.start else b-.05)

    def mark_time(self,start):
        (self.start if start else self.end).setValue(self.now())

    def add_manual(self):
        r=self.active
        if r:
            t=self.now()
            r.clips.append(dict(start=max(0,t-r.options["before"]),
                                end=min(r.meta["duration"],t+r.options["after"]),marks=[],checked=True))
            r.selected=len(r.clips)-1
            self.tabs.setCurrentIndex(0)
            self.populate()

    def check_item(self,item):
        i=self.hits.row(item)
        if self.active and 0<=i<len(self.active.clips):
            self.active.clips[i]["checked"]=item.checkState()==CHECK
            self.active.clips[i]["reviewed"]=True
            self.state()

    def check_visible(self):
        if not self.active:return
        with QSignalBlocker(self.hits):
            for i,c in enumerate(self.active.clips):
                c["checked"]=not self.hits.item(i).isHidden()
                self.hits.item(i).setCheckState(CHECK if c["checked"] else Qt.CheckState.Unchecked)
        self.state()

    def check_all(self,checked):
        if not self.active:
            return
        with QSignalBlocker(self.hits):
            for i,c in enumerate(self.active.clips):
                if self.hits.item(i).isHidden():continue
                c["checked"]=checked
                self.hits.item(i).setCheckState(CHECK if checked else Qt.CheckState.Unchecked)
        self.state()

    def adjust_group(self):
        from PySide6.QtWidgets import QDialog
        r=self.active
        if not r or not r.doc:
            return
        win=QDialog(self)
        win.setWindowTitle("Clip timing")
        win.setMinimumWidth(356)
        pane=QVBoxLayout(win)
        pane.setContentsMargins(20,20,20,20)
        pane.setSpacing(10)
        pane.addWidget(line("One clip per round","title"))
        scored=any(label for _,_,label,_ in round_groups(r.doc))
        full=QCheckBox("Play through the round result")
        full.setChecked(scored and r.options.get("full_round",True))
        if scored:
            pane.addWidget(full)
            pane.addWidget(line("Start before the first kill and keep everything until the round ends. Turn this off for shorter highlights.","sub",True))
        else:
            pane.addWidget(line("No round markers were found for these kills. Nearby kills are grouped by time.","sub",True))
        boxes={}
        for name,title,lo,hi in [("minimum","Minimum kills",1,5),("before","Before each fight (s)",0,20),
                                  ("after","Reaction (s)",1,12),("gap","Keep gaps up to (s)",1,20)]:
            boxes[name]=fieldrow(pane,title,integer(lo,hi,r.options[name]))
        skip=QCheckBox("Skip long waits between kills in a round")
        skip.setChecked(r.options["skip_idle"])
        if scored:
            pane.addWidget(skip)
        extra=QCheckBox("Include kills outside detected rounds")
        extra.setChecked(r.options["include_extra"])
        if scored:
            pane.addWidget(extra)
        def timing_controls():
            skip.setEnabled(not full.isChecked())
            for name in ("after","gap"):
                boxes[name].setEnabled(not full.isChecked() or extra.isChecked())
        full.toggled.connect(timing_controls)
        extra.toggled.connect(timing_controls)
        timing_controls()
        pane.addWidget(line("Regrouping resets trims and checkmarks for detected clips in this recording. Manual cuts stay.","sub",True))
        pane.addWidget(button("Regroup clips",win.accept,"red"))
        if win.exec():
            r.options={name:box.value() for name,box in boxes.items()}
            r.options.update(full_round=full.isChecked(),skip_idle=skip.isChecked(),include_extra=extra.isChecked())
            r.clips=hud.enrich(highlights(r.doc,**r.options),r.doc)+[c for c in r.clips if not c["marks"]]
            r.selected=0
            self.populate()
        win.deleteLater()

    def tool_changed(self):
        self.source.tool="feed" if self.draw_tool.currentIndex() else "camera"
        self.on_position(self.game.position())
        self.redraw()

    def drawn(self,kind,value):
        if not self.active:
            return
        cfg=self.active.layout
        if kind=="move":
            cfg.feed_x,cfg.feed_y=value
            x,y,_,_=cfg.geometry(self.active.meta,self.vertical.height_px)["inset"]
            cfg.feed_x,cfg.feed_y=x,y
        elif kind=="camera":
            cfg.camera=value
            cfg.mode="embedded"
            self.active.edited=True
            self.update_controls()
        else:
            cfg.feed=value
            self.draw_tool.setCurrentIndex(0)
        self.redraw()

    def reset_layout(self):
        r=self.active
        if not r:
            return
        self.pause()
        cfg=r.layout
        defaults=Layout(camera=r.detected_camera,mode="embedded" if r.detected_camera else "none")
        for key in ("mode","camera","external","offset","position","zoom","feed","feed_x","feed_y","feed_w"):
            setattr(cfg,key,getattr(defaults,key))
        r.cam_meta=None
        r.edited=False
        if cfg.audio>=len(r.meta["audio"]):
            cfg.audio=0 if r.meta["audio"] else -1
        self.draw_tool.setCurrentIndex(0)
        self.update_controls()
        self.note("Restored the original framing for this recording.")

    def reset_feed(self):
        if self.active:
            cfg=self.active.layout
            cfg.feed,cfg.feed_x,cfg.feed_y,cfg.feed_w=FEED,162,96,756
            self.draw_tool.setCurrentIndex(0)
            setval(self.feed,756)
            self.redraw()

    def find_face(self):
        if self.task:
            self.note("A scan is running. You can draw the facecam box now.")
            return
        if self.active:
            self.pause()
            r,t=self.active,self.now()
            self.draw_tool.setCurrentIndex(0)
            self.note("Looking for the webcam near this frame…")
            self.launch("face",lambda emit,s:(r,facecam.find(r.path,r.meta["duration"],t,s)))

    def set_mode(self,index):
        if not self.active:
            return
        r=self.active
        if index==2 and not r.layout.external:
            self.pick_camera()
            self.update_controls()
            return
        if index==1 and not r.layout.camera:
            self.draw_tool.setCurrentIndex(0)
            self.note("Draw a box around the webcam on the recording.")
            setval(self.mode,0)
            index=0
        r.layout.mode=["none","embedded","separate"][index]
        r.edited=True
        self.update_controls()

    def pick_camera(self):
        r=self.active
        if not r:
            return
        self.pause()
        name,_=QFileDialog.getOpenFileName(self,"Choose synchronized webcam video",str(r.path.parent),VIDEO_FILTER)
        if name:
            try:
                r.cam_meta=probe(name)
                r.layout.mode="separate"
                r.layout.external=name
                r.edited=True
                self.update_controls()
            except Exception as exc:
                self.alert(exc)

    def update_controls(self):
        r=self.active
        cfg=r.layout
        for w,val in [(self.mode,["none","embedded","separate"].index(cfg.mode)),
                      (self.position,int(cfg.position=="bottom")),(self.offset,cfg.offset),
                      (self.zoom,cfg.zoom),(self.feed,cfg.feed_w),(self.gain,cfg.game_volume),
                      (self.mic_gain,cfg.mic_volume)]:
            setval(w,val)
        separate=cfg.mode=="separate"
        self.offset.setEnabled(separate)
        self.position.setEnabled(cfg.mode!="none")
        self.cam_file.setText("Change webcam file" if separate else "Choose webcam file")
        tracks=[f"Game {i+1}  ·  {title}" for i,title in enumerate(r.meta["audio"])]
        if separate and r.cam_meta:
            tracks += [f"Webcam {i+1}  ·  {title}" for i,title in enumerate(r.cam_meta["audio"])]
        for w,field in [(self.game_track,"audio"),(self.mic_track,"mic")]:
            with QSignalBlocker(w):
                w.clear()
                w.addItems(["Off"]+tracks)
                if getattr(cfg,field)>=len(tracks):
                    setattr(cfg,field,-1)
                w.setCurrentIndex(getattr(cfg,field)+1)
        url=QUrl.fromLocalFile(cfg.external) if separate else QUrl()
        if url!=self.webcam.source():
            self.webcam.setSource(url)
            if separate:
                self.webcam.pause()
                self.webcam.setPosition(max(0,round((self.now()+cfg.offset)*1000)))
            else:
                self.vertical.camera=QImage()
        self.mix_audio()
        self.redraw()

    def config_changed(self):
        if not self.active:
            return
        cfg=self.active.layout
        cfg.position="bottom" if self.position.currentIndex() else "top"
        cfg.zoom=self.zoom.value()
        cfg.feed_w=self.feed.value()
        cfg.offset=self.offset.value()
        if self.sender()==self.offset:
            self.webcam.setPosition(max(0,round((self.now()+cfg.offset)*1000)))
        cfg.audio=self.game_track.currentIndex()-1
        cfg.mic=self.mic_track.currentIndex()-1
        cfg.game_volume=self.gain.value()
        cfg.mic_volume=self.mic_gain.value()
        self.mix_audio()
        self.redraw()

    def mix_audio(self):
        # Never mutate QAudioOutput while Qt's decoder is emitting mediaStatusChanged.
        self.mix_timer.start(25)

    def apply_mix(self):
        if not self.active or not self.isVisible():return
        cfg=self.active.layout
        base=len(self.active.meta.get("audio",[]))
        for player,out,offset in [(self.game,self.audio,0),(self.webcam,self.web_audio,base)]:
            if player.source().isEmpty() or player.mediaStatus()==QMediaPlayer.LoadingMedia:continue
            muted=True
            tracks=len(player.audioTracks())
            for num,volume in [(cfg.audio,cfg.game_volume),(cfg.mic,cfg.mic_volume)]:
                if 0<=num-offset<tracks and volume:
                    if player.activeAudioTrack()!=num-offset:player.setActiveAudioTrack(num-offset)
                    target=min(1,volume/100)
                    if abs(out.volume()-target)>.001:out.setVolume(target)
                    muted=False
                    break
            if out.isMuted()!=muted:out.setMuted(muted)

    def apply_all(self):
        r=self.active
        if r.layout.mode=="separate":
            self.alert("Choose and synchronize separate webcam files individually.")
            return
        for other in self.records:
            cfg=other.layout
            for attr in ("mode","camera","position","zoom","feed","feed_w","feed_x","feed_y"):
                setattr(cfg,attr,getattr(r.layout,attr))
            other.edited=True
        self.note("Applied framing to all loaded recordings. Check each camera position.")

    def test_mix(self):
        if not self.current() or self.task:
            return
        self.pause()
        r=self.active
        cfg=deepcopy(r.layout)
        clip=deepcopy(self.current())
        # Include the first kill and some reaction audio even with a long lead-in.
        remaining=6
        marks=clip_marks(clip)
        if marks and marks[0]-clip["start"]>4:
            clip["start"]=marks[0]-4
        for a,b in clip_spans(clip):
            clip["end"]=min(b,a+remaining)
            remaining-=b-a
            if remaining<=0:
                break
        path=output_path(clipper.RUNTIME/"previews",r.path,clip,cfg)
        def preview(emit,stop):
            render_clip(r.path,r.meta,cfg,clip,path,lambda p:emit("percent",round(p*100)),stop)
            return path
        self.note("Rendering up to six seconds to check sync and audio…")
        self.launch("mix",preview)

    def export(self,auto=False):
        if self.task or self.pages.currentWidget()!=self.editor:
            return
        self.pause()
        profile=self.studio.options()
        if auto:profile.update(creator.STYLES["Story"],montage=True)
        also_wide=self.wide.isChecked()
        jobs=[(r.path,r.meta,deepcopy(r.layout),dict(deepcopy(c),game=c.get("game") or r.profile.get("game","")),wide) for r in self.records
              for c in r.clips if c["checked"] for wide in ([False,True] if self.wide.isChecked() and
                    profile.get("format")!="Original landscape" else [False])]
        if not jobs:
            return
        destination=self.destination()
        if not destination:
            return
        def execute(emit,stop):
            made=skipped=0
            rendered=[]
            settings=profile.copy()
            if sum(not j[-1] for j in jobs)>1 and settings.get("montage") and (settings.get("continuous") or settings.get("beat") or settings.get("narration")):settings["music"]=""
            for i,(path,meta,cfg,c,wide) in enumerate(jobs):
                if stop.is_set():
                    raise Cancelled()
                emit("status",f"Rendering {i+1} / {len(jobs)}   ·   {path.name[:52]}")
                try:
                    out,ok=editing.deliver(path,meta,cfg,c,destination,settings,
                              lambda pct:emit("percent",round(100*(i+pct)/len(jobs))),stop,wide)
                    made+=int(ok)
                    skipped+=int(not ok)
                    if not wide:rendered.append(out)
                    emit("saved",out)
                    if ok:emit("published_file",(out,dict(c),"Clip"))
                    if not wide:
                        for variant in __import__("intelligence").variants(settings):
                            if variant["format"]=="Original landscape" and also_wide:continue
                            emit("status","Rendering extra version · "+variant["format"])
                            extra,success=editing.deliver(path,meta,cfg,c,destination,variant,None,stop)
                            made+=int(success)
                            skipped+=int(not success)
                            emit("saved",extra)
                except Cancelled:
                    raise
                except Exception as exc:
                    emit("warning",f"{path.name}  {stamp(c['start'])}   {exc}")
            if profile.get("montage") and len(rendered)>1:
                emit("status","Building montage…")
                prior=set(Path(destination).glob("*.mp4"))
                out=editing.montage(rendered,destination,stop,lambda f:emit("percent",round(f*100)),profile)
                emit("saved",out)
                if out not in prior:emit("published_file",(out,dict(_copy10=profile.get("_montage10",{})),"Montage"))
            return made,skipped
        self.launch("export",execute)

    def changeEvent(self,event):
        super().changeEvent(event)
        if (event.type()==QEvent.WindowStateChange and self.isMinimized() and hasattr(self,"studio")
            and self.studio.fields["tray"].isChecked() and QSystemTrayIcon.isSystemTrayAvailable()):
            self.studio.tray.show()
            QTimer.singleShot(0,self.hide)

    def closeEvent(self,event):
        if self.studio.busy_on_close():
            self.note("Pausing background work. Close again when the queue stops.")
            event.ignore()
            return
        if self.task and self.task.isRunning():
            self.stop()
            self.note("Stopping safely. Close again when processing finishes.")
            event.ignore()
            return
        if self.publisher and not self.publisher.close():
            self.note("Stopping YouTube activity. Close again when the transfer pauses.")
            event.ignore()
            return
        self.projects.tick(True)
        self.mix_timer.stop()
        self.game.stop()
        self.game.setSource(QUrl())
        self.webcam.stop()
        self.clear_previews()
        event.accept()


def create_app():
    existing=QApplication.instance()
    if existing and existing.property("roundsnip_ready"):return existing
    app=existing or QApplication(sys.argv)
    app.setProperty("roundsnip_ready",True)
    if os.name=="nt":
        from PySide6.QtGui import QFontDatabase
        for font in ("arial.ttf","arialbd.ttf","Nirmala.ttf","NirmalaB.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.getenv("WINDIR","C:/Windows"))/"Fonts"/font))
    app.setApplicationName("RoundSnip")
    app.setStyle("Fusion")
    palette=app.palette()
    for role,color in [(QPalette.ColorRole.Window,"#15161b"),(QPalette.ColorRole.Text,"#f5f6f8"),
                       (QPalette.ColorRole.Base,"#191a20"),(QPalette.ColorRole.WindowText,"#f5f6f8"),
                       (QPalette.ColorRole.Button,"#282a32"),(QPalette.ColorRole.ButtonText,"#f5f6f8"),
                       (QPalette.ColorRole.Highlight,"#bb483e")]:
        palette.setColor(role,QColor(color))
    app.setPalette(palette)
    app.setStyleSheet((ROOT/"studio.qss").read_text(encoding="utf8").replace("@ROOT",ROOT.as_posix()))
    return app


def main():
    app=create_app()
    window=RoundSnip()
    window.show()
    paths=[Path(p) for p in sys.argv[1:] if Path(p).is_file() and Path(p).suffix.lower() in EXTS]
    if paths:
        window.import_files(paths)
    sys.exit(app.exec())


if __name__=="__main__":
    main()

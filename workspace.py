"""Project history, recovery, selection, clip library and preview actions."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import json,os,tempfile,time
from PySide6.QtCore import QTimer,Qt,QUrl,QSignalBlocker
from PySide6.QtGui import QShortcut,QKeySequence,QImage
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QListWidget,QPushButton,
    QAbstractItemView,QLineEdit,QFileDialog,QMenu,QMessageBox,QInputDialog,QComboBox,QCheckBox)
import batch,clipper,editing,creator,insights,extensions
from studio_media import Layout,clip_marks,clip_length,probe,snapshot,Cancelled,ROOT

PICKS=["Keep checklist","Best 3","Best 5","Best 10","Under 60 s","Clutches","Aces","Favorites"]
def edits(r):
    return deepcopy(dict(layout=asdict(r.layout),clips=r.clips,options=r.options,
                         cam_meta=r.cam_meta,edited=r.edited))

def apply(r,data):
    r.layout=Layout(**data["layout"])
    for key in ("camera","feed"):
        if getattr(r.layout,key):setattr(r.layout,key,tuple(getattr(r.layout,key)))
    r.clips,r.options=deepcopy((data["clips"],data["options"]))
    r.cam_meta=data["cam_meta"]
    r.edited=data["edited"]

def session(records,profile,index,wide):
    items=[]
    for r in records:
        fp=getattr(r,"source_id",None) or list(batch.fingerprint(r.path))
        items.append(dict(source=fp,path=str(r.path.resolve()),edits=edits(r),selected=r.selected,
                          doc=r.doc,levels=r.levels,profile=r.profile,camera=r.detected_camera))
    return dict(schema=4,records=items,index=index,options=profile,wide=wide)

def recover(path,stop):
    from roundsnip import Recording
    data=json.loads(path.read_text(encoding="utf8"))
    if data.get("schema")!=4:raise ValueError("Unsupported project format.")
    records=[]
    for row in data["records"]:
        if stop.is_set():raise Cancelled()
        p=Path(row["path"])
        if list(batch.fingerprint(p))!=row["source"]:
            raise ValueError("Recording changed since this project was saved. Reopen "+p.name)
        r=Recording(p,probe(p),doc=row["doc"],levels=row["levels"],profile=row["profile"],
                    selected=row["selected"],detected_camera=row["camera"])
        r.source_id=row["source"]
        apply(r,row["edits"])
        if r.layout.mode=="separate":r.cam_meta=probe(r.layout.external)
        if not all(0<=c["start"]<c["end"]<=r.meta["duration"]+.01 for c in r.clips):
            raise ValueError("The saved trims do not match this recording.")
        r.initial=snapshot(p,min(3,r.meta["duration"]*.25))
        records.append(r)
    if not records:raise ValueError("Empty project.")
    return data,records

class Workspace:
    def __init__(self,w,menu):
        self.w=w
        self.file=clipper.RUNTIME/"projects"/"autosave.json"
        self.reset()
        self.shortcuts=[]
        def action(title,fn,key=None):
            a=menu.addAction(title+("    "+key if key else ""))
            a.triggered.connect(lambda checked=False:fn())
            if key:
                s=QShortcut(QKeySequence(key),w)
                s.activated.connect(fn)
                self.shortcuts.append(s)
        action("Save project…",self.save_as,"Ctrl+S")
        action("Open project…",self.open)
        action("Recover last session",lambda:self.restore(self.file))
        menu.addSeparator()
        action("Undo",lambda:self.travel(-1),"Ctrl+Z")
        action("Redo",lambda:self.travel(1),"Ctrl+Y")
        action("Show or hide source",lambda:w.source_panel.setVisible(w.source_panel.isHidden()),"Ctrl+Shift+P")
        action("Favorite clip",self.favorite,"Ctrl+D")
        action("Flag a funny moment",self.funny,"Ctrl+M")
        action("Correct event count",self.correct)
        action("Bookmark last seconds",self.bookmark,"F8")
        action("Select highlights…",self.pick)
        action("Arrange montage…",self.arrange)
        action("Preview final cut",self.preview,"Ctrl+Return")
        action("Create highlights",self.create)
        menu.addSeparator()
        action("Library",self.library,"Ctrl+L")
        action("Performance and add-ons",lambda:w.studio.open_page(w.studio.system_tab))
        self.timer=QTimer(w)
        self.timer.timeout.connect(self.tick)
        self.timer.start(650)
        self.bookmark_at=None
        self.last_frame={}
        self.live_timer=QTimer(w)
        self.live_timer.timeout.connect(self.poll_hotkey)
        self.live_timer.start(100)

    def reset(self):
        self.history=[]
        self.cursor=-1
        self.last=None
        self.dirty=False
        self.due=0

    def tick(self,force=False):
        w=self.w
        if not w.records or w.kind in ("scan","restore"):return
        options=w.studio.options()
        wide=w.wide.isChecked()
        if self.last and options==self.last[1] and wide==self.last[2] and len(w.records)==len(self.last[0]) and all(
            r.clips==saved["clips"] and vars(r.layout)==saved["layout"] and r.options==saved["options"] and
            r.edited==saved["edited"] and r.cam_meta==saved["cam_meta"] for r,saved in zip(w.records,self.last[0])):
            state=self.last
        else:state=([edits(r) for r in w.records],options,wide)
        if state!=self.last:
            self.history=self.history[:self.cursor+1]+[state]
            self.history=self.history[-40:]
            self.cursor=len(self.history)-1
            self.last=state
            self.dirty=True
            self.due=time.monotonic()+1
        if self.dirty and (force or time.monotonic()>=self.due):
            self.save(self.file)

    def save(self,path):
        w=self.w
        try:
            batch.atomic(path,session(w.records,w.studio.options(),w.files.currentIndex(),w.wide.isChecked()))
            if path!=self.file:
                recent=w.settings.value("recent9",[],type=list)
                w.settings.setValue("recent9",[str(path)]+[s for s in recent if s!=str(path)][:29])
            if path==self.file:self.dirty=False
            return True
        except (OSError,TypeError,ValueError) as exc:
            self.due=time.monotonic()+30
            w.note(f"Project save failed · {exc}")
            return False

    def save_as(self):
        w=self.w
        if w.task or not w.records:return w.note("Open a recording and wait for scanning to finish.")
        name,_=QFileDialog.getSaveFileName(w,"Save project",str(self.file.parent/"Match.roundsnip"),"RoundSnip (*.roundsnip)")
        if name and self.save(Path(name)):w.note("Saved "+name)

    def open(self):
        name,_=QFileDialog.getOpenFileName(self.w,"Open project",str(self.file.parent),"RoundSnip (*.roundsnip)")
        if name:self.restore(Path(name))

    def restore(self,path):
        w=self.w
        if w.task:return
        if not path.is_file():return w.note("No saved session yet.")
        if w.records and path!=self.file:self.tick(True)
        w.pause()
        w.note("Restoring project…")
        w.launch("restore",lambda emit,stop:recover(path,stop))

    def loaded(self,result):
        w=self.w
        data,records=result
        self.reset()
        if w.preview_tmp and w.active and w.active.playback_path:w.game.setSource(QUrl())
        if not w.webcam.source().isEmpty():w.webcam.setSource(QUrl())
        w.clear_previews()
        w.preview_tmp=tempfile.TemporaryDirectory(prefix="RoundSnip-",ignore_cleanup_errors=True)
        w.records=records
        w.studio.set_options(data["options"])
        w.wide.setChecked(data["wide"])
        with QSignalBlocker(w.files):
            w.files.clear()
            w.files.addItems([r.path.name for r in records])
            w.files.setCurrentIndex(max(0,min(data["index"],len(records)-1)))
        w.filter.setCurrentIndex(0)
        w.show_page(w.editor)
        w.choose(w.files.currentIndex())
        self.tick(True)
        w.note("Project restored · "+str(len(records))+" recording(s)")

    def travel(self,step):
        w=self.w
        if w.task or not w.active:return
        self.tick()
        if not 0<=self.cursor+step<len(self.history):return w.note("No further edits.")
        self.cursor+=step
        self.last=self.history[self.cursor]
        states,prefs,wide=self.last
        for r,s in zip(w.records,states):apply(r,s)
        w.studio.set_options(prefs)
        w.wide.setChecked(wide)
        for monitor in (w.source,w.vertical):monitor.config=w.active.layout
        w.update_controls()
        w.populate()
        self.dirty=True
        self.due=0
        w.note("Undo" if step<0 else "Redo")

    def favorite(self):
        w=self.w
        if w.current() and not w.task:
            self.tick()
            w.current()["favorite"]=not w.current().get("favorite")
            w.populate()
            self.tick()

    def funny(self):
        w=self.w
        if w.current() and not w.task:
            self.tick()
            w.current()["funny"]=not w.current().get("funny")
            w.populate()
            self.tick()

    def correct(self):
        w=self.w
        c=w.current()
        if not c or w.task:return
        origin=c["start"]
        text,ok=QInputDialog.getText(w,"Correct events","Seconds from clip start, separated by commas",text=", ".join(f"{x-origin:.3f}" for x in clip_marks(c)))
        if not ok:return
        try:
            marks=sorted(set(origin+float(x) for x in text.split(",") if x.strip()))
            if any(not origin<=x<=c["end"] for x in marks):raise ValueError
        except ValueError:return w.note("Use seconds within this clip.")
        self.tick()
        c.update(marks=marks,confidence=1.,evidence="Corrected manually",heads=0,ace=len(marks)>=5,
                 rank=12*len(marks),cuts=[],manual_events=True)
        w.populate()
        self.tick()

    def poll_hotkey(self):
        if self.w.kind!="live" or os.name!="nt":return
        import ctypes
        key=self.w.studio.options().get("hotkey","F8")
        down=bool(ctypes.windll.user32.GetAsyncKeyState(111+int(key[1:]))&0x8000)
        if down and not getattr(self,"pressed",False):self.bookmark()
        self.pressed=down

    def bookmark(self):
        w=self.w
        seconds=int(w.studio.options().get("replay","30"))
        if w.kind=="live":
            if time.monotonic()-getattr(self,"last_bookmark",-10)<1:return
            self.last_bookmark=time.monotonic()
            w.bookmarks.put(seconds)
            return w.note("Bookmark queued for the next completed OBS segment.")
        if not w.active or w.task:return
        end=w.now()
        if end<.15:return w.note("Move farther into the recording first.")
        self.tick()
        w.active.clips.append(dict(start=max(0,end-seconds),end=end,marks=[],checked=True,favorite=True))
        w.active.selected=len(w.active.clips)-1
        w.filter.setCurrentIndex(0)
        w.populate()
        self.tick()

    def pick(self):
        w=self.w
        if w.task or not w.active:return
        name,ok=QInputDialog.getItem(w,"Select highlights","In this recording",PICKS[1:],0,False)
        if not ok:return
        self.tick()
        for c in w.active.clips:c["checked"]=True
        insights.select(w.active.clips,name,w.studio.options().get("personal"))
        w.populate()
        self.tick()

    def create(self):
        w=self.w
        if w.task or not w.active:return
        self.tick()
        profile=w.studio.options()
        for r in w.records:
            for c in r.clips:
                c["checked"]=not c.get("fail") and (not profile.get("confident") or c.get("confidence",1)>=.7)
                if not batch.games.precision.qualify(c,profile):c["checked"]=False
                if c.get("score",100)<int(profile.get("floor","0").split()[0]):c["checked"]=False
            mode=profile.get("picks","Keep checklist")
            insights.select(r.clips,mode if mode!="Keep checklist" else "Best 3",profile.get("personal"))
        w.populate()
        self.tick()
        if not any(c["checked"] for r in w.records for c in r.clips):return w.note("No matching highlights.")
        w.export(auto=True)

    def arrange(self):
        w=self.w
        if not w.active or w.task:return
        r=w.active
        import tracks7
        tracks7.arrange(w,r)

    def preview(self):
        w=self.w
        if w.task or not w.current():return
        w.pause()
        r=w.active
        cfg,c,p=deepcopy(r.layout),deepcopy(w.current()),w.studio.options()
        if not w.preview_tmp:w.preview_tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        p.update(preview12=True,copy10=False,covers10=False,kit=False)
        dest=Path(w.preview_tmp.name)/"Preview"
        w.note("Rendering preview with final effects…")
        w.launch("mix",lambda emit,stop:editing.deliver(r.path,r.meta,cfg,c,dest,p,
                  lambda f:emit("percent",round(f*100)),stop)[0])

    def library(self):
        w=self.w
        if w.task:return
        dialog=QDialog(w)
        dialog.setWindowTitle("Clip library")
        dialog.resize(650,500)
        box=QVBoxLayout(dialog)
        query=QLineEdit()
        query.setPlaceholderText("Search clips, rounds, recordings or exported filenames")
        box.addWidget(query)
        listing=QListWidget()
        box.addWidget(listing)
        for i,r in enumerate(w.records):
            for j,c in enumerate(r.clips):
                listing.addItem(w.summary_text(c)+"   ·   "+r.path.name)
                listing.item(listing.count()-1).setData(Qt.UserRole,(i,j))
        if w.export_dir.is_dir():
            for f in w.export_dir.glob("**/*.mp4"):
                if f.name.endswith(".part.mp4"):continue
                listing.addItem("MP4    "+f.name)
                listing.item(listing.count()-1).setData(Qt.UserRole,str(f))
                if listing.count()>=2000:break
        def search(text):
            for i in range(listing.count()):
                it=listing.item(i)
                it.setHidden(text.casefold() not in it.text().casefold())
        query.textChanged.connect(search)
        listing.itemDoubleClicked.connect(lambda *_:dialog.accept())
        if dialog.exec() and listing.currentItem():
            item=listing.currentItem().data(Qt.UserRole)
            if isinstance(item,str):w.show_review([Path(item)],0)
            else:
                i,j=item
                w.files.setCurrentIndex(i)
                w.filter.setCurrentIndex(0)
                w.hits.setCurrentRow(j)
                w.show_page(w.editor)
        dialog.deleteLater()

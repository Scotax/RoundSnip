"""Persistent two-stage queue. All state changes happen on the GUI thread."""
from pathlib import Path
from time import monotonic
import hashlib
import json
import os
import uuid

from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QDesktopServices,QColor
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QTabWidget,QLabel,QPushButton,
    QComboBox,QCheckBox,QListWidget,QListWidgetItem,QWidget,QAbstractItemView,QFileDialog,
    QMessageBox,QSystemTrayIcon,QProgressBar,QFrame,QScrollArea,QLineEdit,QFormLayout)
import acceleration
import clipper
import editing
import automation
import updater
from studio_media import FF,EXTS,Layout,Cancelled,render_clip,output_path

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
            if j["state"] in ("Scanning","Rendering","Ready"):
                j.update(state="Waiting",detail="Interrupted · restart from cached steps")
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
        self.resize(805,610)
        self.setMinimumSize(678,495)
        self.file=clipper.RUNTIME/"queue.json"
        self.jobs=load_jobs(self.file)
        self.work={}
        self.ready={}
        self.mode="Stopped"
        self.prefs=win.settings
        self.tray=QSystemTrayIcon(win.windowIcon(),self)
        self.tray.activated.connect(lambda *_:self.open_page(0))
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
        row(box,self.status,None,btn("+  Add videos",self.add,"outline"),btn("Start queue",self.start,"red"))
        self.hint=label("Drag to reorder. Each recording gets a separate folder under the selected export folder.")
        box.addWidget(self.hint)
        self.list=QueueList(self)
        self.list.itemDoubleClicked.connect(lambda _:self.review())
        box.addWidget(self.list,1)
        self.info=label("Select a job to see its details.")
        self.list.currentRowChanged.connect(self.details)
        box.addWidget(self.info)
        row(box,btn("Pause all",self.pause),btn("Cancel job",self.cancel),btn("Retry",self.retry),
            btn("Clear finished",self.clear),None,btn("Edit source",self.edit),btn("Review",self.review,"outline"))
        self.device=QComboBox()
        self.device.addItems(["Auto","NVIDIA","AMD","Intel","CPU"])
        self.device.setCurrentText(self.prefs.value("engine","Auto",type=str))
        acceleration.choice=self.device.currentText()
        self.device.currentTextChanged.connect(self.set_device)
        self.hardware=label("Testing encoder…","good")
        self.retry_box=self.check("retry","Retry failures once",True)
        self.parallel=self.check("parallel","Parallel scan and export",True)
        self.alerts=self.check("alerts","Notify",True)
        row(box,label("Encoder"),self.device,self.hardware,None,self.parallel,self.retry_box,self.alerts)
        self.bottom=label("Closing this panel keeps the queue running.")
        self.preferences()
        self.automate()
        self.updates()
        row(self.layout_main,self.bottom,btn("Back to editor",self.hide,"outline")).setStretch(0,1)
        self.pulse=QTimer(self)
        self.pulse.timeout.connect(self.refresh)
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
        self.tabs.setCurrentIndex(index)
        self.show()
        self.raise_()
        self.activateWindow()

    def save(self):
        try:atomic(self.file,self.jobs)
        except OSError as exc:self.bottom.setText(f"Could not save the queue. {exc}")
        self.refresh()

    def reorder(self):
        order={self.list.item(i).data(Qt.UserRole):i for i in range(self.list.count())}
        self.jobs.sort(key=lambda j:order.get(j["id"],len(order)))
        self.save()

    def selected(self):
        i=self.list.currentRow()
        return self.jobs[i] if 0<=i<len(self.jobs) else None

    def details(self,*_):
        j=self.selected()
        if j:
            self.info.setText((j.get("detail") or j["folder"])[-200:])
            self.info.setToolTip(j["path"]+"\n"+j["folder"])

    def refresh(self):
        if self.list.count()!=len(self.jobs):
            self.list.clear()
            for j in self.jobs:self.list.addItem(QListWidgetItem())
        for i,j in enumerate(self.jobs):
            data=self.work.get(j["id"])
            state=j["state"]
            suffix=j.get("summary","")
            if data:
                pct=data["pct"]
                remaining=(monotonic()-data["start"])*(100-pct)/max(pct,1)
                eta=f"   ~{int(remaining)//60}:{int(remaining)%60:02d} left" if 2<pct<100 else ""
                suffix=f"{pct}%{eta}"
            item=self.list.item(i)
            item.setData(Qt.UserRole,j["id"])
            item.setText(f"{i+1:02}    {state:<12}    {Path(j['path']).name[:47]}     {suffix}")
            item.setToolTip(j["path"]+"\n"+j.get("detail",""))
            item.setForeground(QColor({"Done":"#87e6bc","Failed":"#ff9789","Cancelled":"#91939f"}.get(state,"#f2f2f5")))
        done=sum(j["state"]=="Done" for j in self.jobs)
        self.status.setText(f"{self.mode}   ·   {done}/{len(self.jobs)} complete")
        if not self.jobs:self.info.setText("Add recordings to scan and export them automatically.")
        else:self.details()
        if acceleration.last_error:
            self.hardware.setToolTip(acceleration.last_error)
            self.hardware.setText("CPU fallback")
        if hasattr(self.win,"queue_btn"):
            pending=sum(j["state"] in ("Waiting","Ready","Scanning","Rendering") for j in self.jobs)
            self.win.queue_btn.setText("Queue"+(f"  {pending}" if pending else ""))

    def add(self):
        paths,_=QFileDialog.getOpenFileNames(self,"Queue recordings",str(Path.home()/"Videos"),
            "Recordings (*.mp4 *.mkv *.webm *.mov *.ts *.m4v)")
        self.enqueue(paths)

    def preferences(self):
        self.fields={}
        self.form=self.page("Detection")
        self.form.addRow(label("Find highlights","title"))
        self.select("game","Recording",["VALORANT","Apex Legends","Other · sound peaks"])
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
        self.toggle("zoom","Punch in around kills")
        self.toggle("slow","Slow the last kill in multikill clips to ⅔ speed")
        self.toggle("track","Follow the face within the camera box")
        self.toggle("captions","Transcribe the exported mix into a local SRT file")
        self.toggle("thumb","Save a JPEG thumbnail beside each clip")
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
        self.reset_watch()
        self.form.addRow(label("Finishing","title"))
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
            incoming=self.intake.poll(path)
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
        if self.ticks%5==0:self.poll_folder()
        if not self.isVisible():return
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

    def options(self):
        return {k:(w.isChecked() if isinstance(w,QCheckBox) else w.text().strip()
                   if isinstance(w,QLineEdit) else w.currentText()) for k,w in self.fields.items()}

    def enqueue(self,paths):
        count=0
        for name in paths:
            p=Path(name)
            if p.suffix.lower() not in EXTS or not p.is_file():continue
            key=list(fingerprint(p))
            if any(j.get("source")==key and j["state"] not in ("Failed","Cancelled") for j in self.jobs):
                continue
            self.jobs.append(dict(id=uuid.uuid4().hex,path=str(p.resolve()),state="Waiting",
                 source=key,folder=str(source_folder(p,self.win.export_dir)),attempt=0,
                 options=self.options()))
            count+=1
        self.save()
        self.bottom.setText(f"Added {count} recording(s). Already queued or completed files are skipped.")
        self.pump()
        return count

    def start(self):
        if not self.work and not any(j["state"] in ("Waiting","Ready") for j in self.jobs):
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
            j.update(state="Waiting",attempt=0,detail="",summary="",options=self.options())
            self.save()
            self.start()

    def clear(self):
        self.jobs[:]=[j for j in self.jobs if j["state"] not in ("Done","Cancelled")]
        self.save()

    def edit(self):
        j=self.selected()
        if j and not self.win.task:
            self.hide()
            self.win.import_files([Path(j["path"])])

    def review(self):
        j=self.selected()
        if j:
            paths=[Path(p) for p in j.get("outputs",[]) if Path(p).is_file()]
            if paths:
                self.hide()
                self.win.show_review(paths,0)
            else:self.bottom.setText("No finished clips yet. Use Edit source for manual review.")

    def pump(self):
        if self.mode!="Running":
            self.refresh()
            return
        for state,phase in [("Ready","Rendering"),("Waiting","Scanning")]:
            if any(d["phase"]==phase for d in self.work.values()):continue
            if self.work and not self.parallel.isChecked():break
            if phase=="Scanning" and len(self.ready)>=2:continue
            job=next((j for j in self.jobs if j["state"]==state),None)
            if job:self.launch(job,phase)
        if not self.work:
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
        records=self.inspect([Path(job["path"])],receive,stop,profile=job.get("options",{}))
        if stop.is_set():raise Cancelled()
        if not records:raise RuntimeError("Could not open this recording.")
        if not records[0].clips:raise RuntimeError("No personal kills found. Open Edit source to review the HUD.")
        records[0].clips=[c for c in records[0].clips if c["checked"]]
        if not records[0].clips:raise RuntimeError("All suggestions need review. Use Edit source.")
        return records[0]

    def export(self,job,emit,stop):
        r=self.ready[job["id"]]
        folder=Path(job["folder"])
        outputs=[]
        for i,c in enumerate(r.clips):
            if stop.is_set():raise Cancelled()
            emit("status",f"Clip {i+1} of {len(r.clips)}")
            out,_=editing.deliver(r.path,r.meta,r.layout,c,folder,job.get("options",{}),
                    lambda f:emit("percent",round(100*(i+f)/len(r.clips))),stop)
            outputs.append(str(out))
        if job.get("options",{}).get("montage") and len(outputs)>1:
            emit("status","Building montage…")
            outputs.append(str(editing.montage([Path(x) for x in outputs],folder,stop)))
        return outputs

    def launch(self,job,phase):
        key=job["id"]
        job.update(state=phase,detail="",summary="")
        fn=self.scan if phase=="Scanning" else self.export
        def run(emit,stop):
            if list(fingerprint(Path(job["path"])))!=job["source"]:
                raise ValueError("Recording changed. Add the finished file again.")
            return fn(job,emit,stop)
        task=self.task_cls(run)
        data=dict(task=task,phase=phase,start=monotonic(),pct=0,cancel=False)
        self.work[key]=data
        def update(kind,value):
            if kind=="status":job["detail"]=str(value)
            if kind=="percent":data["pct"]=max(0,min(int(value),100))
        def finish():
            self.work.pop(key,None)
            if data["cancel"]:
                job.update(state="Cancelled",detail="Cancelled")
            elif task.cancel.is_set():
                job.update(state="Ready" if phase=="Rendering" else "Waiting",detail="Paused")
            elif task.problem:
                retry=self.retry_box.isChecked() and job.get("attempt",0)<1
                job.update(state=("Ready" if phase=="Rendering" else "Waiting") if retry else "Failed",
                           detail=str(task.problem),attempt=job.get("attempt",0)+1)
            elif phase=="Scanning":
                self.ready[key]=task.result
                job.update(state="Ready",summary=f"{len(task.result.clips)} clips")
            else:
                job.update(state="Done",outputs=task.result,detail=job["folder"],summary=f"{len(task.result)} clips")
            if job["state"]!="Ready":self.ready.pop(key,None)
            self.save()
            task.deleteLater()
            self.pump()
        task.update.connect(update,Qt.QueuedConnection)
        task.finished.connect(finish,Qt.QueuedConnection)
        self.save()
        task.start()

    def busy_on_close(self):
        if self.work:self.pause()
        if self.updater_task:self.updater_task.cancel.set()
        return bool(self.work or self.hardware_task or self.gpu_task or self.updater_task)

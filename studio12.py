"""Offline AI Studio. File inputs, local Qt workers and an on-device library only."""
from pathlib import Path
import copy,datetime,os,time
from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QImage,QPixmap,QDesktopServices
from PySide6.QtWidgets import (QDialog,QTabWidget,QLabel,QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,
    QVBoxLayout,QHBoxLayout,QCheckBox,QFileDialog,QProgressBar,QMessageBox,QListWidget,QListWidgetItem,
    QWidget,QFormLayout,QPlainTextEdit,QAbstractItemView,QPushButton,QSplitter,QFrame)
import games,library12 as lib,local12,edit12,clipper,studio_media as media,topics10,extensions
from intake import button

def label(text,style="sub"):
    l=QLabel(text);l.setObjectName(style);l.setTextFormat(Qt.PlainText);l.setWordWrap(True)
    return l
def row(box,*widgets):
    line=QHBoxLayout();line.setSpacing(8);box.addLayout(line)
    for w in widgets:
        if w is None:line.addStretch()
        else:line.addWidget(w)
    return line
def combo(values):
    w=QComboBox();w.addItems(values);w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(10);return w
def pages(tabs,name):
    page=QWidget();tabs.addTab(page,name);layout=QVBoxLayout(page)
    layout.setContentsMargins(11,14,11,6);layout.setSpacing(10)
    return layout
def stamp(t):
    return f"{int(t)//3600:02}:{int(t)//60%60:02}:{int(t)%60:02}"
VIDEOS="Video (*.mp4 *.webm *.mkv *.mov *.m4v *.ts *.avi)"

class Studio(QDialog):
    def __init__(self,w):
        super().__init__(w)
        self.w=w;self.task=None;self.peek=None;self.items=[];self.page=0;self.paths=[];self.rows=[]
        self.resize(1090,712);self.setWindowTitle("RoundSnip  /  AI Studio")
        box=QVBoxLayout(self);box.setContentsMargins(22,17,22,16);box.setSpacing(10)
        row(box,label("AI Studio","heading"),label("ON DEVICE","pill"),None,
            button("Index videos…",self.index,"red"),button("Index open cuts",self.existing,"outline"))
        tabs=self.tabs=QTabWidget();box.addWidget(tabs,1)
        library=pages(tabs,"Highlights")
        self.search=QLineEdit();self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search • GTA VI chase, headshots last month, below 20 HP…")
        self.filter=combo(["All","Confirmed","Recommended","Verify","Recovered","Funny","Favorites","Unpublished","Rejected"])
        self.filter.setMinimumWidth(145)
        self.threshold=QSpinBox();self.threshold.setRange(0,100);self.threshold.setPrefix("Evidence ≥ ")
        row(library,self.search,self.filter,self.threshold,button("Search",self.refresh,"outline")).setStretch(0,1)
        split=QSplitter(Qt.Horizontal);library.addWidget(split,1)
        self.list=QListWidget();self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setUniformItemSizes(True);self.list.setSpacing(2);split.addWidget(self.list)
        pane=QFrame();pane.setObjectName("box");details=QVBoxLayout(pane)
        details.setContentsMargins(14,14,14,14);split.addWidget(pane);split.setSizes([545,420])
        self.preview=label("Add local footage or index an open project.","heroSub")
        self.preview.setAlignment(Qt.AlignCenter);self.preview.setFixedHeight(145)
        self.preview.setStyleSheet("background:#0a0c11;border-radius:8px;padding:4px")
        details.addWidget(self.preview)
        self.title=label("Start with a recording","title");details.addWidget(self.title)
        self.proof=label("Searchable on this PC. No account, API key or model server required.")
        details.addWidget(self.proof,1)
        self.rating=combo(["Good","Excellent","Wrong detection","Boring","Bad timing","Duplicate","Missed event"])
        row(details,self.rating,button("Rate",self.rate,"outline"),button("Favorite",self.favorite,"outline"))
        row(details,button("Open in editor",self.open_cut,"outline"),button("Explain",self.explain,"flat"))
        self.count=label("","good");self.count.setWordWrap(False)
        self.limit=QSpinBox();self.limit.setRange(1,100);self.limit.setValue(10)
        row(library,self.count,None,button("‹",lambda:self.move(-1)),button("›",lambda:self.move(1)),self.limit,
            button("Pick best",self.choose,"outline"),button("Prepare exports",lambda:tabs.setCurrentIndex(1),"red"))
        self.cache_timer=QTimer(self);self.cache_timer.setSingleShot(True);self.cache_timer.timeout.connect(self.peek_frame)
        self.list.itemSelectionChanged.connect(self.details)
        self.list.itemDoubleClicked.connect(lambda *_:self.open_cut())
        self.filter.currentIndexChanged.connect(self.refresh)
        self.search.returnPressed.connect(self.refresh)
        export=pages(tabs,"Create")
        self.selected_text=label("","title");export.addWidget(self.selected_text)
        self.prompt=QLineEdit();self.prompt.setMaxLength(400)
        self.prompt.setPlaceholderText("Try ‘Top 3 GTA VI vertical clips with slow motion’")
        self.prompt.returnPressed.connect(self.apply_prompt)
        row(export,self.prompt,button("Plan from results",self.apply_prompt,"outline"),button("Clear edit",self.clear_prompt,"flat")).setStretch(0,1)
        self.extra_plan=label("Use an optional command to select moments from the current search.")
        export.addWidget(self.extra_plan)
        self.effects={}
        form=QFormLayout();export.addLayout(form)
        self.style=combo(["Use editor settings",*edit12.PRESETS]);self.style.setCurrentText(w.settings.value("local12/style","Minimal Professional",type=str))
        self.layout12=combo(["Vertical 9:16","Original landscape","1:1","4:5"])
        self.duration=combo(["As selected","15 s","30 s","45 s","60 s","90 s"])
        self.language=combo(topics10.LANGUAGES);self.language.setCurrentText(w.studio.options().get("copy_language","English"))
        self.tone=combo(topics10.TONES);self.tone.setCurrentText(w.studio.options().get("copy_tone","Straightforward"))
        for title,widget in [("Preset",self.style),("Canvas",self.layout12),("Duration",self.duration),("Post language",self.language),("Writing style",self.tone)]:form.addRow(title,widget)
        self.captions13=combo(__import__("creator13").CAPTIONS)
        self.captions13.setCurrentText(w.settings.value("local13/captions","Editor settings",type=str))
        self.spoken13=combo(__import__("finishing").LANGS.keys())
        self.spoken13.setCurrentText(w.studio.options().get("language","Detect automatically"))
        row(export,label("Captions"),self.captions13,label("Speech language"),self.spoken13,None)
        self.combo12=QCheckBox("Make a compilation in selection order")
        self.extra=QCheckBox("Also make landscape clips")
        self.lengths=QCheckBox("Also make 15, 30, 45 and 60 second cuts where possible")
        self.three=QCheckBox("Generate three thumbnails")
        row(export,self.combo12,self.extra,None);row(export,self.lengths,self.three,None)
        self.folder=QLineEdit(str(w.export_dir));row(export,self.folder,button("Folder…",self.pick_folder,"outline")).setStretch(0,1)
        export.addWidget(label("Review the selected moments first. Studio writes local MP4s and editable post files. Automatic YouTube rules do not run here."))
        row(export,button("Review post files…",lambda:topics10.edit_dialog(w.studio),"outline"),button("Check a video…",self.quality,"outline"),None,button("Export locally",self.export,"red"))
        export.addStretch()
        pair=pages(tabs,"Multi-POV")
        pair.addWidget(label("Two recordings, one timeline","title"))
        pair.addWidget(label("Align two recordings of the same match using shared game audio. View A supplies the soundtrack when available. Auto switching follows louder action in B."))
        self.views=[QLineEdit(),QLineEdit()]
        for i,a in enumerate(self.views):row(pair,a,button("Choose view "+("A","B")[i],lambda checked=False,j=i:self.select_view(j),"outline")).setStretch(0,1)
        self.pairmode=combo(["Side by side","Vertical split","Switch on audio"])
        self.sync=QCheckBox("Align by audio");self.sync.setChecked(True)
        self.shift=QDoubleSpinBox();self.shift.setRange(-86400,86400);self.shift.setSuffix(" s");self.shift.setEnabled(False)
        self.sync.toggled.connect(lambda x:self.shift.setEnabled(not x))
        self.interval=QCheckBox("Use the highlighted cut as the interval for view A")
        row(pair,self.pairmode,self.sync,self.shift,None);pair.addWidget(self.interval)
        pair.addWidget(label("A positive offset starts view B later in its file. Manual timing is available for silent or unrelated microphones."))
        row(pair,None,button("Export both views",self.make_pair,"red"));pair.addStretch()
        settings=pages(tabs,"Library and models")
        self.game=combo(games.names());self.game.setCurrentText(games.AUTO)
        self.model_game=combo([g for g in games.names() if g not in (games.AUTO,games.UNIVERSAL) and not g.startswith("Other")])
        self.model_game.setCurrentText("GTA VI")
        settings.addWidget(label("Scan settings","title"))
        row(settings,label("Game"),self.game,button("Teach HUD…",self.teach,"outline"),None)
        self.recover=QCheckBox("Search gaps for missed moments");self.recover.setChecked(True)
        self.words=QCheckBox("Save dialogue for search on this device")
        row(settings,self.recover,self.words,None)
        settings.addWidget(label("Personal game models","title"))
        settings.addWidget(label("Rate five or more examples of a game to train its local ranker. Exported models contain numeric features and ratings. HUD images are managed in Game library."))
        row(settings,self.model_game,button("Export model",self.model_out,"outline"),button("Import model",self.model_in,"outline"),button("Forget model",self.forget_model,"flat"),None)
        self.storage=label("Check storage to see installed packs and local cache sizes.");settings.addWidget(self.storage)
        self.pack=combo(list(extensions.PACKS))
        row(settings,self.pack,button("Back up and remove pack…",self.archive,"outline"),None)
        row(settings,button("Check storage",self.measure,"outline"),button("Forget selected recording",self.forget,"flat"),button("Clear index",self.clear,"flat"),None)
        settings.addWidget(label("Removing index entries keeps your recordings, exports and projects. Clip ratings stay separate. Choose Studio → System to install offline packs and manage the detection cache."))
        settings.addStretch()
        __import__("lab13").attach(self,tabs)
        self.note=label("Local files only   ·   Select multiple clips with Ctrl or Shift.")
        self.meter=QProgressBar();self.meter.setFixedWidth(125);self.meter.hide()
        self.stop=button("Stop",self.cancel,"outline");self.stop.hide()
        row(box,self.note,self.meter,self.stop,button("Close",self.reject,"outline")).setStretch(0,1)
        self.paths=[]
        self.refresh()
    def busy(self):return bool(self.task or self.peek)
    def reject(self):
        if self.busy():
            self.cancel()
            self.note.setText("Stopping safely. Close when processing has finished.")
            return
        self.cache_timer.stop()
        super().reject()
    def cancel(self):
        for t in [self.task,self.peek]:
            if t:t.cancel.set()
    def run(self,work,done):
        if self.task:return
        self.cache_timer.stop()
        if self.peek:self.peek.cancel.set()
        self.tabs.setEnabled(False);self.meter.show();self.meter.setRange(0,0);self.stop.show()
        task=self.task=self.w.studio.task_cls(work)
        def update(k,v):
            if k=="status":self.note.setText(str(v)[-125:])
            if k=="percent":self.meter.setRange(0,100);self.meter.setValue(int(v))
        def finish():
            self.task=None;self.meter.hide();self.stop.hide();self.tabs.setEnabled(True)
            task.deleteLater()
            if task.problem:return self.note.setText(task.problem[-230:])
            if task.cancel.is_set():return self.note.setText("Stopped. Completed clips and saved checkpoints are available.")
            try:done(task.result)
            except (OSError,ValueError,RuntimeError) as exc:self.note.setText(str(exc)[:210])
        task.update.connect(update);task.finished.connect(finish);task.start()
    def current(self):
        i=self.list.currentRow()
        return self.items[i] if 0<=i<len(self.items) else None
    def selection(self):
        return [self.items[i.row()] for i in sorted(self.list.selectedIndexes(),key=lambda i:i.row()) if i.row()<len(self.items)]
    def refresh(self,*_):
        if self.task:return
        self.page=0
        q=self.search.text();band=self.filter.currentText();floor=self.threshold.value()
        self.note.setText("Searching the local index…")
        def done(rows):
            self.rows=rows;self.move(0)
            self.note.setText("Search complete   ·   No media was uploaded.")
        self.run(lambda *_:lib.search(q,band,threshold=floor),done)
    def move(self,delta):
        self.page=max(0,min(self.page+delta,max(0,len(self.rows)-1)//100))
        self.items=self.rows[self.page*100:(self.page+1)*100]
        self.list.blockSignals(True);self.list.clear()
        for row,c in self.items:
            name=c.get("game","Gameplay")
            moment=c.get("event") or topics10.theme(c)
            title=f"{name}   /   {moment}     ·     {int(c.get('score',0))} pts"
            item=QListWidgetItem(("Favorite   /   " if c.get("favorite") else "")+title+"\n"+stamp(lib.center(c))+"   ·   "+local12.review_band(c)+"   ·   "+Path(row["path"]).name)
            item.setToolTip(row["path"]);self.list.addItem(item)
        self.list.blockSignals(False)
        self.count.setText(f"{len(self.rows)} found   ·   page {self.page+1}")
        if self.items:self.list.setCurrentRow(0)
        else:self.details()
    def choose(self):
        best=lib.best(self.rows,self.limit.value())
        if not best:return self.note.setText("No suitable picks. Check recovered and uncertain clips manually.")
        original=self.rows
        self.rows=best;self.page=0;self.move(0);self.list.selectAll()
        self.note.setText(f"Selected {len(best)} distinct moments from {len(original)} results. Search to reset.")
    def details(self):
        self.selected_text.setText(f"{len(self.selection())} selected   ·   Local exports")
        self.preview.setPixmap(QPixmap())
        if not self.current():
            self.title.setText("No matching highlights")
            self.preview.setText("Local recordings only")
            self.proof.setText("Choose Index videos, index open cuts or change your search.")
            return
        row,c=self.current()
        self.title.setText(topics10.compose(c,{})["topic"][:90])
        self.preview.setText("Loading preview…")
        self.proof.setText(f"{stamp(c['start'])} – {stamp(c['end'])}    ·    Evidence {c.get('detection') or '–'}\n"+
            (" · ".join(c.get("proof12",[])) or c.get("reason") or "Manual cut")[:120]+"\n"+c.get("feedback",""))
        self.cache_timer.start(160)
    def peek_frame(self):
        if self.peek or self.task or not self.current():return
        row,c=self.current()
        task=self.peek=self.w.studio.task_cls(lambda *_:media.snapshot(lib.check(row),lib.center(c),450))
        def finish():
            self.peek=None;task.deleteLater()
            if self.current() and self.current()[1] is c:
                if task.problem:self.preview.setText("Source unavailable. Re-index this recording.")
                elif task.result:
                    image=QImage.fromData(task.result)
                    self.preview.setPixmap(QPixmap.fromImage(image).scaled(375,137,Qt.KeepAspectRatio,Qt.SmoothTransformation))
            elif self.current():self.cache_timer.start(100)
        task.finished.connect(finish);task.start()
    def explain(self):
        if self.current():QMessageBox.information(self,"Evidence",__import__("intelligence").label_summary(self.current()[1]))
    def rate(self):
        if not self.current():return
        import intelligence
        from types import SimpleNamespace
        row,c=self.current()
        try:
            path=lib.check(row)
            fields=dict(reviewed=True,feedback=self.rating.currentText(),checked=self.rating.currentText() in ("Excellent","Good","Missed event"))
            c.update(fields);lib.update(path,c,fields)
            intelligence.record(SimpleNamespace(path=path,source_id=[str(path).casefold(),*row["source"]],profile={}),c)
            self.note.setText("Saved local feedback. New scans will use these ratings.");self.details()
        except (OSError,ValueError) as exc:self.note.setText(str(exc))
    def favorite(self):
        if self.current():
            row,c=self.current();c["favorite"]=not c.get("favorite")
            lib.update(row["path"],c,dict(favorite=c["favorite"]))
            item=self.list.currentItem();item.setText(("★  " if c["favorite"] else "")+item.text().removeprefix("★  "))
    def open_cut(self):
        if self.busy() or not self.selection():return
        try:
            chosen={}
            for r,c in self.selection():chosen.setdefault(lib.check(r),[]).append(dict(copy.deepcopy(c),checked=True))
        except (OSError,ValueError) as exc:return self.note.setText(str(exc))
        self.cache_timer.stop();self.accept()
        self.w.library12=chosen
        self.w.import_files(list(chosen),scan=False,options=dict(self.w.studio.options(),game=games.AUTO,skip_face=True))
    def existing(self):
        if self.task:return
        if not self.w.records:return self.note.setText("Open a recording in the editor first.")
        try:
            for r in self.w.records:lib.record(r.path,r.meta,r.clips,self.words.isChecked())
            self.refresh()
        except (OSError,ValueError) as exc:self.note.setText(str(exc))
    def index(self):
        if self.task:return
        files,_=QFileDialog.getOpenFileNames(self,"Index local recordings","",VIDEOS)
        if not files:return
        opt=dict(self.w.studio.options(),game=self.game.currentText(),words12=self.words.isChecked(),speech=self.words.isChecked(),repair12=self.recover.isChecked(),proxy=False)
        def done(result):
            n,errors=result
            if errors:QMessageBox.information(self,"Indexing",f"{n} clips found.\n"+"\n".join(errors[:4]))
            self.tabs.setCurrentIndex(0);self.refresh()
        self.run(lambda emit,stop:lib.scan(files,opt,emit,stop),done)
    def clear_prompt(self):
        self.prompt.clear();self.effects={}
        self.extra_plan.setText("Use an optional command to select moments from the current search.")
    def apply_prompt(self):
        if self.task:return
        try:rows,fx=lib.recipe(self.rows,self.prompt.text(),self.limit.value())
        except ValueError as exc:return self.note.setText(str(exc))
        if not rows:return self.note.setText("No matches in this search. Try more results or a shorter command.")
        self.rows=rows;self.page=0;self.move(0);self.list.selectAll()
        if "format" in fx:
            layout=fx.pop("format")
            self.layout12.setCurrentText("Vertical 9:16" if layout=="9:16" else layout)
        if "duration9" in fx:self.duration.setCurrentText(fx.pop("duration9"))
        if "montage" in fx:self.combo12.setChecked(fx.pop("montage"))
        if "thumb" in fx:self.three.setChecked(fx.pop("thumb"))
        self.effects=fx
        desc=", ".join(k if v is True else "no "+k if v is False else str(v) for k,v in fx.items())
        self.extra_plan.setText("Additional edits   ·   "+(desc or "Use the settings below"))
        self.note.setText("Review the selection in Highlights. Run Search to restore all results.")
    def export(self):
        rows=copy.deepcopy(self.selection())
        if not rows:return self.note.setText("Select one or more highlights first.")
        if any(local12.review_band(c)=="Rejected" or (c.get("uncertain9") or c.get("recovered12") or c.get("hold13")) and not c.get("reviewed") for _,c in rows):
            if QMessageBox.question(self,"Review selection","Include flagged or unverified moments in the local export?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        folder=self.folder.text().strip()
        if not folder:return self.note.setText("Select an export folder.")
        self.w.settings.setValue("local12/style",self.style.currentText())
        p=self.w.studio.options()
        if self.style.currentIndex():
            import creator
            p.update({k:False for k in creator.STYLING})
        self.w.settings.setValue("local13/captions",self.captions13.currentText())
        p.update(caption13=self.captions13.currentText(),language=self.spoken13.currentText())
        p.update(prompt12=dict(self.effects),studioStyle12=self.style.currentText(),format=self.layout12.currentText(),duration9=self.duration.currentText(),copy_language=self.language.currentText(),
            copy_tone=self.tone.currentText(),covers10=self.three.isChecked(),split12=self.extra.isChecked(),lengths12=self.lengths.isChecked(),montage=self.combo12.isChecked())
        self.run(lambda emit,stop:lib.export(rows,folder,p,emit,stop),lambda files:self.note.setText(f"{len(files)} videos ready   ·   {folder}"))
    def quality(self):
        path,_=QFileDialog.getOpenFileName(self,"Check local video",self.folder.text(),VIDEOS)
        if path and lib.is_local(path):
            self.run(lambda emit,stop:edit12.quality(Path(path),stop),lambda text:QMessageBox.information(self,"Quality check",text))
    def pick_folder(self):
        path=QFileDialog.getExistingDirectory(self,"Local exports",self.folder.text())
        if path:self.folder.setText(path)
    def select_view(self,i):
        path,_=QFileDialog.getOpenFileName(self,"Select recording","",VIDEOS)
        if path:self.views[i].setText(path)
    def make_pair(self):
        files=[Path(w.text().strip()) for w in self.views]
        if not all(lib.is_local(p) and p.is_file() for p in files) or not lib.is_local(self.folder.text()):return self.note.setText("Select two local videos and a local export folder.")
        folder=Path(self.folder.text());mode=self.pairmode.currentText()
        shift=None if self.sync.isChecked() else self.shift.value()
        cut=None
        if self.interval.isChecked():
            if not self.current() or Path(self.current()[0]["path"])!=files[0]:return self.note.setText("Select a cut from view A in Highlights.")
            cut=self.current()[1]
        def done(result):
            path,seconds=result
            topics10.finish(path,dict(start=0,end=0,marks=[],montage10=True,game="Multi-POV"),self.w.studio.options(),mode!="Vertical split")
            self.note.setText(f"{path.name}  ·  B offset {seconds:+.1f}s")
        self.run(lambda emit,stop:edit12.pair(*files,folder,mode,shift,stop,lambda f:emit("percent",round(100*f)),cut),done)
    def teach(self):
        if self.busy():return
        self.cache_timer.stop();self.accept()
        __import__("game_lab").open_lab(self.w)
    def model_out(self):
        path,_=QFileDialog.getSaveFileName(self,"Save trained model","ranking.json","Data (*.json)")
        if path:
            try:local12.model_export(self.model_game.currentText(),Path(path));self.note.setText("Model saved.")
            except (OSError,ValueError) as exc:self.note.setText(str(exc))
    def model_in(self):
        path,_=QFileDialog.getOpenFileName(self,"Import numeric model","","Data (*.json)")
        if not path:return
        try:
            game,rows=local12.load_model(Path(path))
            if QMessageBox.question(self,"Install model",f"Use these {len(rows)} ratings for {game}? This replaces any imported model for the game.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            __import__("batch").atomic(local12.model_file(game),dict(version=12,game=game,examples=rows))
            self.note.setText("Installed local model for "+game)
        except (OSError,ValueError,TypeError,RecursionError) as exc:self.note.setText(str(exc))
    def forget_model(self):
        game=self.model_game.currentText()
        if QMessageBox.question(self,"Forget model",f"Remove imported model for {game}? Your own feedback stays.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            try:local12.model_file(game).unlink(missing_ok=True);self.note.setText("Imported model removed.")
            except OSError as exc:self.note.setText(str(exc))
    def forget(self):
        if not self.current():return
        path=Path(self.current()[0]["path"])
        if QMessageBox.question(self,"Forget recording","Remove local index entries for "+path.name+"?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            try:lib.file(path).unlink(missing_ok=True);self.refresh()
            except OSError as exc:self.note.setText(str(exc))
    def clear(self):
        if QMessageBox.question(self,"Clear library","Remove all indexed moments from this device? Your videos and edits will remain.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        try:
            for path in lib.folder().glob("*.rsidx"):path.unlink()
            self.refresh()
        except OSError as exc:self.note.setText(str(exc))
    def archive(self):
        if self.busy():return
        name=self.pack.currentText()
        if not extensions.installed(name):return self.note.setText(name+" is not installed.")
        if self.w.task or self.w.studio.work or self.w.studio.mode=="Running":return self.note.setText("Finish active jobs and stop the queue before removing a pack.")
        dest,_=QFileDialog.getSaveFileName(self,"Choose a new backup file",name+".zip","ZIP pack (*.zip)")
        if not dest or not lib.is_local(dest):return
        if QMessageBox.question(self,"Remove "+name+"?",f"Back up {name} to {dest} and remove its installed files after verification? Close other RoundSnip instances first.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.run(lambda emit,stop:extensions.archive(name,Path(dest),stop),self.storage.setText)
    def measure(self):
        def work(emit,stop):
            sizes=[]
            for name,path in [("Index",lib.folder()),("Cache",clipper.RUNTIME/"signals"),("Models",clipper.ROOT/"models"),("Media tools",clipper.ROOT/"tools")]:
                n=0
                for f in path.rglob("*"):
                    if stop.is_set():raise media.Cancelled()
                    if f.is_file() and not f.is_symlink():n+=f.stat().st_size
                sizes.append(f"{name} {n/1e6:.1f} MB")
            return "   ·   ".join(sizes)+"\nInstalled packs   ·   "+(", ".join(k for k in extensions.PACKS if extensions.installed(k)) or "None")
        self.run(work,self.storage.setText)

def open_studio(w):
    w.pause()
    d=Studio(w);d.exec();d.deleteLater()

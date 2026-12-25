"""User-initiated tools for reviewing results, performance and local history."""
import os,time,json,ctypes,re,threading,tempfile
from pathlib import Path
from copy import deepcopy
from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QPixmap,QDesktopServices
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QListWidget,
    QListWidgetItem,QMessageBox,QTableWidget,QTableWidgetItem,QColorDialog,QHeaderView,QApplication,QSlider)
import clipper,automation,studio_media as m,intelligence
from intake import button

def reserve(studio):
    amount=studio.fields["reserve9"].currentText()
    if amount=="Auto" or os.name!="nt":return False
    m0=(ctypes.c_ulonglong*8)()
    m0[0]=ctypes.sizeof(m0)
    return bool(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m0)) and m0[2]<int(amount.split()[0])*1024**3)

def sweep():
    # Only files registered by render(), older than two days and still carrying
    # the original random temporary name may be removed.
    root=clipper.RUNTIME/"incomplete9"
    deadline=time.time()-48*3600
    for log in root.glob("*.part.mp4.json"):
        try:
            if log.is_symlink() or log.stat().st_mtime>=deadline:continue
            name,pid=json.loads(log.read_text(encoding="utf8"))
            tmp=Path(name)
            if not tmp.is_absolute() or str(tmp).startswith("\\\\") or tmp.name+".json"!=log.name or not re.fullmatch("[a-f0-9]{32}[.]part[.]mp4",tmp.name):continue
            if not tmp.exists():log.unlink();continue
            if tmp.is_symlink() or tmp.stat().st_mtime>=deadline or tmp.resolve()!=tmp:continue
            if os.name=="nt":
                kernel=ctypes.windll.kernel32
                kernel.OpenProcess.restype=ctypes.c_void_p
                handle=kernel.OpenProcess(4096,False,int(pid))
                if handle:kernel.CloseHandle(ctypes.c_void_p(handle));continue
                if kernel.GetLastError()!=87:continue
            tmp.unlink()
            log.unlink()
        except (OSError,TypeError,ValueError,OverflowError):continue

def accent(studio):
    color=QColorDialog.getColor(parent=studio,title="Choose a bright accent for controls")
    if color.isValid():
        studio.prefs.setValue("appearance/color9",color.name())
        studio.theme()

def metrics(w):
    d=QDialog(w)
    d.setWindowTitle("Reviewed accuracy")
    d.resize(790,440)
    box=QVBoxLayout(d)
    box.addWidget(QLabel("Detection quality by game"))
    stats=intelligence.tally(intelligence.ledger())
    table=QTableWidget(len(stats),7)
    table.setHorizontalHeaderLabels(["Game","Correct","Wrong","Missed","Repeats","Precision","Recall"])
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    for i,(name,(ok,bad,miss,repeat)) in enumerate(sorted(stats.items())):
        for j,v in enumerate([name,ok,bad,miss,repeat,f"{ok/(ok+bad):.0%}" if ok+bad else "–",f"{ok/(ok+miss):.0%}" if ok+miss else "–"]):
            table.setItem(i,j,QTableWidgetItem(str(v)))
    box.addWidget(table)
    tip=QLabel("Based only on clips you rated. Correct includes Good, Excellent, Boring and Bad timing. Mark a manual cut as Missed event for each missed highlight. Recall only represents a match if you review it completely. Repeats are counted separately.")
    tip.setWordWrap(True)
    box.addWidget(tip)
    box.addWidget(button("Close",d.accept))
    d.exec()
    d.deleteLater()

def monitor(w):
    if getattr(w,"monitor9",None):
        w.monitor9.show()
        w.monitor9.raise_()
        return
    d=w.monitor9=QDialog(w,Qt.Tool|Qt.WindowStaysOnTopHint)
    d.setWindowTitle("RoundSnip   /   Monitor")
    d.resize(415,165)
    box=QVBoxLayout(d)
    stats,detail=QLabel(),QLabel()
    detail.setWordWrap(True)
    box.addWidget(stats)
    box.addWidget(detail)
    row=QHBoxLayout()
    box.addLayout(row)
    s=w.studio
    for name,fn in [("Queue",lambda:s.open_page(0)),("Pause",s.pause),("Resume",s.start),("Hide",d.hide)]:
        row.addWidget(button(name,fn,"small"))
    state=[None]
    def update():
        if not d.isVisible():return
        cpu,state[0]=automation.resources(state[0])
        stats.setText(cpu+"   "+(s.gpu or "GPU usage unavailable"))
        jobs=[f"{a['phase']}   {a['pct']:.0f}%   ·   {a['pct']/max(.1,time.monotonic()-a['start']):.1f}% / s" for a in s.work.values()]
        detail.setText("\n".join(jobs) if jobs else f"{s.mode}   ·   {len(s.jobs)} jobs\n"+w.status.text()[:88])
    timer=QTimer(d)
    timer.timeout.connect(update)
    timer.start(1300)
    d.show()
    update()

def dashboard(w):
    d=QDialog(w)
    d.setWindowTitle("RoundSnip   /   Dashboard")
    d.resize(875,575)
    box=QVBoxLayout(d)
    box.setContentsMargins(24,22,24,22)
    h=QLabel("Your workspace")
    h.setObjectName("heading")
    box.addWidget(h)
    total=sum(len(r.clips) for r in w.records)
    kept=sum(c.get("checked",False) for r in w.records for c in r.clips)
    jobs=w.studio.jobs
    counts=f"{len(w.records)} recordings     /     {kept} of {total} clips selected     /     {sum(j['state']=='Done' for j in jobs)} of {len(jobs)} jobs complete"
    box.addWidget(QLabel(counts))
    query=QLineEdit()
    query.setPlaceholderText("Search recent projects, open clips, game names, dialogue and queue history")
    box.addWidget(query)
    results=QListWidget()
    box.addWidget(results,1)
    actions=[]
    def add(text,data,search=""):
        actions.append((text,data,(text+" "+search).casefold()))
    for name in w.settings.value("recent9",[],type=list):
        if isinstance(name,str):add("Project     "+Path(name).stem,("project",name),name)
    if w.projects.file.is_file():add("Recovery     Last session",("project",str(w.projects.file)))
    for i,r in enumerate(w.records):
        for j,c in enumerate(r.clips):
            name=c.get("game",r.profile.get("game",""))
            add(f"Clip     {r.path.name}     ·     {name}     ·     {c.get('event','Highlight')}     ·     {c['start']:.1f} s",("clip",i,j),c.get("speech",""))
    for i,j in enumerate(jobs):
        add("Queue     "+str(j.get("title") or j.get("url") or Path(j["path"]).name)+"     ·     "+j["state"],("queue",j["id"]),j.get("detected",""))
    def show(text):
        terms=text.casefold().split()
        results.clear()
        for line,data,index in actions:
            if all(q in index for q in terms):
                item=QListWidgetItem(line)
                item.setData(Qt.UserRole,data)
                results.addItem(item)
                if results.count()>=250:break
        results.setCurrentRow(0)
    show("")
    query.textChanged.connect(show)
    results.itemActivated.connect(lambda *_:d.accept())
    query.returnPressed.connect(d.accept)
    row=QHBoxLayout()
    box.addLayout(row)
    def go(fn):
        d.reject()
        QTimer.singleShot(0,fn)
    for name,fn in [("Open project",w.projects.open),("Library",w.projects.library),("Accuracy",lambda:metrics(w)),("Monitor",lambda:monitor(w)),("Creator Studio",w.youtube)]:
        row.addWidget(button(name,lambda f=fn:go(f),"outline"))
    row.addWidget(button("Open",d.accept,"red"))
    if d.exec() and results.currentItem():
        key,*args=results.currentItem().data(Qt.UserRole)
        if key=="queue":
            for i,j in enumerate(jobs):
                if j["id"]==args[0]:
                    s=w.studio
                    s.offset9=(i//100)*100
                    s.refresh()
                    s.list.setCurrentRow(i%100)
                    s.open_page(0)
                    break
        elif w.task:w.note("Wait for processing to finish first.")
        elif key=="project":w.projects.restore(Path(args[0]))
        else:
            w.show_page(w.editor)
            w.files.setCurrentIndex(args[0])
            w.select_clip(args[1])
    d.deleteLater()

def early(w):
    d=QDialog(w)
    d.setWindowTitle("Live picks   /   provisional")
    d.resize(700,470)
    box=QVBoxLayout(d)
    box.addWidget(QLabel("Early results may change after the detail and duplicate checks."))
    listing=QListWidget()
    box.addWidget(listing)
    shown=[]
    def refresh():
        if shown==w.early:return
        shown[:]=w.early
        listing.clear()
        for file,game,t,event in shown:
            listing.addItem(f"{int(t//60):02d}:{int(t%60):02d}     {event}   ·   {game}   ·   {Path(file).name}")
    refresh()
    timer=QTimer(d)
    timer.timeout.connect(refresh)
    timer.start(1000)
    box.addWidget(button("Close",d.reject))
    d.exec()
    d.deleteLater()

def compare(w):
    if w.task or not w.current():return w.note("Select a finished cut in the editor.")
    import editing
    r=w.active
    w.pause()
    clip,layout,p=deepcopy(w.current()),deepcopy(r.layout),w.studio.options()
    if not w.preview_tmp:w.preview_tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    p.update(copy10=False,kit=False,covers10=False,preview12=True)
    def work(emit,stop):
        path,_=editing.deliver(r.path,r.meta,layout,clip,Path(w.preview_tmp.name)/"Compare",p,lambda f:emit("percent",round(f*100)),stop)
        return r.path,path,m.clip_spans(__import__("creator").story_cut(clip,p))
    w.launch("compare9",work)

def compare_result(w,pairs):
    d=QDialog(w)
    d.setWindowTitle("Source   /   Rendered preview")
    box=QVBoxLayout(d)
    row=QHBoxLayout()
    box.addLayout(row)
    screens=[]
    for size in [(500,410),(350,410)]:
        q=QLabel()
        q.setFixedSize(*size)
        q.setAlignment(Qt.AlignCenter)
        screens.append(q)
        row.addWidget(q)
    __import__("autopilot").compare(d,box,screens,pairs)

def vision(w):
    if w.task:return w.note("Finish the current job first.")
    s=w.studio
    selected=[(r,c) for r in w.records for c in r.clips if c.get("checked")]
    if not selected:return w.note("Select clips in the editor first.")
    model=s.fields["vision9"].text().strip()
    port=s.fields["model_port"].currentText()
    if not model:return QMessageBox.information(w,"Vision review","In Studio, enter a local vision model name beside the language model settings. A compatible image-capable chat server must be running on this PC.")
    selected=selected[:20]
    if QMessageBox.question(w,"Local vision review",f"Send three frames from each of {len(selected)} checked clips to {model} on 127.0.0.1 port {port}? Use a server you trust. The frames can include faces, chat and private information. Only the first 20 checked clips are included.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
    w.pause()
    def run(emit,stop):
        result=[]
        for i,(r,c) in enumerate(selected):
            emit("status",f"Local vision review   ·   {i+1} of {len(selected)}")
            guess=intelligence.vision_check(r.path,c,model,port,stop)
            result.append((r,c,guess))
            emit("percent",round((i+1)*100/len(selected)))
        return result
    w.launch("vision9",run)

def vision_result(w,result):
    import scout,precision
    d=QDialog(w)
    d.setWindowTitle("Review local suggestions")
    d.resize(710,450)
    box=QVBoxLayout(d)
    tip=QLabel("Check the suggestions you agree with. Interruptions will be unchecked in the editor. Other accepted labels will be marked as manual choices. No files will be sent to YouTube.")
    tip.setWordWrap(True)
    box.addWidget(tip)
    rows=QListWidget()
    box.addWidget(rows,1)
    for r,c,name in result:
        item=QListWidgetItem(f"{r.path.stem[:28]}    {c['start']:.1f} s    {c.get('event','Highlight')}   →   {name}")
        if name not in ("Playing","Unknown"):item.setCheckState(Qt.Unchecked)
        rows.addItem(item)
    box.addWidget(button("Apply agreed suggestions",d.accept,"red"))
    if d.exec():
        w.projects.tick()
        for i,(r,c,name) in enumerate(result):
            if rows.item(i).checkState()!=Qt.Checked:continue
            if name in precision.IGNORE:c.update(checked=False,excluded=name)
            else:c.update(event=name,reviewed=True)
            c["verification_note"]="Manually accepted after local vision review."
            scout.rating(c)
        w.populate()
        w.projects.tick()
    d.deleteLater()

"""Scored review and local personalization across the active project."""
from pathlib import Path
from collections import Counter
import json,time,sys
from PySide6.QtCore import Qt,QTimer,QSignalBlocker
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog,QLabel,QVBoxLayout,QHBoxLayout,QLineEdit,QComboBox,
    QSpinBox,QListWidget,QListWidgetItem,QMessageBox,QFileDialog,QFrame,QCheckBox,QSizePolicy)
import scout,batch,studio_media as m,clipper
from intake import button

def label(s,style="sub"):
    a=QLabel(s)
    a.setTextFormat(Qt.PlainText)
    a.setObjectName(style)
    a.setWordWrap(True)
    return a

def row(box):
    bar=QHBoxLayout()
    box.addLayout(bar)
    return bar

def review(w,analytics=False):
    if w.task:return w.note("Finish the active task before reviewing.")
    w.pause()
    pairs=[(r,c) for r in w.records for c in r.clips]
    d=QDialog(w)
    d.resize(980,630)
    d.setWindowTitle("Highlight review")
    box=QVBoxLayout(d)
    box.setContentsMargins(24,20,24,20)
    box.setSpacing(12)
    head=row(box)
    head.addWidget(label("Highlight review","heading"),1)
    p0=w.studio.options()
    if w.active:p0["game"]=w.active.profile.get("game",p0["game"])
    model=scout.profile_name(p0)
    def training_set():
        return [(r,c) for r,c in pairs if not p0.get("per_game") or r.profile.get("game")==p0["game"]]
    name_label=label("Personal ranking    /    "+(model or "Default"),"good")
    name_label.setMinimumWidth(220)
    head.addWidget(name_label)
    stats=label("")
    box.addWidget(stats)
    search=row(box)
    query=QLineEdit()
    query.setPlaceholderText("Find a recording, game, event or dialogue…")
    search.addWidget(query,1)
    kind=QComboBox()
    kind.addItems(["All moments","Action","Skill","Funny","Reaction","Clutch","Fails","HUD","Repeats","Kept","Unchecked"])
    search.addWidget(kind)
    score=QSpinBox()
    score.setPrefix("Score ≥ ")
    score.setRange(0,100)
    search.addWidget(score)
    main=row(box)
    hits=QListWidget()
    hits.setUniformItemSizes(True)
    hits.setMouseTracking(True)
    main.addWidget(hits,5)
    pane=QFrame()
    pane.setObjectName("box")
    pane.setFixedWidth(360)
    right=QVBoxLayout(pane)
    right.setContentsMargins(14,14,14,14)
    image=label("Hover over a suggestion for a preview")
    image.setAlignment(Qt.AlignCenter)
    image.setFixedSize(330,174)
    image.setStyleSheet("background:#0c0e13;color:#9da6b5;border-radius:8px")
    right.addWidget(image)
    title=label("Why this moment?","title")
    right.addWidget(title)
    details=label("")
    right.addWidget(details)
    right.addStretch()
    open_it=button("Review in editor",lambda:(hits.setCurrentRow(next((i for i in range(hits.count()) if hits.item(i).data(Qt.UserRole)==status["wanted"]),hits.currentRow())),d.accept()),"red")
    right.addWidget(open_it)
    main.addWidget(pane)
    cache={}
    timer=QTimer(d)
    timer.setSingleShot(True)
    status={"wanted":None,"task":None,"closing":False}
    motion=QTimer(d)
    motion.setInterval(210)
    def advance():
        frames=cache.get(status["wanted"],[])
        if frames:
            status["frame"]=(status.get("frame",0)+1)%len(frames)
            image.setPixmap(frames[status["frame"]])
    def display(i):
        status["frame"]=0
        image.setPixmap(cache[i][0])
        if len(cache[i])>1:motion.start()
    motion.timeout.connect(advance)
    def preview(prefetch=None):
        if status["task"] or status["closing"]:return
        i=status["wanted"] if prefetch is None else prefetch
        if i is None:return
        if i in cache:
            if prefetch is None:display(i)
            return
        r,c=pairs[i]
        at=c.get("peak",next(iter(m.clip_marks(c)),c["start"]))
        animated=not p0.get("reduced") and p0.get("speed")!="Performance"
        def stills(emit,stop):
            if animated:
                import signals_hud as hud
                args=["-ss",str(max(0,at-.7)),"-i",str(r.path),"-frames:v","8","-an","-vf","fps=5,scale=320:170:force_original_aspect_ratio=decrease,pad=320:170:(ow-iw)/2:(oh-ih)/2,format=rgb24","-f","rawvideo"]
                return [b for b in hud.blocks(args,320*170*3,stop) if len(b)==320*170*3]
            return [m.snapshot(r.path,at,480)]
        task=w.studio.task_cls(stills)
        status["task"]=task
        def done():
            status["task"]=None
            if not status["closing"] and task.result:
                from PySide6.QtGui import QImage
                pics=[]
                for raw in task.result:
                    img=QImage(raw,320,170,960,QImage.Format_RGB888).copy() if animated else QImage.fromData(raw)
                    if not img.isNull():pics.append(QPixmap.fromImage(img).scaled(image.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
                if pics:
                    if len(cache)>=8:cache.pop(next(iter(cache)))
                    cache[i]=pics
                    if status["wanted"]==i:
                        display(i)
                        if animated and prefetch is None and i+1<len(pairs) and i+1 not in cache and not __import__("automation").low_memory():
                            QTimer.singleShot(410,lambda:preview(i+1) if not status["closing"] and status["wanted"]==i else None)
            task.deleteLater()
            if not status["closing"] and status["wanted"]!=i and (prefetch is None or status["wanted"] not in cache):timer.start(80)
        task.finished.connect(done,Qt.QueuedConnection)
        task.start()
    timer.timeout.connect(preview)
    def show(item,previous=None):
        if not item:return
        i=item.data(Qt.UserRole)
        r,c=pairs[i]
        status["wanted"]=i
        motion.stop()
        if i in cache:display(i)
        else:image.setText("Loading preview…")
        timer.start(170)
        evidence=c.get("detection")
        title.setText(f"Interest  {scout.rank(c):.0f}    ·    Evidence  "+(str(evidence) if evidence is not None else "–"))
        details.setText((c.get("why") or "Manual or legacy selection")[:220]+"\n\n"+
           ("Possible repeat  ·  " if c.get("duplicate") else "")+c.get("reason","")[:88]+"\n"+c.get("speech","")[:125])
    def numbers():
        clips=[c for _,c in pairs]
        kept=[c for c in clips if c["checked"]]
        counts=Counter(scout.category(c) for c in clips)
        stats.setText(f"Recordings  {len(w.records)}    ·    Moments  {len(clips)}    ·    Kept  {len(kept)}    ·    "+
          f"{sum(m.clip_length(c) for c in kept):.0f} s selected    ·    {sum(bool(c.get('duplicate')) for c in clips)} likely repeats")
        stats.setToolTip("   /   ".join(f"{k} {v}" for k,v in counts.items()))
    def refresh(*_):
        from roundsnip import stamp
        with QSignalBlocker(hits):
            hits.clear()
            mode=kind.currentText()
            for i in sorted(range(len(pairs)),key=lambda i:-scout.rank(pairs[i][1])):
                r,c=pairs[i]
                if scout.rank(c)<score.value():continue
                tags=[scout.category(c),"Kept" if c["checked"] else "Unchecked"]
                if c.get("duplicate"):tags.append("Repeats")
                if c.get("reaction"):tags.append("Reaction")
                if mode!="All moments" and mode not in tags:continue
                event=c.get("event") or (str(len(m.clip_marks(c)))+"K" if m.clip_marks(c) else "Cut")
                text=f"{scout.rank(c):.0f}    {tags[0]}  ·  {event}     {stamp(c['start'])}    {r.path.name}"
                body=" ".join([text,r.profile.get("game",""),c.get("speech",""),*c.get("also",[])]).casefold()
                if not all(k in body for k in query.text().casefold().split()):continue
                item=QListWidgetItem(text)
                item.setData(Qt.UserRole,i)
                item.setToolTip(c.get("why",""))
                item.setCheckState(Qt.Checked if c["checked"] else Qt.Unchecked)
                hits.addItem(item)
        numbers()
        open_it.setEnabled(bool(hits.count()))
        feedback.setEnabled(bool(hits.count()))
        if hits.count():hits.setCurrentRow(0)
        else:
            status["wanted"]=None
            title.setText("No matches" if pairs else "Scan your first recording")
            details.setText("Try a broader filter." if pairs else "Use Browse videos on Home. Reviews and personal learning stay on this PC.")
            motion.stop()
            image.setText("No preview")
    def changed(item):
        c=pairs[item.data(Qt.UserRole)][1]
        c["checked"]=item.checkState()==Qt.Checked
        c["reviewed"]=True
        numbers()
    def keep(on):
        with QSignalBlocker(hits):
            for i in range(hits.count()):
                item=hits.item(i)
                item.setCheckState(Qt.Checked if on else Qt.Unchecked)
                c=pairs[item.data(Qt.UserRole)][1]
                c.update(checked=on,reviewed=True)
        refresh()
    feedback=QComboBox()
    feedback.addItems(["Rate this moment…","Excellent","Good","Boring","Wrong detection","Duplicate","Bad timing","Missed event"])
    def rate(index):
        i=status["wanted"]
        if i is None or not index:return
        r,c=pairs[i]
        c.update(feedback=feedback.itemText(index),reviewed=True,checked=index in (1,2,7))
        if index==5:c["duplicate"]=True
        elif index in (1,2,7):c.pop("duplicate",None)
        if index==1:c["favorite"]=True
        __import__("library12").update(r.path,c,dict(feedback=c["feedback"],reviewed=True,checked=c.get("checked",False)))
        try:__import__("intelligence").record(r,c)
        except OSError:stats.setText("Rating applied to project. Unable to save personal history.")
        scout.rating(c)
        feedback.setCurrentIndex(0)
        for k in range(hits.count()):
            it=hits.item(k)
            if it.data(Qt.UserRole)==i:
                with QSignalBlocker(hits):it.setCheckState(Qt.Checked if c["checked"] else Qt.Unchecked)
                it.setToolTip(c["feedback"]+" · "+c.get("why",""))
                break
        numbers()
        stats.setText(stats.text()+"    ·    Saved "+c["feedback"])
    feedback.activated.connect(rate)
    right.insertWidget(right.count()-1,feedback)
    actions=QHBoxLayout()
    def explain():
        if status["wanted"] is None:return
        c=pairs[status["wanted"]][1]
        QMessageBox.information(d,"Explain detection",__import__("intelligence").label_summary(c))
    actions.addWidget(button("Explain detection",explain,"small"))
    actions.addWidget(button("By game",lambda:__import__("control9").metrics(d),"small"))
    right.insertLayout(right.count()-1,actions)
    def metrics():
        clips=[c for _,c in pairs]
        reviews=[c for c in clips if c.get("reviewed")]
        accepted=sum(c["checked"] for c in reviews)
        rate=f"{accepted/len(reviews):.0%}" if reviews else "No decisions yet"
        counts=Counter(scout.category(c) for c in clips)
        m0=scout.read_model(model)
        decisions=Counter(c["feedback"] for c in clips if c.get("feedback"))
        evaluated=sum(decisions[k] for k in ("Excellent","Good","Boring","Wrong detection"))
        exact=f'{(evaluated-decisions["Wrong detection"])/evaluated:.0%}' if evaluated else "Needs ratings"
        QMessageBox.information(d,"Project analytics",
            f"Reviewed decisions    {len(reviews)}\nKept from reviewed    {rate}\nManual cuts    "+
            str(sum("score" not in c for c in clips))+"\n"+
            "\n".join(f"{k}    {v}" for k,v in counts.items())+
            f"\n\nValid detections among rated examples    {exact}\n"+
            "\n".join(f"{k}    {n}" for k,n in decisions.items())+
            f"\n\nTraining examples seen    {m0.get('count',0)}\nPreferred duration    {m0.get('length',0)} s\n\nKeep rate measures your choices. It cannot establish detector accuracy.")
    def learn():
        try:
            group=training_set()
            result=scout.train(model,[c for _,c in group])
            w.studio.fields["adapt"].setChecked(True)
            for _,c in group:
                scout.personal(c,result)
                scout.rating(c)
            refresh()
            stats.setText(f"Ranking updated from {len(group)} choices. Preferred duration {result['length']} s. Change profiles under Detection.")
        except (ValueError,OSError) as e:stats.setText(str(e) or "Could not save preferences.")
    def preferences(mode):
        file=scout.model_path(model)
        try:
            if mode=="Undo":
                old=file.with_suffix(".previous")
                if not old.exists():return stats.setText("No earlier model for this profile.")
                data=scout.validate(json.loads(old.read_text()))
                current=scout.read_model(model)
                batch.atomic(file,data)
                if current:batch.atomic(old,current)
                w.studio.fields["adapt"].setChecked(True)
            elif mode=="Reset":
                if QMessageBox.question(d,"Reset profile","Remove only this profile’s learned ranking?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
                file.unlink(missing_ok=True)
                file.with_suffix(".previous").unlink(missing_ok=True)
                data={}
            elif mode=="Export":
                data=scout.read_model(model)
                if not data:return stats.setText("Train this profile first.")
                name,_=QFileDialog.getSaveFileName(d,"Save anonymous ranking weights","preferences.json","Ranking (*.json)")
                if name:batch.atomic(Path(name),data)
                return
            else:
                name,_=QFileDialog.getOpenFileName(d,"Import ranking weights","","Ranking (*.json)")
                if not name:return
                path=Path(name)
                if path.stat().st_size>4000:raise ValueError
                data=scout.validate(json.loads(path.read_text(encoding="utf-8-sig")))
                if file.exists() and QMessageBox.question(d,"Import ranking","Replace the current ranking profile?")!=QMessageBox.Yes:return
                batch.atomic(file,data)
                w.studio.fields["adapt"].setChecked(True)
            for _,c in training_set():
                scout.personal(c,data)
                scout.rating(c)
            refresh()
        except (ValueError,KeyError,TypeError,OSError,OverflowError,RecursionError):stats.setText("Unable to read or write the ranking profile.")
    hits.itemEntered.connect(show)
    hits.currentItemChanged.connect(show)
    hits.itemChanged.connect(changed)
    hits.itemDoubleClicked.connect(lambda *_:d.accept())
    kind.currentIndexChanged.connect(refresh)
    query.textChanged.connect(refresh)
    score.valueChanged.connect(refresh)
    tools=row(box)
    tools.addWidget(button("Keep visible",lambda:keep(True)))
    tools.addWidget(button("Uncheck visible",lambda:keep(False)))
    tools.addWidget(button("Analytics",metrics))
    tools.addStretch()
    tools.addWidget(button("Learn from checklist",learn,"outline"))
    for name in ["Undo","Import","Export","Reset"]:tools.addWidget(button(name+" model",lambda n=name:preferences(n),"flat"))
    box.addWidget(label("Changes to checkmarks apply immediately. Learn uses all checked and unchecked clips. Press Esc to close."))
    if pairs:w.projects.tick()
    refresh()
    if analytics:QTimer.singleShot(0,metrics)
    edit=d.exec()
    status["closing"]=True
    timer.stop()
    motion.stop()
    if status["task"]:
        status["task"].cancel.set()
        status["task"].wait()
    if edit and hits.currentItem():
        r,c=pairs[hits.currentItem().data(Qt.UserRole)]
        w.show_page(w.editor)
        w.files.setCurrentIndex(w.records.index(r))
        w.filter.setCurrentIndex(0)
        r.selected=r.clips.index(c)
    if pairs:
        w.populate()
        w.projects.tick()
    d.deleteLater()

def keys_dialog(w):
    from PySide6.QtWidgets import QFormLayout,QKeySequenceEdit
    from PySide6.QtGui import QShortcut,QKeySequence
    dlg=QDialog(w)
    dlg.setWindowTitle("Keyboard shortcuts")
    form=QFormLayout(dlg)
    fields={}
    for key,name in zip(w.keys,["Play / pause","Open recordings","Export","Highlights","AI Director","Commands"]):
        ctrl=QKeySequenceEdit(w.keys[key].key())
        ctrl.setMaximumSequenceLength(1)
        fields[key]=ctrl
        form.addRow(name,ctrl)
    warn=label("Use unique keys. Other project shortcuts remain assigned.")
    form.addRow(warn)
    def save():
        values=[ctrl.keySequence().toString() for ctrl in fields.values()]
        taken={s.key().toString() for s in w.findChildren(QShortcut) if s not in w.keys.values()}
        if "" in values or len(set(values))!=len(values) or set(values)&taken:
            warn.setText("Choose a different shortcut. One is blank or already in use.")
            return
        for k,v in zip(fields,values):
            w.settings.setValue("hotkeys/"+k,v)
            w.keys[k].setKey(QKeySequence(v))
        dlg.accept()
    form.addRow(button("Defaults",lambda:[ctrl.setKeySequence(QKeySequence(k)) for k,ctrl in fields.items()]),button("Save",save,"red"))
    dlg.exec()
    dlg.deleteLater()

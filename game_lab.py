"""Select a game, calibrate on the current video frame, and exchange data-only packs."""
import re,json
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QRectF,QSignalBlocker
from PySide6.QtGui import QPainter,QColor,QPen,QImage
from PySide6.QtWidgets import (QDialog,QLabel,QVBoxLayout,QHBoxLayout,QListWidget,
    QLineEdit,QWidget,QComboBox,QSpinBox,QFileDialog,QMessageBox,QInputDialog,QCheckBox)
import games,batch
from intake import button
from studio_preview import fit

class Surface(QWidget):
    def __init__(self,image):
        super().__init__()
        self.image=image
        self.setMinimumSize(428,198)
        self.anchor=self.box=None
        self.area=QRectF()
        self.gray=None
        if not image.isNull():
            a=image.convertToFormat(QImage.Format_Grayscale8)
            self.gray=np.frombuffer(a.constBits(),np.uint8).reshape(a.height(),a.bytesPerLine())[:,:a.width()].copy()
            self.setCursor(Qt.CrossCursor)

    def paintEvent(self,e):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor("#101219"))
        if self.image.isNull():
            p.setPen(QColor("#b6c0d2"))
            p.drawText(self.rect(),Qt.AlignCenter,"Open a recording and pause on a HUD icon\nto teach an event here.")
        else:
            self.area=fit(QRectF(self.rect()),self.image.width(),self.image.height())
            p.drawImage(self.area,self.image)
            if self.box:
                p.setPen(QPen(QColor("#85f1bf"),2))
                p.drawRect(self.box)
        p.end()

    def mousePressEvent(self,e):
        if self.area.contains(e.position()):self.anchor=e.position()
    def mouseMoveEvent(self,e):
        if self.anchor is not None:
            self.box=QRectF(self.anchor,e.position()).normalized().intersected(self.area)
            self.update()
    def mouseReleaseEvent(self,e):
        self.mouseMoveEvent(e)
        self.anchor=None

    def region(self):
        if not self.box or min(self.box.height(),self.box.width())<6:raise ValueError("Draw a box on the paused frame first.")
        a,b=self.area,self.box
        return [(b.x()-a.x())/a.width(),(b.y()-a.y())/a.height(),b.width()/a.width(),b.height()/a.height()]

def open_lab(w):
    w.pause()
    studio=w.studio
    d=QDialog(studio if studio.isVisible() else w)
    d.setWindowTitle("Game library")
    d.resize(924,680)
    box=QHBoxLayout(d)
    box.setContentsMargins(24,20,24,20)
    box.setSpacing(24)
    left=QVBoxLayout()
    box.addLayout(left,2)
    def label(text,kind="sub"):
        l=QLabel(text)
        l.setObjectName(kind)
        l.setWordWrap(True)
        l.setTextFormat(Qt.PlainText)
        return l
    left.addWidget(label("Games","title"))
    query=QLineEdit()
    query.setPlaceholderText("Find a game")
    left.addWidget(query)
    family=QComboBox()
    family.addItems(["All games","Mobile games","My profiles",*games.GROUPS.keys()])
    left.addWidget(family)
    listing=QListWidget()
    left.addWidget(listing,1)
    panel=QWidget()
    body=QVBoxLayout(panel)
    body.setContentsMargins(0,0,0,0)
    body.setSpacing(9)
    box.addWidget(panel,5)
    title=label("Game profile","title")
    body.addWidget(title)
    about=label("")
    body.addWidget(about)
    surface=Surface(w.source.frame.copy() if w.active else QImage())
    body.addWidget(surface,1)
    import engine10
    body.addWidget(label("Box only digits for Kill counter, Score counter, Health value or Ammo value. Type Map Ascent, Mode Ranked or Weapon Vandal for context. Teach My kill, Assist and Teammate kill separately."))
    row=QHBoxLayout()
    body.addLayout(row)
    kind=QComboBox()
    kind.setEditable(True)
    row.addWidget(kind,1)
    threshold=QSpinBox()
    threshold.setRange(50,99)
    threshold.setValue(82)
    threshold.setSuffix("% match")
    row.addWidget(threshold)
    negative=QCheckBox("False match")
    row.addWidget(negative)
    example_list=QComboBox()
    row2=QHBoxLayout()
    body.addLayout(row2)
    row2.addWidget(example_list,1)
    row3=QHBoxLayout()
    body.addLayout(row3)
    timing=[]
    for k in ["Before","After","Min gap"]:
        spin=QSpinBox()
        spin.setSuffix(" s")
        spin.setRange(1,90)
        timing.append(spin)
        row3.addWidget(QLabel(k))
        row3.addWidget(spin,1)
    note=label("The highlighted game applies to future scans. Reopen footage to rescan.")
    body.addWidget(note)
    row4=QHBoxLayout()
    body.addLayout(row4)
    custom=games.installed()
    profiles={**{n:games.profile(n) for n in games.CATALOG},**custom}
    active=[None]
    def refresh():
        example_list.clear()
        for e in active[0]["examples"]:
            example_list.addItem(("Exclude  " if e["negative"] else "")+e["label"]+f"   ·   {e['threshold']:.0%}")
        if not example_list.count():example_list.addItem("No HUD examples yet")
    def selected(name):
        if not name:return
        if active[0] is not None:active[0]["timing"]=[x.value() for x in timing]
        p=profiles[name]
        active[0]=p
        title.setText(name+"   /   "+p["group"])
        about.setText(("Native detector with optional example matching. Timing controls apply to extra events."
            if name in games.NATIVE else "Motion and sound profile. Specific events require matching HUD examples."))
        kind.clear()
        kind.addItems(list(dict.fromkeys([*p["tags"],*engine10.priority(name,p["group"]),"Game HUD",*games.precision.IGNORE,*games.intelligence.REGIONS,*engine10.COUNTERS,*engine10.EXAMPLES])))
        for ctrl,val in zip(timing,p["timing"]):ctrl.setValue(val)
        refresh()
    def choose(name):
        query.clear()
        family.setCurrentIndex(0)
        listing.clear()
        listing.addItems(sorted(profiles))
        hits=listing.findItems(name,Qt.MatchExactly)
        listing.setCurrentItem(hits[0] if hits else listing.item(0))
    def filt(*_):
        group=family.currentText()
        visible=[]
        for i in range(listing.count()):
            item=listing.item(i)
            name=item.text()
            show=(not query.text().strip() or query.text().casefold() in name.casefold()) and (
                group=="All games" or group=="Mobile games" and name in games.MOBILE or
                group=="My profiles" and name in custom or profiles[name]["group"]==group)
            item.setHidden(not show)
            if show:visible.append(item)
        panel.setEnabled(bool(visible))
        if not visible:note.setText("No profiles match. Change the filter or create a game.")
        elif listing.currentItem() not in visible:listing.setCurrentItem(visible[0])
        if visible and note.text().startswith("No profiles match"):note.setText("Reopen your footage to rescan with this profile.")
    query.textChanged.connect(filt)
    family.currentTextChanged.connect(filt)
    listing.currentTextChanged.connect(selected)
    def example():
        try:
            p=active[0]
            if len(p["examples"])>=20:raise ValueError("Remove an example before adding another.")
            e=games.sample(surface.gray,surface.region(),kind.currentText(),threshold.value()/100,negative.isChecked())
            p["examples"].append(e)
            refresh()
            example_list.setCurrentIndex(example_list.count()-1)
            note.setText("Example added. Save this profile before closing.")
        except ValueError as exc:note.setText(str(exc))
    def test():
        if surface.gray is None:return note.setText("Open a recording to test matching.")
        notes=[e["label"]+f" {games.similarity(surface.gray,e):.0%}" for e in active[0]["examples"]]
        note.setText("   ·   ".join(notes[:5]) or "Add an example first.")
    def remove():
        if active[0]["examples"]:
            active[0]["examples"].pop(example_list.currentIndex())
            refresh()
    def create():
        name,ok=QInputDialog.getText(d,"Create profile","Game name")
        if ok:
            try:
                name=games.validate(games.profile(name))["name"]
                if name.casefold() in {k.casefold() for k in profiles}:raise ValueError("This name is already in use.")
                profiles[name]=games.profile(name)
                choose(name)
            except ValueError as exc:note.setText(str(exc))
    def get_remote():
        from PySide6.QtCore import QEventLoop
        raw,ok=QInputDialog.getText(d,"Download one game pack","Paste the HTTPS URL of a public JSON pack on raw.githubusercontent.com")
        if not ok:return
        worker=w.studio.task_cls(lambda emit,stop:games.download_pack(raw.strip(),stop))
        loop=QEventLoop()
        worker.finished.connect(loop.quit)
        d.setEnabled(False)
        note.setText("Checking profile…")
        worker.start()
        loop.exec()
        d.setEnabled(True)
        if worker.result:
            pack=worker.result
            profiles[pack["name"]]=pack
            choose(pack["name"])
            note.setText("Downloaded for review. Choose Save and use to install.")
        else:note.setText(worker.problem or "Download unavailable.")
        worker.deleteLater()
    def import_pack():
        file,_=QFileDialog.getOpenFileName(d,"Import game profile","","Game pack (*.json)")
        if not file:return
        try:
            p=games.read_pack(Path(file))
            if p["name"] in profiles and QMessageBox.question(d,"Replace profile","Review this imported profile in place of the existing one? Save to keep it.")!=QMessageBox.Yes:return
            profiles[p["name"]]=p
            choose(p["name"])
            note.setText("Imported for review. Choose Save and use to install.")
        except (ValueError,OSError,KeyError,TypeError,RecursionError):note.setText("Invalid or unsupported game pack.")
    def save(export=False):
        p=active[0]
        p["timing"]=[x.value() for x in timing]
        try:
            if export:
                file,_=QFileDialog.getSaveFileName(d,"Export timing and small grayscale examples",re.sub(r"[^\w-]","_",p["name"])+".json","Game profile (*.json)")
                if file:batch.atomic(Path(file),games.validate(p))
                return
            batch.atomic(games.pack_path(p["name"]),games.validate(p))
            combo=studio.fields["game"]
            if combo.findText(p["name"])<0:combo.addItem(p["name"])
            combo.setCurrentText(p["name"])
            if hasattr(w,"home_game"):
                if w.home_game.findText(p["name"])<0:w.home_game.addItem(p["name"])
                w.home_game.setCurrentText(p["name"])
            d.accept()
        except (ValueError,OSError) as exc:note.setText(str(exc))
    row.addWidget(button("Add example",example))
    row2.addWidget(button("Test frame",test,"small"))
    row2.addWidget(button("Remove",remove,"small"))
    left.addWidget(button("New game",create,"outline"))
    left.addWidget(button("Import pack",import_pack))
    left.addWidget(button("Download pack",get_remote))
    row4.addWidget(button("Export pack",lambda:save(True),"outline"))
    row4.addStretch()
    row4.addWidget(button("Cancel",d.reject,"flat"))
    row4.addWidget(button("Save and use",save,"red"))
    choose(studio.fields["game"].currentText())
    d.exec()
    d.deleteLater()

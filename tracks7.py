"""Montage lanes. One source sequence plus a continuous soundtrack and a voiceover."""
from pathlib import Path
from PySide6.QtCore import Qt,QRectF
from PySide6.QtGui import QColor,QPainter
from PySide6.QtWidgets import (QWidget,QDialog,QLabel,QHBoxLayout,QVBoxLayout,QFileDialog,QDoubleSpinBox,
    QCheckBox,QComboBox,QListWidget,QListWidgetItem,QAbstractItemView)
from studio_media import clip_length
from intake import button
import creator

class Lanes(QWidget):
    def __init__(self,listing,r,music,voice,delay,offset):
        super().__init__()
        self.listing,self.r=listing,r
        self.tracks=[music,voice]
        self.delay,self.offset=delay,offset
        self.setMinimumHeight(163)
        self.drag=None
        self.blocks=[]
        self.span=1
        self.setCursor(Qt.OpenHandCursor)
    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(),QColor("#11131a"))
        rows=[(i,self.r.clips[self.listing.item(i).data(Qt.UserRole)]) for i in range(self.listing.count())]
        rows=[(i,c) for i,c in rows if c["checked"]]
        self.span=max(1,sum(clip_length(c) for _,c in rows))
        self.scale=(self.width()-112)/self.span
        self.blocks=[]
        for i in range(6):
            x=94+i*self.span/5*self.scale
            painter.setPen(QColor("#333640"))
            painter.drawLine(int(x),24,int(x),154)
            painter.setPen(QColor("#b7bccc"))
            painter.drawText(int(x)-12,17,(f"{self.span*i/5:.1f}s" if self.span<10 else f"{self.span*i/5:.0f}s"))
        def block(x,y,width,color,text):
            rect=QRectF(x,y,max(1,width-2),32)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(rect,5,5)
            painter.setPen(QColor("#f1f4ff"))
            painter.drawText(rect.adjusted(7,0,-4,0),Qt.AlignLeft|Qt.AlignVCenter,text)
            return rect
        for i,t in enumerate(["Video","Music","Voice"]):
            painter.setPen(QColor("#b6baca"))
            painter.drawText(13,50+i*43,t)
        x=94
        for pos,(i,c) in enumerate(rows):
            width=self.scale*clip_length(c)
            self.blocks.append((i,block(x,29,width,"#953e3b" if i==self.listing.currentRow() else ("#4e5277" if pos%2 else "#424664"),f"{pos+1}   {clip_length(c):.1f}s")))
            x+=width
        for i,track in enumerate(self.tracks):
            x=94+(self.delay.value()*self.scale if i else 0)
            if track["path"] and x<self.width()-18:
                note=Path(track["path"]).name
                if i==0:note=f"In {self.offset.value():.1f}s    ·   "+note
                block(x,72+43*i,self.width()-18-x,"#235c54" if not i else "#2b547a",note)
        painter.end()
    def mousePressEvent(self,e):
        pos=e.position()
        for i,rect in self.blocks:
            if rect.contains(pos):
                self.listing.setCurrentRow(i)
                self.drag=("video",i)
                return
        if pos.y()>70:self.drag=("audio",pos.x(),self.offset.value(),self.delay.value(),pos.y()>110)
    def mouseMoveEvent(self,e):
        if self.drag and self.drag[0]=="audio":
            _,x,base,delay,voice=self.drag
            delta=(e.position().x()-x)/self.scale
            if voice:self.delay.setValue(min(self.span,delay+delta))
            else:self.offset.setValue(base-delta)
    def mouseReleaseEvent(self,e):
        if self.drag and self.drag[0]=="video":
            for i,rect in self.blocks:
                if rect.contains(e.position()):
                    src=self.drag[1]
                    if i!=src:
                        item=self.listing.takeItem(src)
                        self.listing.insertItem(i,item)
                        self.listing.setCurrentRow(i)
                    break
        self.drag=None
        self.update()

def arrange(w,r):
    d=QDialog(w)
    d.setWindowTitle("Montage timeline")
    d.resize(820,660)
    box=QVBoxLayout(d)
    box.setContentsMargins(22,18,22,18)
    title=QLabel("Montage timeline")
    title.setObjectName("heading")
    box.addWidget(title)
    box.addWidget(QLabel("Drag cuts into order or slide audio to set its timing. Times show this recording before effects."))
    listing=QListWidget()
    listing.setDragDropMode(QAbstractItemView.InternalMove)
    listing.setDefaultDropAction(Qt.MoveAction)
    for i,c in enumerate(r.clips):
        item=QListWidgetItem(("Keep   " if c["checked"] else "Skip    ")+w.summary_text(c))
        item.setData(Qt.UserRole,i)
        listing.addItem(item)
    p=w.studio.options()
    def spin(k):
        field=QDoubleSpinBox()
        field.setSuffix(" s")
        field.setRange(0,3600)
        try:field.setValue(float(p.get(k,"0")))
        except ValueError:pass
        return field
    music,voice={"path":p.get("music","")},{"path":p.get("narration","")}
    delay,offset=spin("voice_delay"),spin("music_offset")
    lanes=Lanes(listing,r,music,voice,delay,offset)
    box.addWidget(lanes)
    box.addWidget(listing,1)
    def refresh(*_):lanes.update()
    listing.currentRowChanged.connect(refresh)
    listing.model().rowsMoved.connect(refresh)
    def audio(track,title,field,gain):
        row=QHBoxLayout()
        box.addLayout(row)
        name=QLabel()
        name.setTextFormat(Qt.PlainText)
        def set_path(path):
            track["path"]=path
            name.setText(Path(path).name[:32] if path else "Empty")
            lanes.update()
        set_path(track["path"])
        def load():
            path,_=QFileDialog.getOpenFileName(d,"Select "+title,"","Audio (*.wav *.mp3 *.m4a *.ogg *.flac *.aac)")
            if path:set_path(path)
        row.addWidget(button(title,load,"outline"))
        row.addWidget(name,1)
        row.addWidget(button("Clear",lambda:set_path(""),"flat"))
        row.addWidget(QLabel("Start" if track is music else "Delay"))
        row.addWidget(field)
        field.valueChanged.connect(refresh)
        levels=QComboBox()
        src=w.studio.fields[gain]
        levels.addItems([src.itemText(i) for i in range(src.count())])
        levels.setCurrentText(p[gain])
        row.addWidget(levels)
        return levels
    mg=audio(music,"Music",offset,"music_gain")
    vg=audio(voice,"Voiceover",delay,"voice_gain")
    beat=QCheckBox("Align cuts to detected beats when possible")
    beat.setChecked(p.get("beat",False))
    box.addWidget(beat)
    row=QHBoxLayout()
    box.addLayout(row)
    row.addStretch()
    row.addWidget(button("Cancel",d.reject,"flat"))
    row.addWidget(button("Apply and enable montage",d.accept,"red"))
    if d.exec():
        w.projects.tick()
        r.clips=[r.clips[listing.item(i).data(Qt.UserRole)] for i in range(listing.count())]
        w.studio.set_options(dict(montage=True,continuous=True,beat=beat.isChecked(),music=music["path"],
             narration=voice["path"],voice_delay=str(delay.value()),music_offset=str(offset.value()),
             music_gain=mg.currentText(),voice_gain=vg.currentText()))
        w.populate()
        w.projects.tick()
    d.deleteLater()

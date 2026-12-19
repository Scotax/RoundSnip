"""Cut and export review without shelling out to the default media app."""
from pathlib import Path
import re

from PySide6.QtCore import Qt, QTimer, QUrl, QRectF, QSignalBlocker
from PySide6.QtGui import QImage, QPainter, QColor, QShortcut
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink, QAudioOutput
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QSlider,
                               QPushButton,QComboBox,QCheckBox,QListWidget,QListWidgetItem,
                               QSizePolicy)
from studio_preview import Monitor, fit
from studio_media import clamp, clip_length, source_at, elapsed_at, skip_to, show_feed


class Picture(QWidget):
    def __init__(self):
        super().__init__()
        self.frame=QImage()
        self.setMinimumSize(320,260)

    def display(self,frame):
        if frame.isValid():
            self.frame=frame.toImage()
            self.update()

    def paintEvent(self,e):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor("#0d0e12"))
        if not self.frame.isNull():
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            target=fit(QRectF(self.rect()),self.frame.width(),self.frame.height())
            p.drawImage(target,self.frame)
        p.end()


class Scrubber(QSlider):
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self.mouseMoveEvent(e)
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self,e):
        if self.isSliderDown():
            self.setSliderPosition(round(self.maximum()*clamp(e.position().x()/max(1,self.width()),0,1)))

    def mouseReleaseEvent(self,e):
        self.setSliderDown(False)


def clock(ms):
    tenth=max(0,round(ms/100))
    return f"{tenth//600:02d}:{tenth//10%60:02d}.{tenth%10}"


SAVED_CUT=re.compile(r"_(?:(M\d+)_(R\d+)_)?(\d{2,}-\d\d-\d\d)_(\d+K|cut)_(short|wide|portrait|square)_[0-9a-f]+$")
LIVE_CUT=re.compile(r"Live_(\d{8})-\d{6}-[0-9a-f]+_(\d+)_(\d+K)")


def saved_order(newest_first):
    """Keep recent recordings first, playing each recording in source order."""
    groups={}
    for path in newest_first:
        cut=SAVED_CUT.search(path.stem)
        live=LIVE_CUT.fullmatch(path.stem)
        if cut and cut[1]:
            key=("rounds",path.stem[:cut.start()])
            order=tuple(map(int,cut[3].split("-")))
        elif live:
            key=("live",path.stem[:live.start(2)])
            order=(int(live[2]),)
        else:
            key,order=path,()
        groups.setdefault(key,[]).append((order,path))
    return [path for group in groups.values() for _,path in sorted(group,key=lambda item:item[0])]


def saved_title(path):
    match=SAVED_CUT.search(path.stem)
    if match:
        game,round_id,stamp,count,kind=match.groups()
        shape={"short":"Vertical","wide":"Landscape","square":"Square","portrait":"4:5"}[kind]
        prefix=f"{game} {round_id}   " if game else ""
        return f"{prefix}{count.upper()}     {stamp.replace('-',':')}    ·    {shape}"
    match=LIVE_CUT.fullmatch(path.stem)
    if match:
        day,seq,count=match.groups()
        return f"{count}    Live #{int(seq)}    ·    {day[6:]}/{day[4:6]}"
    return path.stem if len(path.stem)<=32 else path.stem[:20]+"…"+path.stem[-10:]


def label(s,style):
    w=QLabel(s)
    w.setObjectName(style)
    w.setTextFormat(Qt.TextFormat.PlainText)
    return w


def btn(s,func,style="small"):
    w=QPushButton(s)
    w.setObjectName(style)
    w.setAutoDefault(False)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.clicked.connect(lambda checked=False:func())
    return w


class ReviewPlayer(QDialog):
    """With no paths, reuse the editor players and render a larger portrait monitor."""
    def __init__(self,editor,paths=None,index=0):
        super().__init__(editor)
        self.editor=editor
        self.files=[Path(p) for p in paths] if paths else []
        self.cuts=not self.files
        self.start=0
        self.end=0
        self.ended=False
        self.closing=False
        self.moving=False
        self.resume_after_seek=False
        self.setWindowTitle("RoundSnip  •  Review")
        self.setMinimumSize(760,530)
        self.resize(940,min(830,max(565,self.screen().availableGeometry().height()-100)))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
        editor.pause()
        self.player=editor.game if self.cuts else QMediaPlayer(self)
        self.audio=editor.audio if self.cuts else QAudioOutput(self)
        self.levels=[(self.audio,self.audio.volume() if self.cuts else 1.0)]
        if self.cuts:
            self.levels.append((editor.web_audio,editor.web_audio.volume()))
            self.screen_view=Monitor(True)
            self.screen_view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.screen_view.set_video(editor.active.meta,editor.active.layout)
        else:
            self.screen_view=Picture()
            self.sink=QVideoSink(self)
            self.sink.videoFrameChanged.connect(self.screen_view.display)
            self.player.setVideoSink(self.sink)
            self.player.setAudioOutput(self.audio)
            self.player.errorOccurred.connect(self.error)
            self.player.durationChanged.connect(self.duration_changed)

        outer=QVBoxLayout(self)
        outer.setContentsMargins(20,16,20,16)
        outer.setSpacing(12)
        header=QHBoxLayout()
        outer.addLayout(header)
        header.addWidget(label("Review clips" if self.cuts else "Playback","title"))
        self.number=label("","pill")
        header.addWidget(self.number)
        header.addStretch()
        header.addWidget(btn("Full screen    F",self.full,"flat"))
        header.addWidget(btn("Done",self.accept,"outline"))
        content=QHBoxLayout()
        outer.addLayout(content,1)
        self.video_col=QVBoxLayout()
        content.addLayout(self.video_col,1)
        self.video_col.addWidget(self.screen_view,1)
        self.message=label("","sub")
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.video_col.addWidget(self.message)
        self.sidebar=QWidget()
        self.sidebar.setFixedWidth(292)
        content.addWidget(self.sidebar)
        side=QVBoxLayout(self.sidebar)
        side.setContentsMargins(8,0,0,0)
        self.list=QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.addWidget(self.list,1)
        self.keep=QCheckBox("Include in export")
        self.keep.toggled.connect(self.include)
        self.keep.setVisible(self.cuts)
        side.addWidget(self.keep)
        self.loop=QCheckBox("Loop this clip")
        self.next_auto=QCheckBox("Play next automatically")
        self.loop.toggled.connect(lambda on:on and self.next_auto.setChecked(False))
        self.next_auto.toggled.connect(lambda on:on and self.loop.setChecked(False))
        side.addWidget(self.loop)
        side.addWidget(self.next_auto)
        if self.cuts:
            for i,c in enumerate(editor.active.clips):
                self.list.addItem(f"{i+1:02}   {editor.summary_text(c)}")
        else:
            for p in self.files:
                item=QListWidgetItem(saved_title(p))
                item.setToolTip(p.name)
                self.list.addItem(item)
        self.seek=Scrubber(Qt.Orientation.Horizontal)
        self.seek.setRange(0,0)
        self.seek.setTracking(True)
        self.seek.sliderPressed.connect(self.begin_seek)
        self.seek.sliderMoved.connect(self.scrub)
        self.seek.sliderReleased.connect(self.finish_seek)
        outer.addWidget(self.seek)
        row=QHBoxLayout()
        outer.addLayout(row)
        self.prev=btn("‹  Prev",lambda:self.change(-1))
        self.play_button=btn("Play",self.toggle,"red")
        self.play_button.setFixedWidth(90)
        self.next=btn("Next  ›",lambda:self.change(1))
        self.time=label("","time")
        for w in (self.prev,self.play_button,self.next,self.time):
            row.addWidget(w)
        row.addStretch()
        self.speed=QComboBox()
        self.rates=[.25,.5,.75,1,1.25,1.5,2]
        self.speed.addItems([f"{r:g}×" for r in self.rates])
        self.speed.setCurrentIndex(3)
        self.speed.currentIndexChanged.connect(self.rate)
        row.addWidget(self.speed)
        row.addWidget(label("Volume","sub"))
        self.volume=QSlider(Qt.Orientation.Horizontal)
        self.volume.setFixedWidth(105)
        self.volume.setRange(0,100)
        self.volume.valueChanged.connect(self.gain)
        self.volume.setValue(85)
        row.addWidget(self.volume)
        self.hotkeys=[]
        for key,fn in [("Space",self.toggle),("F",self.full),("Right",lambda:self.jump(1000)),
                       ("Left",lambda:self.jump(-1000)),("N",lambda:self.change(1)),
                       ("P",lambda:self.change(-1)),("L",self.loop.toggle)]:
            shortcut=QShortcut(key,self)
            shortcut.activated.connect(fn)
            self.hotkeys.append(shortcut)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(30)
        self.list.currentRowChanged.connect(self.load)
        self.list.setCurrentRow(index)

    def full(self):
        if self.isFullScreen():
            self.showNormal()
            self.sidebar.show()
        else:
            self.sidebar.hide()
            self.showFullScreen()

    def error(self,code,detail):
        self.message.setText("Playback failed   ·   "+detail)
        self.message.setToolTip(detail)

    def duration_changed(self,duration):
        if duration>0:
            self.end=duration
            self.seek.setRange(0,duration)

    def rate(self,idx):
        self.player.setPlaybackRate(self.rates[idx])
        if self.cuts:
            self.editor.webcam.setPlaybackRate(self.rates[idx])

    def gain(self,value):
        for output,base in self.levels:
            output.setVolume(base*value/100)

    def include(self,checked):
        if self.cuts:
            item=self.editor.hits.item(self.list.currentRow())
            if item:
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def load(self,index):
        if index<0 or self.closing:
            return
        self.moving=True
        self.pause()
        self.ended=False
        self.number.setText(f"{index+1} / {self.list.count()}")
        self.prev.setEnabled(index>0)
        self.next.setEnabled(index+1<self.list.count())
        if self.cuts:
            self.editor.hits.setCurrentRow(index)
            c=self.editor.active.clips[index]
            self.start=round(c["start"]*1000)
            self.end=round(c["end"]*1000)
            self.seek.setRange(0,round(clip_length(c)*1000))
            with QSignalBlocker(self.keep):
                self.keep.setChecked(c["checked"])
            self.message.setText("9:16 preview   ·   "+self.editor.summary_text(c).strip())
            self.editor.seek(c["start"])
        else:
            p=self.files[index]
            self.end=0
            self.screen_view.frame=QImage()
            self.message.setText(saved_title(p)+"   ·   "+p.name)
            self.message.setToolTip(p.name)
            self.player.setSource(QUrl.fromLocalFile(str(p.resolve())))
        self.rate(self.speed.currentIndex())
        self.moving=False
        self.resume()

    def change(self,step):
        idx=self.list.currentRow()+step
        if 0<=idx<self.list.count():
            self.list.setCurrentRow(idx)

    def jump(self,delta):
        self.scrub(self.elapsed(self.player.position())+delta)

    def elapsed(self,pos):
        return round(1000*elapsed_at(self.editor.current(),pos/1000)) if self.cuts else pos

    def begin_seek(self):
        self.resume_after_seek=self.player.isPlaying()
        self.pause()

    def scrub(self,t):
        self.ended=False
        ms=clamp(t,0,max(0,self.seek.maximum()-35))
        if self.cuts:
            self.editor.seek(source_at(self.editor.current(),ms/1000))
        else:
            self.player.setPosition(ms)

    def finish_seek(self):
        if self.resume_after_seek:
            self.resume()

    def resume(self):
        if self.ended or (self.end and self.player.position()>=self.end-20):
            self.scrub(0)
        self.player.play()
        if self.cuts and self.editor.active.layout.mode=="separate":
            self.editor.webcam.play()

    def pause(self):
        if self.cuts:
            self.editor.pause()
        else:
            self.player.pause()

    def toggle(self):
        if self.player.isPlaying():
            self.pause()
        else:
            self.resume()

    def tick(self):
        if self.closing or self.moving:
            return
        pos=self.player.position()
        if self.cuts:
            c=self.editor.current()
            if self.player.isPlaying() and not self.seek.isSliderDown():
                target=round(skip_to(c,pos/1000)*1000)
                if target>pos:
                    self.editor.seek(target/1000)
                    pos=target
            view=self.screen_view
            view.frame=self.editor.vertical.frame
            view.camera=self.editor.vertical.camera
            view.show_feed=show_feed(c,pos/1000)
            view.update()
        total=self.seek.maximum()
        if total>0 and not self.seek.isSliderDown():
            eof=self.player.mediaStatus()==QMediaPlayer.MediaStatus.EndOfMedia
            if not self.ended and (eof or (self.player.isPlaying() and pos>=self.end)):
                self.ended=True
                self.pause()
                if self.loop.isChecked():
                    self.resume()
                elif self.next_auto.isChecked() and self.next.isEnabled():
                    self.change(1)
                    return
            self.seek.setValue(total if self.ended else clamp(self.elapsed(pos),0,total))
        self.time.setText(clock(self.seek.value())+" / "+clock(total))
        self.play_button.setText("Replay" if self.ended else "Pause" if self.player.isPlaying() else "Play")

    def done(self,code):
        self.closing=True
        self.timer.stop()
        self.pause()
        if self.cuts:
            self.rate(3)
            self.editor.mix_audio()
        else:
            self.player.stop()
            self.player.setSource(QUrl())
        super().done(code)

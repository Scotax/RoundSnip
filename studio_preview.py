"""Native source viewer and the live 9:16 compositor."""
from PySide6.QtCore import Qt, Signal, QRectF, QPointF
from PySide6.QtGui import QPainter, QColor, QPen, QImage, QPainterPath, QFont, QPolygonF
from PySide6.QtWidgets import QWidget, QSizePolicy

from studio_media import clamp, pixels, clip_spans, clip_marks

RED = "#ff6456"
MINT = "#82e9bd"


def fit(rect, width, height):
    scale = min(rect.width()/width, rect.height()/height)
    result = QRectF(0, 0, width*scale, height*scale)
    result.moveCenter(rect.center())
    return result


def rect_for(rect, bounds):
    x, y, w, h = rect
    return QRectF(bounds.x()+x*bounds.width(), bounds.y()+y*bounds.height(),
                  w*bounds.width(), h*bounds.height())


def rounded(p, rect, radius):
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.setClipPath(path)


def mark(p, r, color):
    p.setPen(QPen(QColor(color), 2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(r)
    for point in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
        p.fillRect(QRectF(point.x()-3,point.y()-3,6,6), QColor(color))


class Monitor(QWidget):
    changed = Signal(str, object)

    def __init__(self, portrait=False):
        super().__init__()
        self.portrait = portrait
        self.frame = QImage()
        self.camera = QImage()
        self.meta = self.config = None
        self.tool = "camera"
        self.show_feed = True
        self.anchor = self.selection = self.carry = None
        self.area = QRectF()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(150 if portrait else 320, 260 if portrait else 176)
        self.setCursor(Qt.CursorShape.OpenHandCursor if portrait else Qt.CursorShape.CrossCursor)

    def set_video(self, meta, layout):
        self.meta, self.config = meta, layout
        self.frame, self.camera = QImage(), QImage()
        self.anchor = self.selection = self.carry = None
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        m, cfg = self.meta, self.config
        if not m:
            p.end()
            return
        w, h = m["width"], m["height"]
        area = self.area = fit(QRectF(self.rect()), 1080 if self.portrait else w,
                                1920 if self.portrait else h)
        rounded(p, area, 8)
        p.fillRect(area, QColor("#10131d"))
        if self.frame.isNull():
            p.setPen(QColor("#9c9fae"))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, "Loading frame…")
        elif self.portrait:
            p.translate(area.topLeft())
            p.scale(area.width()/1080, area.height()/1920)
            def source(box):
                return rect_for((box[0]/w, box[1]/h, box[2]/w, box[3]/h), QRectF(self.frame.rect()))
            g = cfg.geometry(m)
            p.drawImage(QRectF(0, g["gy"], 1080, g["gh"]), self.frame, source(g["game"]))
            if cfg.feed_w and self.show_feed:
                x,y,fw,fh = g["inset"]
                p.drawImage(QRectF(x, y+g["gy"], fw,fh), self.frame, source(g["feed"]))
            if g["panel"]:
                pic = self.frame if g["cam"] else self.camera
                fr = source(g["cam"]) if g["cam"] else QRectF(pic.rect())
                if not pic.isNull():
                    dest = fit(QRectF(0, g["cy"], 1080, 608), fr.width(), fr.height())
                    p.drawImage(dest, pic, fr)
        else:
            p.drawImage(area, self.frame)
            if self.selection:
                mark(p, self.selection, RED if self.tool == "feed" else MINT)
            elif self.tool == "feed":
                mark(p, rect_for(cfg.feed, area), RED)
            elif cfg.mode=="embedded" and cfg.camera:
                mark(p, rect_for(cfg.camera, area), MINT)
        p.end()

    def mousePressEvent(self, e):
        if not self.meta or self.frame.isNull() or not self.area.contains(e.position()):
            return
        if self.portrait:
            g = self.config.geometry(self.meta)
            pos = (e.position()-self.area.topLeft())*(1080/self.area.width())
            x,y,w,h = g["inset"]
            if self.config.feed_w and QRectF(x,y+g["gy"],w,h).contains(pos):
                self.carry = (pos, x, y)
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self.anchor = e.position()

    def mouseMoveEvent(self, e):
        if self.carry:
            pos, x, y = self.carry
            delta = (e.position()-self.area.topLeft())*(1080/self.area.width()) - pos
            self.changed.emit("move", (round(x+delta.x()),round(y+delta.y())))
        elif self.anchor is not None:
            self.selection = QRectF(self.anchor,e.position()).normalized().intersected(self.area)
            self.update()

    def mouseReleaseEvent(self, e):
        if self.carry:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self.selection and self.selection.width()>10 and self.selection.height()>8:
            r, a = self.selection, self.area
            self.changed.emit(self.tool, ((r.x()-a.x())/a.width(), (r.y()-a.y())/a.height(),
                                           r.width()/a.width(), r.height()/a.height()))
        self.anchor = self.selection = self.carry = None
        self.update()


class Timeline(QWidget):
    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.duration = self.position = 0
        self.clips, self.active = [], None
        self.levels=[]
        self.setFixedHeight(30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def limits(self):
        return 0, max(.01,self.duration)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#3c404a"))
        p.drawRoundedRect(QRectF(6,13,self.width()-12,4),2,2)
        lo,hi = self.limits()
        def x(t):
            return 6+(self.width()-12)*clamp((t-lo)/(hi-lo),0,1)
        p.fillRect(QRectF(6,13,x(self.position)-6,4),QColor(RED))
        for c in self.clips:
            for start,end in clip_spans(c):
                a, b = x(start), x(end)
                p.fillRect(QRectF(a,10,max(2,b-a),10),QColor("#ff6456" if c is self.active else "#a4514d"))
            for t in clip_marks(c):
                p.fillRect(QRectF(x(t)-1,6,2,17),QColor("#ffbcaf"))
        p.setBrush(QColor("#f9f9fc"))
        p.drawEllipse(QPointF(x(self.position),15),5,5)
        if self.levels:
            pixels=max(1,self.width()-12)
            n=len(self.levels)
            scale=max(1,max(self.levels)**.5)
            for i in range(pixels):
                start=int(i*n/pixels)
                size=max(1,int((i+1)*n/pixels)-start)
                amp=max(1,round(11*max(self.levels[start:start+size])**.5/scale))
                p.fillRect(6+i,39-amp,1,amp*2,QColor(MINT if i+6<=x(self.position) else "#656e86"))
        p.end()

    def mousePressEvent(self,e):
        lo,hi = self.limits()
        self.seek.emit(lo+clamp((e.position().x()-6)/(self.width()-12),0,1)*(hi-lo))

    mouseMoveEvent = mousePressEvent


class Brand(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(34,34)

    def paintEvent(self,e):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(RED))
        p.drawRoundedRect(QRectF(0,0,34,34),10,10)
        p.setBrush(QColor("#171619"))
        for i in [0,8]:
            p.drawPolygon(QPolygonF([QPointF(6+i,25),QPointF(13+i,9),QPointF(19+i,9),QPointF(12+i,25)]))
        p.end()


class Illustration(QWidget):
    """Widescreen source with a crosshair and an overlapping phone frame."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(188,110)
    def paintEvent(self,event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#22242c"))
        p.setPen(QPen(QColor("#535560"),1.5))
        p.translate(10,18)
        p.rotate(-5)
        p.drawRoundedRect(QRectF(0,0,130,77),8,8)
        p.setPen(QPen(QColor("#363841"),1))
        for x in range(14,130,15): p.drawLine(x,5,x,72)
        for y in range(9,76,15): p.drawLine(5,y,125,y)
        p.setPen(QPen(QColor("#858998"),1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(62,38),13,13)
        for i in range(4):
            p.translate(62,38)
            p.rotate(90)
            p.translate(-62,-38)
            p.drawLine(62,18,62,30)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#9397a5"))
        p.drawRoundedRect(QRectF(7,49,29,20),3,3)
        p.resetTransform()
        p.translate(112,7)
        p.rotate(6)
        p.setPen(QPen(QColor(RED),2))
        p.setBrush(QColor("#331f23"))
        p.drawRoundedRect(QRectF(0,0,53,94),8,8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#833b38"))
        p.drawRoundedRect(QRectF(4,4,45,26),4,4)
        p.setBrush(QColor(RED))
        p.drawPolygon(QPolygonF([QPointF(21,51),QPointF(21,71),QPointF(37,61)]))
        p.end()

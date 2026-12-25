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
        self.height_px=1920
        self.punch=self.reaction=self.guides=False
        self.count=0
        self.brand=""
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
                                self.height_px if self.portrait else h)
        rounded(p, area, 8)
        p.fillRect(area, QColor("#10131d"))
        if self.frame.isNull():
            p.setPen(QColor("#9c9fae"))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, "Loading frame…")
        elif self.portrait:
            p.translate(area.topLeft())
            p.scale(area.width()/1080, area.height()/self.height_px)
            def source(box):
                return rect_for((box[0]/w, box[1]/h, box[2]/w, box[3]/h), QRectF(self.frame.rect()))
            g=cfg.geometry(m,self.height_px)
            box=source(g["game"])
            if self.punch:box.adjust(box.width()*.046,box.height()*.046,-box.width()*.046,-box.height()*.046)
            p.drawImage(QRectF(0,g["gy"],1080,g["gh"]),self.frame,box)
            if cfg.feed_w and self.show_feed:
                x,y,fw,fh = g["inset"]
                p.drawImage(QRectF(x, y+g["gy"], fw,fh), self.frame, source(g["feed"]))
            if g["panel"]:
                pic = self.frame if g["cam"] else self.camera
                fr = source(g["cam"]) if g["cam"] else QRectF(pic.rect())
                if not pic.isNull():
                    dest=fit(QRectF(0,g["cy"],1080,g["panel"]),fr.width(),fr.height())
                    if self.reaction:fr.adjust(fr.width()*.095,fr.height()*.095,-fr.width()*.095,-fr.height()*.095)
                    p.drawImage(dest,pic,fr)
            if self.guides:
                p.setPen(QPen(QColor("#ccddec"),4,Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(60,self.height_px*.1,864,self.height_px*.69))
            if self.count or self.brand:
                f=QFont("Arial")
                f.setPixelSize(76)
                p.setFont(f)
                p.setPen(QColor(MINT))
                if self.count:p.drawText(64,int(self.height_px*.67),f"{self.count} K")
                f.setPixelSize(35)
                p.setFont(f)
                p.setPen(QColor("white"))
                p.drawText(64,int(self.height_px*.84),self.brand)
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
            g = self.config.geometry(self.meta,self.height_px)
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
    edge = Signal(str,float)
    handle = None
    focused = False

    def __init__(self):
        super().__init__()
        self.duration = self.position = 0
        self.clips, self.active = [], None
        self.levels=[]
        self.setFixedHeight(30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def limits(self):
        if self.handle:return self.boundary
        if self.focused and self.active:
            return max(0,self.active["start"]-3),min(self.duration,self.active["end"]+3)
        return 0, max(.01,self.duration)

    def mouseDoubleClickEvent(self,e):
        if self.active:
            self.focused=not self.focused
            self.handle=None
            self.update()

    def wheelEvent(self,e):
        self.seek.emit(clamp(self.position+(.1 if e.angleDelta().y()>0 else -.1),0,self.duration))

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
        if self.active:
            for edge in ("start","end"):
                at=x(self.active[edge])
                p.fillRect(QRectF(at-2,3,4,23),QColor(MINT))
        p.setBrush(QColor("#f9f9fc"))
        p.drawEllipse(QPointF(x(self.position),15),5,5)
        if self.levels:
            pixels=max(1,self.width()-12)
            n=len(self.levels)
            left=max(0,min(n-1,int(lo*10)))
            n=max(1,min(n,int(hi*10)+1)-left)
            key=(id(self.levels),left,n,pixels)
            if getattr(self,"wave_key",None)!=key:
                self.wave_key=key
                scale=max(1,max(self.levels)**.5)
                self.peaks=[]
                for i in range(pixels):
                    start=left+int(i*n/pixels)
                    size=max(1,left+int((i+1)*n/pixels)-start)
                    self.peaks.append(max(1,round(11*max(self.levels[start:start+size])**.5/scale)))
            for i,amp in enumerate(self.peaks):
                p.fillRect(6+i,39-amp,1,amp*2,QColor(MINT if i+6<=x(self.position) else "#656e86"))
        p.end()

    def mousePressEvent(self,e):
        lo,hi=self.limits()
        self.boundary=lo,hi
        x=e.position().x()
        if self.active:
            def dist(k):return abs(6+(self.width()-12)*(self.active[k]-lo)/(hi-lo)-x)
            k=min(("start","end"),key=dist)
            if dist(k)<=6:
                self.handle=k
                return
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self,e):
        lo,hi=self.limits()
        value=lo+clamp((e.position().x()-6)/(self.width()-12),0,1)*(hi-lo)
        if self.handle:self.edge.emit(self.handle,value)
        else:self.seek.emit(value)

    def mouseReleaseEvent(self,e):
        self.handle=None
        self.update()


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

class Horizon(QWidget):
    """Original vector artwork for the start panel. Drawn once at panel size."""
    def __init__(self):
        super().__init__()
        self.setMinimumSize(334,165)
        self.setMaximumHeight(210)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
    def paintEvent(self,e):
        from PySide6.QtGui import QLinearGradient,QRadialGradient
        import math,random
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width()/430,self.height()/200)
        mask=QPainterPath()
        mask.addRoundedRect(QRectF(0,0,430,200),13,13)
        p.setClipPath(mask)
        sky=QRadialGradient(248,117,206)
        for t,c in [(0,"#fb8c56"),(.39,"#a5445c"),(.76,"#392440"),(1,"#191b24")]:sky.setColorAt(t,QColor(c))
        p.fillRect(QRectF(0,0,430,200),sky)
        rng=random.Random(61)
        p.setPen(Qt.NoPen)
        for i in range(74):
            x,y=rng.randrange(42,430),rng.randrange(105)
            p.setBrush(QColor(255,232,205,rng.randint(30,190)))
            p.drawEllipse(QPointF(x,y),.85,.85)
        sun=QLinearGradient(0,33,0,132)
        sun.setColorAt(0,QColor("#ffe5a0"))
        sun.setColorAt(1,QColor("#ff654d"))
        p.setBrush(sun)
        p.drawEllipse(QPointF(249,90),55,55)
        for y in range(87,147,9):p.fillRect(QRectF(187,y,123,(y-80)*.115),sky)
        for i,color in enumerate(["#8c3754","#512848","#2d2039","#171a26"]):
            ridge=QPainterPath()
            ridge.moveTo(0,187)
            for x in range(0,450,7):
                y=106+i*13-abs(x-235)*.16+12*math.sin(x*.043+i*2)+5*math.cos(x*.12+i)+rng.uniform(-5,5)
                ridge.lineTo(x,y)
            ridge.lineTo(440,205)
            ridge.lineTo(0,205)
            p.fillPath(ridge,QColor(color))
        for x in range(29,435,7):
            h=rng.randint(2,13)*(1+1.5*abs(math.sin(x*.042)))
            p.setPen(QPen(QColor("#ff907e" if 174<x<329 else "#55425b"),2))
            p.drawLine(QPointF(x,171-h/2),QPointF(x,171+h/2))
        p.setPen(QPen(QColor("#ffddcc"),1.4))
        p.setBrush(Qt.NoBrush)
        for x,dx in [(174,1),(329,-1)]:
            p.drawLine(x,22,x,185)
            p.drawLine(x,22,x+dx*14,22)
            p.drawLine(x,185,x+dx*14,185)
        fade=QLinearGradient(0,0,167,0)
        fade.setColorAt(0,QColor("#191b24"))
        fade.setColorAt(1,QColor(25,27,36,0))
        p.fillRect(QRectF(0,0,170,200),fade)
        p.end()

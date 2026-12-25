"""Queue a small scan copy and fetch only verified high-quality sections."""
from pathlib import Path
from copy import deepcopy
import time,math,hashlib
import cv2,numpy as np
import link_import as links,studio_media as media
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QListWidget,QListWidgetItem,QLabel,QMessageBox
from intake import button

def enabled(opts):
    return bool(opts.get("sections9") and not opts.get("window","").strip() and opts.get("quality","1080p")!="480p")
def scheduled(opts,hour=None):
    opts=dict(opts)
    hour=time.localtime().tm_hour if hour is None else hour
    if opts.get("day_limit","Inherit")!="Inherit" and 7<=hour<23:opts["bandwidth"]=opts["day_limit"]
    return opts
def spans(clips,length):
    result=[]
    for i,c in sorted(enumerate(clips),key=lambda t:t[1]["start"]):
        a,b=max(0,math.floor(c["start"]-2)),min(math.ceil(length),math.ceil(c["end"]+2))
        if b<=a or b>604800:raise ValueError("Invalid section length.")
        if result and a<=result[-1][1]+2:
            result[-1][1]=max(result[-1][1],b)
            result[-1][2].append(i)
        else:result.append([a,b,[i]])
    return result
def shifted(c,start):
    out=deepcopy(c)
    for field in ("start","end","peak","reaction_end"):
        if field in out:out[field]-=start
    out["marks"]=[t-start for t in c.get("marks",[])]
    out["cuts"]=[(a-start,b-start) for a,b in c.get("cuts",[])]
    return out
def thumbnail(path,t):
    jpg=media.snapshot(path,max(0,t),192)
    frame=cv2.imdecode(np.frombuffer(jpg,dtype=np.uint8),cv2.IMREAD_GRAYSCALE)
    if frame is None:raise ValueError("Could not compare the source frames.")
    return cv2.resize(frame,(80,45),interpolation=cv2.INTER_AREA)
def compare(a,b):
    if min(a.std(),b.std())<6:return False
    return cv2.mean(cv2.absdiff(a,b))[0]<16 and cv2.matchTemplate(a,b,cv2.TM_CCOEFF_NORMED)[0,0]>.82
def acquire(job,r,emit,stop):
    sources={}
    for a,b,ids in spans(r.clips,r.meta["duration"]):
        if stop.is_set():raise media.Cancelled()
        emit("status",f"Fetching selected section   ·   {a} – {b} s")
        opts=scheduled(dict(job["options"],window=f"{a}-{b}"))
        file=links.import_link(job["url"],emit,stop,options=opts).path
        meta=media.probe(file)
        ratio=lambda x:x["width"]/x["height"]
        if abs(ratio(meta)/ratio(r.meta)-1)>.03 or abs(meta["duration"]-(b-a))>1.25 or (r.meta["audio"] and not meta["audio"]):
            raise ValueError("The provider returned a mismatched section. Disable selective download and queue the full source.")
        for i in ids:
            c=r.clips[i]
            shift=shifted(c,a)
            if shift["end"]>meta["duration"]+.08:raise ValueError("The provider trimmed this section too soon.")
            shift["end"]=min(meta["duration"],shift["end"])
            matches=0
            for f in (.25,.5,.75):
                if stop.is_set():raise media.Cancelled()
                timecode=c["start"]+(c["end"]-c["start"])*f
                matches+=int(compare(thumbnail(r.path,timecode),thumbnail(file,timecode-a)))
            if matches<2:raise ValueError("The downloaded frames do not match the preview. Queue a full download for this link.")
            sources[i]=(file,meta,shift)
    return sources

def preview(s,j):
    key=j["id"]
    if key not in s.ready:
        j.update(state="Waiting")
        s.start()
        return
    r=s.ready[key]
    d=QDialog(s)
    d.setWindowTitle("Choose high-quality sections")
    d.resize(745,570)
    box=QVBoxLayout(d)
    box.addWidget(QLabel("Choose clips before downloading the final sections. Providers can still transfer extra data."))
    parts=QHBoxLayout()
    box.addLayout(parts,1)
    listing=QListWidget()
    parts.addWidget(listing,1)
    image=QLabel()
    image.setFixedSize(320,210)
    image.setAlignment(Qt.AlignCenter)
    parts.addWidget(image)
    for c in r.clips:
        item=QListWidgetItem(f"{c['start']:.1f} – {c['end']:.1f} s   ·   {c.get('event') or 'Highlight'}   ·   {c.get('score','–')}")
        item.setCheckState(Qt.Checked)
        listing.addItem(item)
    status=QLabel()
    box.addWidget(status)
    accept=button("Download selected and render",d.accept,"red")
    box.addWidget(accept)
    def chosen():return [c for i,c in enumerate(r.clips) if listing.item(i).checkState()==Qt.Checked]
    def count(*_):
        keep=chosen()
        secs=sum(b-a for a,b,_ in spans(keep,r.meta["duration"]))
        status.setText(f"{len(keep)} clips   ·   {secs} s requested from {r.meta['duration']:.0f} s at up to {j['options']['quality']}")
        accept.setEnabled(bool(keep))
    listing.itemChanged.connect(count)
    count()
    running=[None]
    def show():
        if running[0] or listing.currentRow()<0:return
        i=listing.currentRow()
        c=r.clips[i]
        task=running[0]=s.task_cls(lambda emit,stop:media.snapshot(r.path,c.get("peak",c["start"]),320))
        def done():
            running[0]=None
            if task.result and i==listing.currentRow():
                pix=QPixmap()
                pix.loadFromData(task.result)
                image.setPixmap(pix.scaled(image.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
            task.deleteLater()
            if d.isVisible() and listing.currentRow()!=i:show()
        task.finished.connect(done,Qt.QueuedConnection)
        task.start()
    listing.currentRowChanged.connect(lambda *_:show())
    listing.setCurrentRow(0)
    accepted=d.exec()
    if running[0]:running[0].wait()
    if accepted and j["state"]=="Review HD" and chosen():
        r.clips=chosen()
        j.update(state="Ready",summary=f"{len(r.clips)} approved")
        s.save()
        s.start()
    d.deleteLater()

def estimate(s):
    j=s.selected()
    if not j or not j.get("url") or j.get("playlist") or j.get("path"):
        return s.bottom.setText("Choose an individual pending link.")
    if getattr(s,"size_task",None):return
    def run(emit,stop):
        data=links.identify(links.parse_link(j["url"]),stop)
        duration=float(data.get("duration") or 0)
        bitrate={"480p":1.2,"720p":2.5,"1080p":5,"1440p":10,"2160p":22}.get(j["options"].get("quality"),5)
        window=links.section(j["options"].get("window",""))
        if window:duration=min(duration or window[1]-window[0],window[1]-window[0])
        if not duration:return "Provider did not return a duration."
        proxy=f"   ·   scan copy ~{duration*1.2/8:.0f} MB" if enabled(j["options"]) else ""
        return f"Estimate at {bitrate:g} Mbps   ·   {duration/60:.1f} min   ·   ~{duration*bitrate/8:.0f} MB{proxy}"
    task=s.size_task=s.task_cls(run)
    def done():
        s.bottom.setText(task.problem or task.result or "Stopped")
        s.size_task=None
        task.deleteLater()
    task.finished.connect(done,Qt.QueuedConnection)
    task.start()
    s.bottom.setText("Reading provider duration…")

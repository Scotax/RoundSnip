"""Optional Creator Studio. No channel calls without a user action."""
import re,json,time,hashlib,os,uuid
from pathlib import Path
from datetime import date,datetime,timedelta
from urllib.parse import urlencode
import numpy as np,cv2
from PySide6.QtCore import Qt,QDate,QTimer
from PySide6.QtGui import QIcon,QPixmap
from PySide6.QtWidgets import (QWidget,QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QLineEdit,
    QCalendarWidget,QListWidget,QCheckBox,QMessageBox,QPushButton,QFormLayout,QPlainTextEdit)
import youtube_api as api,studio_media as media,signals_hud as hud
from intake import button
READ="https://www.googleapis.com/auth/yt-analytics.readonly"
WRITE="https://www.googleapis.com/auth/youtube.force-ssl"
REPORTS="https://youtubeanalytics.googleapis.com/v2/reports"
YOUTUBE="https://youtube.googleapis.com/youtube/v3/"
def request(token,url,params,payload=None):
    body=json.dumps(payload).encode() if payload is not None else None
    code,headers,data=api.call("POST" if body else "GET",url+"?"+urlencode(params),body,
                             {"Authorization":"Bearer "+token,"Content-Type":"application/json"})
    api.check(code,headers,data)
    return data

def insert(token,playlist,video):
    if not re.fullmatch(r"[\w-]{5,100}",playlist,re.ASCII):raise ValueError("Invalid playlist ID.")
    if request(token,YOUTUBE+"playlistItems",dict(part="id",playlistId=playlist,videoId=video,maxResults=1)).get("items"):return
    request(token,YOUTUBE+"playlistItems",dict(part="snippet"),dict(snippet=dict(playlistId=playlist,resourceId=dict(kind="youtube#video",videoId=video))))

def playlists(token,stop):
    params=dict(part="snippet",mine="true",maxResults=50,fields="nextPageToken,items(id,snippet(title))")
    rows=[]
    for _ in range(20):
        if stop.is_set():raise media.Cancelled()
        data=request(token,YOUTUBE+"playlists",params)
        rows.extend((item["id"],item["snippet"]["title"]) for item in data.get("items",[]))
        if not data.get("nextPageToken"):break
        params["pageToken"]=data["nextPageToken"]
    return rows

def reports(token,jobs):
    end=date.today()-timedelta(days=1)
    params=dict(ids="channel==MINE",startDate=(end-timedelta(days=27)).isoformat(),endDate=end.isoformat(),
                metrics="views,likes,comments,averageViewPercentage",dimensions="video",sort="-views",maxResults=100)
    data=request(token,REPORTS,params)
    names=[col["name"] for col in data.get("columnHeaders",[])]
    stats=[dict(zip(names,row)) for row in data.get("rows",[])]
    known={j["video"]:j for j in jobs if j.get("video") and j.get("state")!="Duplicate"}
    lines=[]
    groups={}
    hours={}
    for row in stats:
        j=known.get(row.get("video"),{})
        lines.append(f"{j.get('title',row.get('video',''))[:55]}   ·   {row.get('views',0)} views    {row.get('likes',0)} likes    {row.get('comments',0)} comments    {row.get('averageViewPercentage',0):.1f}% viewed")
        if j.get("game"):groups.setdefault((j["game"],j.get("event","Highlight")),[]).append(row.get("averageViewPercentage",0))
        if j.get("privacy")=="public" and j.get("completed"):
            at=datetime.fromtimestamp(j.get("publish") or j["completed"])
            if at.date()<=end:hours.setdefault(at.hour,[]).append(row.get("views",0))
    ranked=[(sum(v)/len(v),k) for k,v in hours.items() if len(v)>=3]
    if ranked:
        mean,hour=max(ranked)
        lines.insert(0,f"Try {hour:02d}:00 local time · {mean:.0f} average views among tracked public posts at that hour")
    else:lines.insert(0,"Time suggestions need at least three tracked public uploads in the same local hour.")
    for (game,event),v in groups.items():
        if len(v)>=2:lines.insert(1,f"{game}  /  {event}    ·    {np.mean(v):.1f}% viewed across {len(v)} videos")
    return lines

def signature(path,info,stop):
    frames=[]
    for f in (.18,.38,.58,.78):
        if stop.is_set():raise media.Cancelled()
        rgb=cv2.imdecode(np.frombuffer(media.snapshot(path,max(0,info["duration"]*f-.01),180),np.uint8),cv2.IMREAD_GRAYSCALE)
        if rgb is None:raise ValueError("Cannot read sampled frames.")
        h,w=rgb.shape
        crop=rgb[h//7:h-h//7,w//9:w-w//9]
        small=cv2.resize(crop,(13,9),interpolation=cv2.INTER_AREA)
        frames.append(np.packbits(small[:,1:]>small[:,:-1]).tobytes().hex() if np.std(crop)>=10 else "")
    return frames

def similar(a,b):
    if not a or not b:return False
    return sum(bool(x and y) and (int(x,16)^int(y,16)).bit_count()<=12 for x,y in zip(a,b))>=3

def guard(job,folder,info,stop):
    import studio8
    path=Path(job["path"])
    if job.get("hold") and job.get("flags"):return job["flags"],[]
    check=studio8.inspect_media(path,stop)
    if job.get("hold") and "No issues" not in check:return check,[]
    sig=signature(path,info,stop)
    if job.get("hold"):
        for receipt in folder.glob("*.receipt"):
            if stop.is_set():raise media.Cancelled()
            try:state=api.read(receipt,{})
            except (ValueError,OSError,RuntimeError):continue
            if state.get("channel")==job["channel"] and state.get("video") and state.get("id")!=job["id"] and similar(sig,state.get("visual")):
                return "Possible edited duplicate. Check your existing YouTube videos first.",sig
    return "",sig

def local_copy(prompt,model,port):
    import http.client
    conn=http.client.HTTPConnection("127.0.0.1",int(port),timeout=18)
    try:
        body=json.dumps({"model":model,"messages":[{"role":"system","content":"Return JSON with title and description only. Write a concise gaming title up to 90 characters and description with relevant hashtags. Only use facts supplied."},{"role":"user","content":prompt[:900]}],"temperature":.25,"max_tokens":300,"stream":False})
        conn.request("POST","/v1/chat/completions",body,{"Content-Type":"application/json"})
        data=json.loads(conn.getresponse().read(65536))
        raw=data["choices"][0]["message"]["content"]
        result=json.loads(raw[raw.index("{"):raw.rindex("}")+1])
        if not all(isinstance(result[k],str) and result[k].strip() for k in ("title","description")):raise ValueError("No text returned.")
        return result["title"][:100],result["description"][:1200]
    finally:conn.close()

def task(panel,work,finish):
    p=panel.p
    if p.task:return panel.report("Wait for the current request or upload to finish.")
    t=p.task=p.w.studio.task_cls(work)
    def done():
        p.task=None
        try:
            if t.problem or t.cancel.is_set():panel.report(t.problem or "Stopped")
            else:finish(t.result)
        finally:t.deleteLater()
    t.finished.connect(done,Qt.QueuedConnection)
    panel.report("Working…")
    t.start()

def fetch(panel,mode):
    key=panel.channel()
    if not key:return
    account=dict(panel.p.channels[key])
    scope=WRITE if mode=="playlists" else READ
    if scope not in account.get("scopes","").split():return panel.report("Enable the optional access below, then reconnect the channel.")
    jobs=[dict(j) for j in panel.p.jobs if j["channel"]==key]
    def run(emit,stop):
        token=api.refresh(account)
        if stop.is_set():raise media.Cancelled()
        return playlists(token,stop) if mode=="playlists" else reports(token,jobs)
    def done(rows):
        if panel.accounts.currentData()!=key:return panel.report("Channel changed. Reload the data.")
        if mode=="playlists":
            panel.playlist.clear()
            panel.playlist.addItem("No playlist","")
            for ident,title in rows:panel.playlist.addItem(title,ident)
            panel.report("Choose a playlist, then enable After export or review a draft.")
        else:
            panel.performance.clear()
            panel.performance.addItems(rows)
            panel.report("Last 28 complete days · top 100 videos. Time suggestions are descriptive only.")
    task(panel,run,done)

def calendar(panel):
    channel=panel.accounts.currentData()
    panel.dates.clear()
    day=panel.cal.selectedDate().toPython()
    for j in panel.p.jobs:
        if j.get("channel")!=channel:continue
        stamp=j.get("publish") or j.get("completed")
        if not stamp:continue
        local=datetime.fromtimestamp(stamp)
        if local.date()==day:panel.dates.addItem(local.strftime("%H:%M")+"   "+j["title"]+"   ·   "+j["state"])
    if not panel.dates.count():panel.dates.addItem("No scheduled releases or recorded uploads for this day.")

def studio(panel,page,note):
    layout=page("Creator Studio")
    layout.addWidget(note("Optional access · select permissions before connecting a channel. Enable YouTube Analytics API in your Google project to use reports. These reports stay in memory."))
    row=QHBoxLayout()
    layout.addLayout(row)
    panel.read9=QCheckBox("Read YouTube Analytics")
    panel.write9=QCheckBox("Manage playlists · broader YouTube permission")
    row.addWidget(panel.read9)
    row.addWidget(panel.write9)
    layout.addWidget(note("Playlists and branding","title"))
    row=QHBoxLayout()
    layout.addLayout(row)
    panel.playlist=QComboBox()
    panel.playlist.addItem("No playlist","")
    row.addWidget(panel.playlist,1)
    row.addWidget(button("Load playlists",lambda:fetch(panel,"playlists")))
    panel.hold=QCheckBox("Hold risky uploads for review")
    panel.hold.setChecked(True)
    row.addWidget(panel.hold)
    row=QHBoxLayout()
    layout.addLayout(row)
    panel.brand9=QLineEdit()
    panel.brand9.setMaxLength(32)
    panel.brand9.setPlaceholderText("Channel title suffix · supports {game}")
    row.addWidget(panel.brand9,1)
    row.addWidget(button("Save channel defaults",lambda:defaults(panel,True),"outline"))
    row.addWidget(button("Load defaults",lambda:defaults(panel,False)))
    layout.addWidget(note("Saved defaults include title, description, branding and output type. They never enable uploads. Use {game} in a template for game-specific branding."))
    layout.addWidget(note("Performance   /   28 days","title"))
    panel.performance=QListWidget()
    layout.addWidget(panel.performance,1)
    layout.addWidget(button("Read channel performance",lambda:fetch(panel,"reports"),"outline"))
    board=page("Calendar")
    panel.cal=QCalendarWidget()
    panel.cal.setGridVisible(True)
    board.addWidget(panel.cal,2)
    board.addWidget(note("Local time · review a draft in Uploads to schedule a public release. This calendar reflects the local outbox."))
    panel.dates=QListWidget()
    board.addWidget(panel.dates,1)
    panel.cal.selectionChanged.connect(lambda:calendar(panel))
    panel.tabs.currentChanged.connect(lambda i:calendar(panel) if i==4 else None)
    def reset(*_):
        panel.playlist.clear()
        panel.playlist.addItem("No playlist","")
        panel.performance.clear()
        panel.brand9.clear()
        calendar(panel)
    panel.accounts.currentIndexChanged.connect(reset)

def defaults(panel,write):
    key=panel.channel()
    if not key:return
    account=panel.p.channels[key]
    if write:
        account["templates"]=dict(title=panel.title.text(),description=panel.description.toPlainText(),brand=panel.brand9.text(),kind=panel.types.currentText())
        try:api.write(panel.p.account_file,panel.p.channels)
        except (OSError,RuntimeError):return panel.report("Could not save channel defaults.")
        panel.report("Saved channel defaults for this Windows account.")
    else:
        values=account.get("templates")
        if not values:return panel.report("Save a set of channel defaults first.")
        panel.title.setText(values["title"])
        panel.description.setPlainText(values["description"])
        panel.brand9.setText(values["brand"])
        panel.types.setCurrentText(values["kind"])
        panel.report("Defaults loaded. Review After export before enabling.")

def suggestions(panel,d,entry,title,desc,cover,status,form):
    row=QHBoxLayout()
    from shiboken6 import isValid
    def ai():
        s=panel.p.w.studio
        model=s.fields["local_model"].text().strip()
        port=s.fields["model_port"].currentText()
        text=title.text()+"\n"+desc.toPlainText()
        if not model:return status.setText("Configure a local model in Studio first.")
        if QMessageBox.question(d,"Local model","Send the displayed title and description to your loopback model for a draft?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        def done(result):
            if not isValid(d) or not d.isVisible():return
            title.setText(result[0])
            desc.setPlainText(result[1])
            status.setText("Review the suggested title, description and hashtags.")
        task(panel,lambda *_:local_copy(text,model,port),done)
    def covers():
        def images(emit,stop):
            path=Path(entry["path"])
            length=media.probe(path)["duration"]
            frames=[]
            for suffix,frac in zip((".cover.jpg",".cover2.jpg",".cover3.jpg"),(.2,.5,.8)):
                if stop.is_set():raise media.Cancelled()
                existing=path.with_suffix(suffix)
                if existing.is_file() and 0<existing.stat().st_size<6_000_000:
                    frames.append(existing.read_bytes())
                else:frames.append(media.snapshot(path,frac*length,960))
            return frames
        def done(frames):
            if not isValid(d) or not d.isVisible():return
            pick=QDialog(d)
            pick.setWindowTitle("Choose a frame")
            layout=QHBoxLayout(pick)
            for i,frame in enumerate(frames):
                pix=QPixmap()
                pix.loadFromData(frame)
                q=button("",lambda j=i:pick.done(j+1))
                q.setIcon(QIcon(pix))
                q.setIconSize(pix.scaled(210,175,Qt.KeepAspectRatio).size())
                layout.addWidget(q)
            value=pick.exec()
            if value:
                path=Path(entry["path"])
                dest=path.with_name(path.stem+"_thumb_"+uuid.uuid4().hex[:6]+".jpg")
                try:
                    pix=QPixmap()
                    pix.loadFromData(frames[value-1])
                    if not pix.save(str(dest),"JPG",95):raise OSError("Cannot write the thumbnail.")
                    cover.setText(str(dest))
                except OSError as e:status.setText(str(e))
            pick.deleteLater()
        task(panel,images,done)
    row.addWidget(button("Suggest with local AI",ai,"small"))
    row.addWidget(button("Compare thumbnails",covers,"small"))
    form.addRow(row)

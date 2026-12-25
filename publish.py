"""Separate, opt-in YouTube outbox. No upload permission lives in a project file."""
import time,uuid,hashlib,re,os
from pathlib import Path
from datetime import date,datetime
from PySide6.QtCore import Qt,QTimer,QUrl,QDateTime,QLockFile
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog,QLabel,QVBoxLayout,QHBoxLayout,QFormLayout,QLineEdit,QComboBox,
    QSpinBox,QPlainTextEdit,QCheckBox,QListWidget,QMessageBox,QDateTimeEdit,QFileDialog,QTabWidget,QWidget)
import youtube_api as api
import creator9
import cloud12
import clipper,finishing,studio_media as media
from intake import button

def copy_settings(channel):
    import copy
    opts=channel.get("upload12",{})
    return copy.deepcopy({k:opts[k] for k in ("routes12","mb12","notify12") if k in opts})

def stamp(path):
    stat=path.stat()
    return [stat.st_size,stat.st_mtime_ns]

def valid_cover(path):
    return path.is_file() and path.suffix.lower() in (".jpg",".jpeg",".png")

def draft(path,clip,channel,rule=None):
    path=Path(path).resolve()
    rule=rule or {}
    clip=clip or {}
    event,game=finishing.copy_for({"marks":[],**clip},clip.get("game",""))
    title=f"{event} | {game}" if clip else path.stem
    tags="#"+re.sub(r"\W+","",game)+" #Gaming"
    desc=f"{game} highlights · {event}\n\n{tags}" if clip else ""
    import topics10
    data=clip.get("_copy10") or (topics10.read(path) if not rule else {})
    if data:
        title,desc,game,event=(data[k] for k in ("title","description","game","event"))
    topic=data.get("topic",game+" • "+event)
    cover=path.with_suffix(".cover.jpg")
    if not valid_cover(cover):cover=path.with_suffix(".jpg")
    values=dict(title=title,description=desc,game=game,event=event,topic=topic)
    def expand(key):
        return re.sub(r"\{(title|description|game|event|topic)\}",lambda m:values[m[1]],rule.get(key,"{"+key+"}"))
    title,desc=expand("title"),expand("description")
    if rule.get("brand"):title=(title+"  |  "+rule["brand"].replace("{game}",game))[:100]
    if rule.get("mode")=="Private review":privacy="private"
    else:privacy=rule.get("privacy","private")
    flags=""
    if clip.get("excluded") or clip.get("duplicate") or clip.get("uncertain9") or ((clip.get("recovered12") or clip.get("hold13")) and not clip.get("reviewed")) or (clip.get("detection") is not None and clip["detection"]<45):
        flags="Low evidence, excluded icon or possible repeat. Check the cut before sharing."
    if clip.get("delivery_warning"):flags=clip["delivery_warning"]
    return dict(id=uuid.uuid4().hex,path=str(path),stamp=stamp(path),score=clip.get("score"),channel=channel,
        notify12=bool(rule.get("notify12",False)),mb12=rule.get("mb12","Unlimited"),
        topic=topic,tags=data.get("tags",[]),alternatives=data.get("alternatives",[])+data.get("more12",[]),
        flags=flags,hold=rule.get("hold",False),automatic=bool(rule),game=game,event=event,
        playlist=rule.get("playlist",""),playlist_name=rule.get("playlist_name",""),
        state="Draft",privacy=privacy,title=title,description=desc,publish=0,
        audience=rule.get("audience","Unspecified"),synthetic=bool(rule.get("synthetic")),attempt=0,
        cover=str(cover) if rule.get("cover",True) and valid_cover(cover) else "",detail="",percent=0)

def due_time(jobs,channel,limit,minutes,now):
    prior=[j["completed"] for j in jobs if j["channel"]==channel and j.get("completed")]
    day=datetime.fromtimestamp(now).date()
    if sum(datetime.fromtimestamp(t).date()==day for t in prior)>=limit:
        from datetime import timedelta
        return datetime.combine(day+timedelta(days=1),datetime.min.time()).timestamp()
    return max(prior,default=0)+60*minutes

def hash_file(path,stop):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            if stop.is_set():raise media.Cancelled()
            h.update(block)
    return h.hexdigest()

def send(job,account,folder,emit,stop,service=api):
    path=Path(job["path"])
    if stamp(path)!=job["stamp"]:raise ValueError("File changed since approval. Remove the job and add it again.")
    emit("status","Checking media and duplicates…")
    info=media.probe(path)
    if info["duration"]<.1:raise ValueError("Export too short to upload.")
    if job.get("cover") and (not valid_cover(Path(job["cover"])) or stamp(Path(job["cover"]))!=job.get("cover_stamp")):
        raise ValueError("Thumbnail changed. Review the upload again.")
    digest=hash_file(path,stop)
    key=hashlib.sha256((job["channel"]+digest).encode()).hexdigest()
    lock=QLockFile(str(folder/(key+".lock")))
    if not lock.tryLock(1):raise api.Retry("Another instance is uploading this file.")
    try:
        dest=folder/(key+".receipt")
        state=api.read(dest,{})
        if state.get("video") and state.get("id")!=job["id"]:
            return {"state":"Duplicate","video":state["video"],"detail":"Already uploaded to this channel."}
        if state.get("session") and state.get("id")!=job["id"]:
            raise ValueError("This file has an unfinished session. Resume the original upload or check YouTube Studio.")
        import creator13
        if state.get("session") and state.get("approval13") and state["approval13"]!=creator13.approval(job):
            raise ValueError("The approved channel, visibility or post changed. Check the interrupted session in YouTube Studio.")
        state.update(id=job["id"],channel=job["channel"],approval13=creator13.approval(job))
        def save(value):api.write(dest,value)
        if state.get("session") and job.get("publish") and job["publish"]<time.time()+60:
            raise ValueError("Scheduled release is overdue. Check YouTube Studio before resuming.")
        if not state.get("video") and not state.get("session"):
            api.metadata(job)
            if job.get("automatic"):
                problems=creator13.warnings(job)
                if problems and (job.get("hold") or any("path" in x or "Email" in x or "template" in x for x in problems)):
                    return dict(state="Draft",detail="Review needed · "+problems[0],flags=" · ".join(problems))
            if job.get("automatic"):
                emit("status","Preflight · checking video, audio and repeats…")
                warning,visual=creator9.guard(job,folder,info,stop)
                if warning:return {"state":"Draft","detail":"Review needed · "+warning,"flags":warning}
                state["visual"]=visual
        if stop.is_set():raise media.Cancelled()
        if stamp(path)!=job["stamp"]:raise ValueError("Export changed during review. Add the file again.")
        token=service.refresh(account)
        if stop.is_set():raise media.Cancelled()
        if not state.get("video"):
            emit("status","Uploading to YouTube…")
            service.transfer(path,job,token,state,save,emit,stop)
        video=state["video"]
        __import__("library12").upload_log(path)
        complete=dict(video=video,completed=state["completed"],percent=100,state="Uploaded",detail="Uploaded · YouTube may still be processing.")
        if job.get("cover") and not state.get("cover_done"):
            try:
                service.set_cover(Path(job["cover"]),video,token)
                state["cover_done"]=True
                save(state)
            except (RuntimeError,ValueError,OSError) as exc:
                complete.update(state="Cover pending",detail="Video uploaded. Retry thumbnail after processing. "+str(exc)[:130])
        if job.get("playlist") and not state.get("listed"):
            try:
                creator9.insert(token,job["playlist"],video)
                state["listed"]=True
                save(state)
            except (ValueError,RuntimeError,OSError) as exc:
                complete.update(state="Playlist pending",detail="Video uploaded. Retry remaining playlist or cover steps. "+str(exc)[:115])
        return complete
    finally:lock.unlock()

class Publisher:
    def __init__(self,w):
        self.w=w
        self.folder=clipper.RUNTIME/"youtube"
        self.file=self.folder/"outbox.bin"
        self.account_file=self.folder/"channels.bin"
        self.task=None
        self.current=None
        self.rule=None
        self.ui=None
        self.running=False
        self.message="Uploads are off. No connection is made until you choose Connect."
        self.limit,self.minutes=5,0
        self.jobs=[]
        self.channels={}
        self.timer=QTimer(w)
        self.timer.timeout.connect(self.pump)
        self.timer.setInterval(1500)
        self.lock=None
        self.opened=False
    def load(self):
        if self.opened:return True
        try:
            self.folder.mkdir(parents=True,exist_ok=True)
            self.lock=QLockFile(str(self.folder/"manager.lock"))
            if not self.lock.tryLock(1):raise ValueError("The YouTube panel is already in use in another app window.")
            self.channels=api.read(self.account_file,{})
            self.jobs=api.read(self.file,[])
            for job in self.jobs:
                if job["state"] in ("Waiting","Uploading","Retrying"):job.update(state="Paused",detail="Resume explicitly after restart.")
            self.opened=True
            return True
        except (ValueError,RuntimeError,OSError,KeyError,TypeError) as exc:
            if self.lock and self.lock.isLocked():self.lock.unlock()
            self.w.note(str(exc))
            return False
    def persist(self):
        try:api.write(self.file,self.jobs)
        except Exception:
            self.running=False
            self.rule=None
            self.message="Upload queue could not be saved. Check disk space."
            self.update()
            return False
        self.update()
        return True
    def update(self):
        if self.ui:self.ui.refresh()
        b=getattr(self.w,"youtube_btn",None)
        if b:
            b.setText("YouTube  •" if self.rule or self.task else "YouTube")
            b.setToolTip(self.message)
    def show(self):
        if not self.load():return
        if not self.ui:self.ui=Panel(self)
        self.ui.refresh()
        self.ui.show()
        self.ui.raise_()
        self.ui.activateWindow()
    def stop(self):
        self.rule=None
        self.running=False
        self.timer.stop()
        for job in self.jobs:
            if job["state"] in ("Waiting","Retrying"):job.update(state="Paused",detail="Resume to continue.")
        if self.task:self.task.cancel.set()
        self.message="Paused. No new exports will be added automatically."
        self.update()
    def close(self):
        self.stop()
        if self.task:return False
        if self.lock and self.lock.isLocked():self.lock.unlock()
        return True
    def account(self,cfg=None,remove=None):
        if self.task:return
        if self.rule:self.stop()
        if remove:
            self.stop()
            data=self.channels[remove]
            def run(emit,stop):api.revoke(data)
        else:
            def run(emit,stop):return api.connect(cfg,emit,stop)
        task=self.task=self.w.studio.task_cls(run)
        self.message="Revoking access…" if remove else "Complete Google sign-in in your browser."
        def out(kind,value):
            if kind=="authorize" and not task.cancel.is_set():QDesktopServices.openUrl(QUrl(value))
        def done():
            self.task=None
            try:
                if remove:
                    self.channels.pop(remove,None)
                    self.jobs[:]=[j for j in self.jobs if j["channel"]!=remove]
                    for file in self.folder.glob("*.receipt"):
                        if api.read(file,{}).get("channel")==remove:file.unlink(missing_ok=True)
                    self.persist()
                    self.message="Local channel and history removed." if not task.problem else "Local data cleared. Revoke access in your Google Account settings too."
                elif task.problem or not task.result:
                    self.message=task.problem or "Sign-in stopped."
                else:
                    result=task.result
                    self.channels[result["channel"]]=result
                    self.message="Connected · "+result["title"]
                api.write(self.account_file,self.channels)
                if self.ui:self.ui.reload_accounts(task.result.get("channel") if task.result else None)
            except (ValueError,OSError,RuntimeError):self.message="Unable to update the Windows user vault."
            self.update()
            task.deleteLater()
        task.update.connect(out,Qt.QueuedConnection)
        task.finished.connect(done,Qt.QueuedConnection)
        task.start()
        self.update()
    def exported(self,path,clip=None,kind="Clip"):
        rule=self.rule
        if not rule or rule["type"] not in ("Clips and montages",kind):return
        clip=clip or {}
        if rule["score"] and (clip.get("score") or 0)<rule["score"]:return
        try:
            j=draft(path,clip,rule["channel"],cloud12.route(rule,clip,kind))
            if rule.get("first10"):
                j["publish"]=__import__("autopilot").next_release(rule,self.jobs,time.time())
            if kind=="Montage":j["title"]=j["title"].replace("Match highlight","Montage")
            if any(old["path"]==j["path"] and old["stamp"]==j["stamp"] and old["channel"]==j["channel"] for old in self.jobs):return
            self.jobs.append(j)
            self.start_job(j)
        except (ValueError,OSError,RuntimeError) as exc:
            self.message="Export saved. Check YouTube settings · "+str(exc)[:160]
            self.update()
    def start_job(self,j):
        if j["channel"] not in self.channels:raise ValueError("Reconnect this channel.")
        if j["state"]=="Draft":
            api.metadata(j)
            if j["cover"]:j["cover_stamp"]=stamp(Path(j["cover"]))
        j.update(state="Waiting",attempt=0,after=0,detail="Approved")
        self.running=True
        if self.persist():
            self.timer.start()
            self.pump()
    def pump(self):
        if not self.running or self.task:return
        if self.w.studio.preview_speed()=="Performance" and (self.w.task or self.w.studio.work):return
        now=time.time()
        work=[j for j in self.jobs if j["state"] in ("Waiting","Retrying")]
        if not work:
            self.timer.stop()
            return
        for j in work:
            due=max(j.get("after",0),due_time(self.jobs,j["channel"],self.limit,self.minutes,now) if not j.get("video") else 0)
            if now>=due:break
            j["detail"]="Eligible "+datetime.fromtimestamp(due).strftime("%d %b %H:%M")
        else:
            self.update()
            return
        j["state"]="Uploading"
        if not self.persist():return
        account=self.channels.get(j["channel"])
        if not account:
            j.update(state="Paused",detail="Reconnect the original channel before resuming.")
            self.persist()
            return
        self.current=j
        def run(emit,stop):
            try:return send(j,account,self.folder,emit,stop)
            except api.Retry as exc:return dict(retry=str(exc),delay=exc.delay)
        task=self.task=self.w.studio.task_cls(run)
        def out(kind,value):
            if kind=="progress":j["percent"]=value
            if kind=="status":j["detail"]=value
            self.update()
        def done():
            self.task=self.current=None
            if task.result and ("video" in task.result or task.result.get("state")=="Draft"):j.update(task.result)
            elif task.cancel.is_set():j.update(state="Paused",detail="Stopped. Resume to check progress.")
            elif task.problem:j.update(state="Failed",detail=task.problem[:240])
            elif task.result and "retry" in task.result and j["attempt"]<4:
                wait=max(task.result["delay"],5*2**j["attempt"])
                j.update(state="Retrying",attempt=j["attempt"]+1,after=time.time()+wait,detail=f"{task.result['retry'][:98]} · Retry in {wait} seconds")
            else:j.update(state="Failed",detail="Check connection. Resume manually.")
            self.message=j["detail"]
            self.persist()
            task.deleteLater()
        task.update.connect(out,Qt.QueuedConnection)
        task.finished.connect(done,Qt.QueuedConnection)
        task.start()

def line(box):
    row=QHBoxLayout()
    box.addLayout(row)
    return row

def note(text,style="sub"):
    l=QLabel(text)
    l.setTextFormat(Qt.PlainText)
    l.setWordWrap(True)
    l.setObjectName(style)
    return l

def choices(values):
    c=QComboBox()
    c.addItems(values)
    return c

def spin(n,lo,hi):
    w=QSpinBox()
    w.setRange(lo,hi)
    w.setValue(n)
    return w

def ask(d,title,text):
    msg=QMessageBox(QMessageBox.Question,title,text,QMessageBox.Yes|QMessageBox.No,d)
    msg.setTextFormat(Qt.PlainText)
    msg.setDefaultButton(QMessageBox.No)
    return msg.exec()==QMessageBox.Yes

class Panel(QDialog):
    def __init__(self,pub):
        super().__init__(pub.w)
        self.p=pub
        self.setWindowTitle("YouTube · RoundSnip")
        self.resize(895,688)
        box=QVBoxLayout(self)
        box.setContentsMargins(22,18,22,18)
        box.setSpacing(10)
        head=line(box)
        head.addWidget(note("YouTube","heading"))
        self.accounts=QComboBox()
        self.accounts.setMinimumWidth(250)
        head.addWidget(self.accounts,1)
        head.addWidget(button("Connect channel",self.connect_channel,"outline"))
        head.addWidget(button("Disconnect",self.disconnect_channel,"flat"))
        self.tabs=QTabWidget()
        box.addWidget(self.tabs,1)
        def page(name):
            widget=QWidget()
            self.tabs.addTab(widget,name)
            panel=QVBoxLayout(widget)
            panel.setContentsMargins(12,14,12,12)
            panel.setSpacing(10)
            return panel
        out=page("Uploads")
        out.addWidget(note("Add a finished MP4 for manual upload, or set up After export. Drafts stay on this PC."))
        self.list=QListWidget()
        cloud12.controls(self,out)
        out.addWidget(self.list,1)
        self.detail=note("")
        self.detail.setMinimumHeight(42)
        out.addWidget(self.detail)
        actions=line(out)
        actions.addWidget(button("Add MP4",self.add,"outline"))
        actions.addWidget(button("Review / upload",self.review,"red"))
        actions.addWidget(button("Resume / retry",self.retry))
        actions.addWidget(button("Open video",self.open_video))
        actions.addWidget(button("Remove",self.remove,"flat"))
        self.list.currentRowChanged.connect(self.details)
        self.list.itemDoubleClicked.connect(lambda *_:self.review())
        area=page("After export")
        area.addWidget(note("Automation is off at launch. Enable it only for footage you have permission to share. Applies to new completed exports from the editor and batch queue this session. Previews, existing files and raw recordings are excluded."))
        form=QFormLayout()
        area.addLayout(form)
        self.mode=choices(["Private review","Automatic"])
        self.visibility=choices(["private","unlisted","public"])
        self.visibility.setEnabled(False)
        def mode(value):
            self.visibility.setEnabled(value=="Automatic")
            if value!="Automatic":self.visibility.setCurrentText("private")
        self.mode.currentTextChanged.connect(mode)
        self.types=choices(["Clip","Montage","Clips and montages"])
        self.score=spin(0,0,100)
        self.days=spin(5,1,1000)
        self.space=spin(0,0,1440)
        self.kids=choices(["Unspecified","No","Yes"])
        self.synth=QCheckBox("Disclose realistic altered or synthetic content")
        self.cover=QCheckBox("Use generated cover or JPEG thumbnail when available")
        self.cover.setChecked(True)
        self.title=QLineEdit("{title}")
        self.description=QPlainTextEdit("{description}")
        self.description.setFixedHeight(58)
        def pair(a,label,b):
            row=QHBoxLayout()
            row.addWidget(a,1)
            row.addWidget(QLabel(label))
            row.addWidget(b,1)
            return row
        form.addRow("Mode",pair(self.mode,"Visibility",self.visibility))
        form.addRow("Output",pair(self.types,"Minimum score",self.score))
        form.addRow("Title template",self.title)
        form.addRow("Description",self.description)
        form.addRow("Daily cap",pair(self.days,"Minutes between uploads",self.space))
        self.plan10=QCheckBox("Schedule public releases")
        self.first10=QDateTimeEdit(QDateTime.currentDateTime().addSecs(86400))
        self.first10.setDisplayFormat("dd MMM yyyy   HH:mm")
        self.first10.setCalendarPopup(True)
        self.gap10=spin(180,5,10080)
        self.plan10.setEnabled(False)
        def enable10(*_):
            allowed=self.visibility.currentText()=="public" and self.mode.currentText()=="Automatic"
            self.plan10.setEnabled(allowed)
            if not allowed:self.plan10.setChecked(False)
            self.first10.setEnabled(allowed and self.plan10.isChecked())
            self.gap10.setEnabled(self.first10.isEnabled())
        self.plan10.toggled.connect(enable10)
        self.visibility.currentTextChanged.connect(enable10)
        self.mode.currentTextChanged.connect(enable10)
        enable10()
        form.addRow(self.plan10,pair(self.first10,"Gap (min)",self.gap10))
        form.addRow("Made for kids?",pair(self.kids,"",self.synth))
        form.addRow(self.cover)
        area.addWidget(note("Use {topic}, {title}, {description}, {game} and {event}. Private review sends files as private for review in YouTube Studio. A positive threshold skips unscored exports. Cap and interval apply to this outbox per channel."))
        area.addStretch()
        area.addWidget(button("Enable for this session",self.arm,"red"))
        info=page("Setup and privacy")
        info.addWidget(note("1   In Google Cloud, enable YouTube Data API v3, configure the consent screen and create an OAuth client of type Desktop app. Download its JSON. If the app is in testing, include the channel owner as a test user."))
        info.addWidget(note("2   Choose Connect channel and select that file. Sign in using your system browser. RoundSnip reads your selected channel identity and requests permission to upload videos and thumbnails. Add each channel separately."))
        info.addWidget(note("3   Review a finished MP4 before sending or enable After export for this session. YouTube decides processing, Shorts classification and thumbnail eligibility. Quotas and project restrictions can affect publication."))
        info.addWidget(note("Privacy","title"))
        info.addWidget(note("RoundSnip uses YouTube API Services. Google receives sign-in requests and the files, metadata and thumbnails you authorize. This app saves channel details, authorization, local paths, upload receipts and history protected by your Windows account in .runtime/youtube. Media stays in its original folder. Disconnect to revoke access and remove this channel's local data. This can also affect other channels on the same Google grant. Videos already on YouTube stay there."))
        links=QLabel('<a href="https://console.cloud.google.com/apis/credentials">Google Cloud</a>   ·   <a href="https://www.youtube.com/t/terms">YouTube Terms</a>   ·   <a href="https://policies.google.com/privacy">Google Privacy</a>   ·   <a href="https://myaccount.google.com/permissions">Revoke access</a>   ·   <a href="https://studio.youtube.com/">YouTube Studio</a>')
        links.setOpenExternalLinks(True)
        info.addWidget(links)
        info.addStretch()
        creator9.studio(self,page,note)
        self.armed=note("","good")
        box.addWidget(self.armed)
        tail=line(box)
        self.info=note("")
        tail.addWidget(self.info,1)
        tail.addWidget(button("Stop all / disable",self.p.stop,"outline"))
        tail.addWidget(button("Close",self.hide))
        self.reload_accounts()
        if not self.p.channels:self.tabs.setCurrentIndex(2)
    def reload_accounts(self,selected=None):
        self.accounts.clear()
        for key,value in self.p.channels.items():self.accounts.addItem(value["title"]+"  ·  "+key,key)
        if not self.accounts.count():self.accounts.addItem("No channel connected",None)
        if selected:self.accounts.setCurrentIndex(self.accounts.findData(selected))
    def channel(self):
        key=self.accounts.currentData()
        if not key:self.tabs.setCurrentIndex(2)
        return key
    def report(self,msg):
        self.p.message=str(msg)
        self.refresh()
    def connect_channel(self):
        if self.p.task:return self.report("Finish the current task first.")
        self.tabs.setCurrentIndex(2)
        extras=(" Read the channel’s YouTube Analytics reports." if self.read9.isChecked() else "")+(" Manage playlists with broader YouTube account access." if self.write9.isChecked() else "")
        if not ask(self,"YouTube setup","I agree to the YouTube Terms and the privacy notice shown here. Open Google sign-in to authorize channel identification, video uploads and thumbnails?"+extras):return
        path,_=QFileDialog.getOpenFileName(self,"Google Desktop OAuth client","","Desktop client (*.json)")
        if path:
            try:self.p.account(dict(api.client_config(Path(path)),read9=self.read9.isChecked(),write9=self.write9.isChecked()))
            except (OSError,ValueError) as exc:self.report(exc)
    def disconnect_channel(self):
        key=self.channel()
        if self.p.task:return self.report("Stop or finish the current upload first.")
        if key and ask(self,"Disconnect channel?",f"Revoke Google access and clear local upload records for {self.accounts.currentText()}? Existing YouTube uploads are unaffected."):self.p.account(remove=key)
    def selected(self):
        i=self.list.currentRow()
        return self.p.jobs[i] if 0<=i<len(self.p.jobs) else None
    def details(self,*_):
        j=self.selected()
        active=self.p.current or j
        self.meter12.setValue(int((active or {}).get("percent",0)))
        self.meter12.setFormat((active or {}).get("state","Idle")+"   %p%")
        self.detail.setText((j["path"]+"\n"+j.get("detail","")) if j else "Select a draft or upload to see its destination and progress.")
    def refresh(self):
        self.info.setText(self.p.message)
        if self.tabs.currentIndex()==4:creator9.calendar(self)
        rule=self.p.rule
        self.armed.setText((f"Automatic upload enabled   /   {self.p.channels[rule['channel']]['title']}   /   {rule['privacy']}   /   {rule['type']}   /   score ≥ {rule['score']}") if rule else "After export is off")
        if self.list.count()!=len(self.p.jobs):
            self.list.clear()
            self.list.addItems([""]*len(self.p.jobs))
        for i,j in enumerate(self.p.jobs):
            owner=self.p.channels.get(j["channel"],{}).get("title","Disconnected")
            status=j["state"]+(f"  {j['percent']}%" if j["state"]=="Uploading" else "")
            privacy="Scheduled" if j.get("publish") else j["privacy"]
            title=f"{status}    ·    {owner}    /    {privacy}    ·    {j['title']}"
            if self.list.item(i).text()!=title:self.list.item(i).setText(title)
        cloud12.filter_rows(self)
        self.details()
    def add(self):
        channel=self.channel()
        if not channel:return
        paths,_=QFileDialog.getOpenFileNames(self,"Choose exported videos",str(self.p.w.export_dir),"Video (*.mp4)")
        for path in paths:
            try:
                j=draft(Path(path),None,channel)
                if any(x["channel"]==channel and x["path"]==j["path"] and x["stamp"]==j["stamp"] for x in self.p.jobs):
                    self.report("Already in this channel’s upload list.")
                    continue
                j["mb12"]=self.p.channels[channel].get("upload12",{}).get("mb12","Unlimited")
                j.update(playlist=self.playlist.currentData() or "",playlist_name=self.playlist.currentText())
                self.p.jobs.append(j)
            except OSError as exc:self.report(exc)
        if paths:self.p.persist();self.list.setCurrentRow(len(self.p.jobs)-1)
    def arm(self):
        channel=self.channel()
        if not channel:return
        if not self.title.text().strip():return self.report("Enter a title or template first.")
        rule=dict(channel=channel,mode=self.mode.currentText(),privacy=self.visibility.currentText(),
                  score=self.score.value(),type=self.types.currentText(),audience=self.kids.currentText(),
                  synthetic=self.synth.isChecked(),cover=self.cover.isChecked(),title=self.title.text(),description=self.description.toPlainText(),
                  playlist=self.playlist.currentData() or "",playlist_name=self.playlist.currentText(),brand=self.brand9.text().strip(),hold=self.hold.isChecked())
        rule.update(copy_settings(self.p.channels[channel]))
        extras=f"Playlist · {self.playlist.currentText()}\nBrand · {rule['brand'] or 'None'}\nQuality hold · {'On' if rule['hold'] else 'Off'}"
        extras+=f"\nBandwidth · {rule.get('mb12','Unlimited')}   /   Notifications for public videos · {bool(rule.get('notify12'))}   /   Game and format rules · {len(rule.get('routes12',[]))}"
        if self.plan10.isChecked():
            if rule["mode"]!="Automatic" or rule["privacy"]!="public":return self.report("Use Automatic and Public to schedule releases.")
            first=self.first10.dateTime().toSecsSinceEpoch()
            if first<=time.time()+900:return self.report("Choose a release at least 15 minutes from now.")
            rule.update(first10=first,gap10=self.gap10.value(),daily10=self.days.value())
            extras+=f"\nScheduled public releases from {self.first10.text()} local time, at least {self.gap10.value()} min apart."
        if not ask(self,"Authorize YouTube uploads",f"Automatically upload newly exported {rule['type'].lower()} files to {self.accounts.currentText()} with {rule['privacy'].upper()} visibility for this session?\n\n{extras}\nScore ≥ {rule['score']}. Up to {self.days.value()} per day. Use the displayed templates and thumbnail settings. Confirm you have permission to upload this content."):return
        self.p.limit,self.p.minutes=self.days.value(),self.space.value()
        self.p.rule=rule
        self.report("Enabled for future exports until disabled or the app closes.")
    def review(self):
        j=self.selected()
        if not j or j["state"]!="Draft":return self.report("Choose a draft. To resume an existing upload, use Resume / retry.")
        channel=self.p.channels.get(j["channel"])
        if not channel:return
        d=QDialog(self)
        d.setWindowTitle("Review YouTube upload")
        if re.search(r"[\u0900-\u097f\u0b00-\u0b7f]",j.get("description","")+j.get("title","")):
            d.setStyleSheet('QLineEdit,QPlainTextEdit,QComboBox,QAbstractItemView,QLabel {font-family:"Nirmala UI"}')
        d.resize(710,640)
        form=QFormLayout(d)
        form.setContentsMargins(22,18,22,18)
        form.addRow(note(channel["title"]+"   ·   "+j["channel"],"title"))
        form.addRow(note(j["path"]))
        title=QLineEdit(j["title"])
        desc=QPlainTextEdit(j["description"])
        privacy=choices(["private","unlisted","public"])
        privacy.setCurrentText(j["privacy"])
        future=QCheckBox("Schedule public release in local time")
        when=QDateTimeEdit(QDateTime.currentDateTime().addSecs(86400))
        when.setCalendarPopup(True)
        when.setDisplayFormat("dd MMM yyyy   HH:mm")
        when.setEnabled(False)
        future.toggled.connect(when.setEnabled)
        future.toggled.connect(lambda on:(privacy.setCurrentText("public" if on else "private"),privacy.setEnabled(not on)))
        if j.get("publish"):
            future.setChecked(True)
            when.setDateTime(QDateTime.fromSecsSinceEpoch(j["publish"]))
        kids=choices(["Unspecified","No","Yes"])
        kids.setCurrentText(j["audience"])
        synthetic=QCheckBox("Contains realistic altered or synthetic material")
        synthetic.setChecked(j["synthetic"])
        cover=QLineEdit(j["cover"])
        def choose():
            file,_=QFileDialog.getOpenFileName(d,"Choose thumbnail","","Images (*.jpg *.jpeg *.png)")
            if file:cover.setText(file)
        if j.get("topic"):form.addRow("Topic",note(j["topic"]))
        if j.get("alternatives"):
            ideas=choices([j["title"],*j["alternatives"]])
            ideas.textActivated.connect(title.setText)
            form.addRow("Ideas",ideas)
        keywords=QLineEdit(", ".join(j.get("tags",[])))
        form.addRow("Title",title)
        form.addRow("Tags",keywords)
        form.addRow("Description",desc)
        subscribers=QCheckBox("Request subscriber notifications for public releases")
        subscribers.setChecked(bool(j.get("notify12")))
        form.addRow("Visibility",privacy)
        form.addRow(subscribers)
        form.addRow(future,when)
        form.addRow("Made for kids?",kids)
        form.addRow(synthetic)
        form.addRow(button("Thumbnail…",choose),cover)
        status=note(j.get("flags") or "Confirm you have permission to upload this video and its soundtrack.")
        if j.get("playlist"):form.addRow("Playlist",note(j["playlist_name"]))
        creator9.suggestions(self,d,j,title,desc,cover,status,form)
        form.addRow(status)
        def apply(send):
            entry=dict(j,notify12=subscribers.isChecked(),tags=[t.strip() for t in keywords.text().split(",") if t.strip()],title=title.text(),description=desc.toPlainText(),privacy=privacy.currentText(),cover=cover.text().strip(),
                       audience=kids.currentText(),synthetic=synthetic.isChecked(),publish=when.dateTime().toSecsSinceEpoch() if future.isChecked() else 0)
            try:
                api.metadata(entry)
                if entry["cover"] and not valid_cover(Path(entry["cover"])):raise ValueError("Choose a JPEG or PNG, or clear the thumbnail.")
                if send:
                    target=("public on "+when.text()) if entry["publish"] else entry["privacy"]
                    entry.update(hold=False,automatic=False)
                    if not ask(d,"Confirm upload",f"Send {entry['title']} to {channel['title']} as {target} with the shown settings?"):return
                j.update(entry)
                if send:self.p.start_job(j)
                else:self.p.persist()
                d.accept()
            except (ValueError,OSError) as exc:status.setText(str(exc))
        form.addRow(button("Save draft",lambda:apply(False)),button("Upload to YouTube",lambda:apply(True),"red"))
        d.exec()
        d.deleteLater()
    def retry(self):
        j=self.selected()
        if not j or j["state"] not in ("Failed","Paused","Cover pending","Playlist pending"):return self.report("Choose a paused or failed upload.")
        if j["channel"] not in self.p.channels:return self.report("Reconnect the original channel before resuming.")
        if ask(self,"Resume upload",f"Resume {j['title']} on {self.p.channels[j['channel']]['title']} with its approved {j['privacy']} settings?"):
            try:self.p.start_job(j)
            except (ValueError,OSError) as exc:self.report(exc)
    def remove(self):
        j=self.selected()
        if not j or j is self.p.current:return
        if not ask(self,"Remove local job","Remove this entry? Nothing is deleted from YouTube. Duplicate protection stays in place."):return
        self.p.jobs.remove(j)
        self.p.persist()
    def open_video(self):
        j=self.selected()
        if j and j.get("video"):QDesktopServices.openUrl(QUrl("https://www.youtube.com/watch?v="+j["video"]))

"""Canonical public link intake, one-off collection imports and opt-in channel polling."""
from pathlib import Path
import json,re,uuid,time,shutil
from urllib.parse import parse_qs,urlsplit
import clipper,link_import as links
from PySide6.QtCore import Qt,QDateTime
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPlainTextEdit,QLabel,
    QPushButton,QComboBox,QCheckBox,QFileDialog,QDateTimeEdit,QLineEdit,QFormLayout,
    QListWidget,QMessageBox)

def collection(raw,channel=False):
    u=urlsplit(raw if "://" in raw else "https://"+raw)
    if u.scheme not in ("http","https") or u.username!=None or u.port!=None or "\\" in raw:
        raise ValueError("Use a public channel or playlist URL.")
    path=u.path.strip("/")
    if u.hostname in ("youtube.com","www.youtube.com","m.youtube.com"):
        if not channel and path=="playlist":
            key=parse_qs(u.query).get("list",[""])[0]
            if re.fullmatch(r"[\w-]{6,120}",key,re.ASCII):return "https://www.youtube.com/playlist?list="+key
        if channel and re.fullmatch(r"(?:@[\w.-]+|channel/[\w-]+)(?:/(?:videos|streams))?",path):
            return "https://www.youtube.com/"+path+("" if path.endswith(("/videos","/streams")) else "/videos")
    if channel and u.hostname in ("kick.com","www.kick.com") and re.fullmatch(r"[\w-]+(?:/videos)?",path):
        return "https://kick.com/"+path.split("/")[0]+"/videos"
    raise ValueError("Use a YouTube playlist or a supported public channel.")

def parse_many(raw,existing=()):
    valid=[]
    seen=set(existing)
    duplicates=0
    invalid=[]
    for token in re.split(r'[,\s;"]+',raw.lstrip("\ufeff")):
        if token.lower() in ("","url","links","link","video"):continue
        try:
            try:url=links.parse_link(token).url
            except ValueError:url=collection(token)
        except (ValueError,UnicodeError):
            invalid.append(token[:90])
            continue
        if url in seen:duplicates+=1
        else:
            seen.add(url)
            valid.append(url)
    return valid,duplicates,invalid

def children(url,stop,channel=False,archive=False):
    url=collection(url,channel or archive)
    cmd=links.command()
    i=cmd.index("--no-playlist")
    del cmd[i:i+3]
    cmd+=["--yes-playlist","--flat-playlist","--playlist-end","1000" if archive else ("30" if channel else "250"),
          "--skip-download","--print","%(.{id,url,webpage_url,live_status,availability})j","--",url]
    results=[]
    for row in links.lines(cmd,stop,480 if archive else 150):
        if not row.startswith("{"):continue
        entry=json.loads(row)
        if entry.get("live_status") in ("is_upcoming","is_live","post_live"):continue
        if entry.get("availability") not in (None,"public","unlisted"):continue
        for ref in (entry.get("webpage_url"),entry.get("url"),entry.get("id")):
            if not isinstance(ref,str) or not ref:continue
            if "youtube.com/" in url and re.fullmatch(r"[\w-]{11}",ref):ref="https://youtu.be/"+ref
            try:source=links.parse_link(ref)
            except ValueError:continue
            if source.site!=("Kick" if url.startswith("https://kick.com/") else "YouTube"):continue
            if source.url not in results:results.append(source.url)
            break
    return results

def existing(s):
    return {j.get("url") for j in s.jobs if j["state"] not in ("Cancelled","Failed")}

def job_for(url,folder,opts):
    is_list="/playlist?" in url
    return dict(id=uuid.uuid4().hex,url=url,playlist=is_list,path="",state="Pending",
                folder=str(folder),dest=str(folder),attempt=0,options=opts.copy(),
                detail=url,summary="Playlist" if is_list else opts.get("quality","1080p"))

def add(s,urls,opts=None,folder=None):
    opts=opts or s.options()
    dest=folder or s.win.export_dir
    valid,duplicates,invalid=parse_many("\n".join(urls),existing(s))
    s.jobs.extend(job_for(url,dest,opts) for url in valid)
    s.save()
    s.bottom.setText(f"Added {len(valid)}   ·   {duplicates} duplicates   ·   {len(invalid)} unsupported entries")
    return len(valid)

def download(job,emit,stop):
    if job.get("playlist"):
        emit("status","Reading public playlist…")
        urls=children(job["url"],stop,archive=True) if job.get("archive") else children(job["url"],stop)
        if not urls:raise ValueError("No available videos in this playlist.")
        return urls
    import selective
    opts=selective.scheduled(job["options"])
    partial=selective.enabled(opts)
    if partial:opts["quality"]="480p"
    source=links.import_link(job["url"],emit,stop,options=opts)
    from batch import fingerprint,source_folder
    dest=Path(job["dest"])
    if job["options"].get("organize"):
        name=re.sub(r"[^\w .-]","",source.channel).strip(" .")[:45] or source.site
        date=source.date if re.fullmatch("[0-9]{8}",source.date) else time.strftime("%Y%m%d")
        dest=dest/("Channel - "+name)/date
    return dict(path=str(source.path),source=list(fingerprint(source.path)),title=source.title,proxy9=partial,
                folder=str(source_folder(source.path,dest)),channel=source.channel,
                summary="Downloaded",state="Waiting",attempt=0,detail=source.title)

def finish_download(s,j,result):
    if j.get("playlist"):
        count=add(s,result,j["options"],j["dest"])
        j.update(state="Done",summary=f"{count} added",detail=f"Imported {count} videos. Duplicates skipped.")
    else:
        j.update(result)
        if j["options"].get("channel_learning") and j.get("channel"):
            j["options"].update(taste=j["channel"],adapt=True)
        matched=channel_settings(s,j.get("channel",""))
        if matched and j["options"].get("channel_rules",True):
            j["options"].update(matched)

def rules(s):
    try:return json.loads(s.prefs.value("feeds/rules","{}",type=str))
    except ValueError:return {}

def channel_settings(s,name):
    return rules(s).get(name.strip().casefold())

def controls(s):
    def choose(field):
        w=QComboBox()
        box=s.fields[field]
        w.addItems([box.itemText(i) for i in range(box.count())])
        w.setCurrentText(box.currentText())
        return w
    return {key:choose(key) for key in ("game","quality","bandwidth","picks","format")}

def options_ui(s,box,base):
    widgets=controls(s)
    for k,w in widgets.items():w.setCurrentText(base.get(k,w.currentText()))
    styles=QComboBox()
    from creator import STYLES,STYLING
    styles.addItems(["Keep settings",*STYLES])
    row=QHBoxLayout()
    box.addLayout(row)
    for title,w in [("Game",widgets["game"]),("Style",styles),("Clips",widgets["picks"])]:
        col=QVBoxLayout()
        col.addWidget(QLabel(title))
        col.addWidget(w)
        row.addLayout(col,2 if title=="Game" else 1)
    row=QHBoxLayout()
    box.addLayout(row)
    for title,key in [("Quality","quality"),("Max speed","bandwidth"),("Canvas","format")]:
        row.addWidget(QLabel(title))
        row.addWidget(widgets[key],1)
    apply=QCheckBox("Apply saved streamer settings when a channel matches")
    apply.setChecked(base.get("channel_rules",True))
    box.addWidget(apply)
    partial=QCheckBox("Scan at 480p, then review and fetch selected sections in HD · whole links only")
    partial.setChecked(bool(base.get("sections9")))
    box.addWidget(partial)
    def get():
        values={**base,**{k:w.currentText() for k,w in widgets.items()},"channel_rules":apply.isChecked(),"sections9":partial.isChecked()}
        style=styles.currentText()
        if style in STYLES:values.update({k:STYLES[style].get(k,False) for k in STYLING})
        return values
    return get

def button(title,fn,style=""):
    b=QPushButton(title)
    b.setObjectName(style)
    b.setAutoDefault(False)
    b.clicked.connect(lambda *_:fn())
    return b

def archive(s):
    from PySide6.QtWidgets import QInputDialog
    parent=s if s.isVisible() else s.win
    raw,ok=QInputDialog.getText(parent,"Import channel","YouTube @channel/videos, @channel/streams or Kick channel URL")
    if not ok:return
    try:url=collection(raw.strip(),True)
    except ValueError as exc:return QMessageBox.warning(parent,"Channel",str(exc))
    if url in existing(s):return QMessageBox.information(parent,"Channel","Channel already in queue.")
    if QMessageBox.question(parent,"Import channel",
            "Queue up to 1,000 available recordings from this channel? This may use significant disk space and bandwidth. Only queue footage you have permission to use.\n\n"+url,
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
    job=job_for(url,s.win.export_dir,dict(s.options(),game="Auto detect"))
    job.update(playlist=True,archive=True,summary="Channel")
    s.jobs.append(job)
    s.save()
    s.open_page(0)
    s.pump()

def bulk(s,initial="",edit=None):
    parent=s if s.isVisible() else s.win
    dlg=QDialog(parent)
    dlg.setWindowTitle("Job settings" if edit else "Add links to queue")
    dlg.setMinimumWidth(670)
    box=QVBoxLayout(dlg)
    box.setContentsMargins(26,22,26,22)
    box.setSpacing(14)
    head=QHBoxLayout()
    box.addLayout(head)
    title=QLabel("Job settings" if edit else "Queue recordings")
    title.setObjectName("heading")
    head.addWidget(title)
    head.addStretch()
    label=QLabel()
    label.setObjectName("sub")
    label.setWordWrap(True)
    text=QPlainTextEdit()
    text.setPlaceholderText("One public YouTube, Twitch or Kick recording per line\nYouTube playlist pages expand to the first 250 entries.")
    text.setMinimumHeight(158)
    accept=button("Apply settings" if edit else "Add to queue",dlg.accept,"red")
    if not edit:
        def load():
            path,_=QFileDialog.getOpenFileName(dlg,"Import link list","","Links (*.txt *.csv)")
            if path:
                try:
                    if Path(path).stat().st_size>2_000_000:raise ValueError("Choose a list under 2 MB.")
                    text.appendPlainText(Path(path).read_text(encoding="utf-8-sig"))
                except (ValueError,OSError) as exc:QMessageBox.warning(dlg,"Import",str(exc))
        head.addWidget(button("Load TXT / CSV",load,"outline"))
        head.addWidget(button("Clear",text.clear,"small"))
        box.addWidget(text,1)
        box.addWidget(label)
        def update():
            urls,dups,bad=parse_many(text.toPlainText(),existing(s))
            label.setText(f"{len(urls)} new   /   {dups} duplicate   /   {len(bad)} skipped     ·     "+
                (f"First skipped entry  {bad[0][:55]}" if bad else "Only use recordings you have permission to edit."))
            accept.setEnabled(bool(urls))
        text.textChanged.connect(update)
        text.setPlainText(initial)
        update()
    get=options_ui(s,box,edit["options"] if edit else dict(s.options(),game="Auto detect"))
    row=QHBoxLayout()
    box.addLayout(row)
    now=QCheckBox("Start queue now")
    if not edit:row.addWidget(now)
    row.addStretch()
    row.addWidget(button("Cancel",dlg.reject,"flat"))
    row.addWidget(accept)
    if dlg.exec():
        if edit:
            if edit["state"] not in ("Waiting","Paused","Pending","Failed","Cancelled"):
                s.bottom.setText("Pause this job before changing it.")
            else:
                edit["options"]=get()
                s.ready.pop(edit["id"],None)
                s.save()
        else:
            urls,_,_=parse_many(text.toPlainText(),existing(s))
            if add(s,urls,get()):
                s.open_page(0)
                if now.isChecked():s.start()
                else:s.pump()
    dlg.deleteLater()

def configure(s):
    j=s.selected()
    if j and j["state"] in ("Waiting","Pending","Paused","Failed","Cancelled"):bulk(s,edit=j)
    else:s.bottom.setText("Select a waiting or paused job first. Download settings apply before the download starts.")

def toggle(s):
    j=s.selected()
    if not j:return
    if j["state"]=="Paused":
        j["state"]="Waiting" if j.get("path") else "Pending"
        s.save()
        s.start()
        return
    if j["id"] in s.work:
        data=s.work[j["id"]]
        data["hold"]=True
        data["task"].cancel.set()
    elif j["state"] in ("Waiting","Pending","Ready"):
        s.ready.pop(j["id"],None)
        j["state"]="Paused"
    s.save()
    s.pump()

def schedule(s):
    d=QDialog(s)
    d.setWindowTitle("Schedule queue")
    box=QVBoxLayout(d)
    box.addWidget(QLabel("Start at local time while RoundSnip is running."))
    daily=QCheckBox("Repeat every day at this local time")
    daily.setChecked(s.prefs.value("feeds/daily",False,type=bool))
    box.addWidget(daily)
    when=QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
    when.setCalendarPopup(True)
    when.setDisplayFormat("ddd d MMM yyyy   HH:mm")
    box.addWidget(when)
    row=QHBoxLayout()
    box.addLayout(row)
    def clear():
        s.prefs.remove("feeds/schedule")
        s.prefs.remove("feeds/daily")
        s.bottom.setText("Scheduled start cleared.")
        d.reject()
    row.addWidget(button("Clear schedule",clear))
    row.addWidget(button("Schedule",d.accept,"red"))
    if d.exec():
        if when.dateTime()<=QDateTime.currentDateTime():s.bottom.setText("Choose a future time.")
        else:
            s.prefs.setValue("feeds/daily",daily.isChecked())
            s.prefs.setValue("feeds/schedule",str(when.dateTime().toSecsSinceEpoch()))
            s.bottom.setText("Scheduled for "+when.text())
    d.deleteLater()

def sources(s):
    d=QDialog(s)
    d.setWindowTitle("Channel monitoring")
    d.resize(655,475)
    box=QVBoxLayout(d)
    box.setSpacing(12)
    box.addWidget(QLabel("Watch for new public recordings"))
    info=QLabel("Enter YouTube channel video or stream pages, or Kick channel video pages, one per line. The first check establishes a baseline. Keep the app open. Availability depends on provider support.")
    info.setWordWrap(True)
    box.addWidget(info)
    feed=QPlainTextEdit()
    feed.setPlaceholderText("https://www.youtube.com/@channel/streams\nhttps://kick.com/channel/videos")
    feed.setPlainText(s.prefs.value("feeds/channels","",type=str))
    box.addWidget(feed)
    enabled=QCheckBox("Check every 30 minutes and queue new recordings")
    enabled.setChecked(s.prefs.value("feeds/on",False,type=bool))
    auto=QCheckBox("Automatically start waiting jobs on new arrivals")
    auto.setChecked(s.prefs.value("feeds/auto",False,type=bool))
    box.addWidget(enabled)
    box.addWidget(auto)
    box.addWidget(QLabel("Streamer profile  ·  optional"))
    line=QLineEdit()
    line.setPlaceholderText("Exact channel display name for current Studio settings")
    box.addWidget(line)
    existing_rules=rules(s)
    rulelist=QComboBox()
    rulelist.addItems(["Saved profiles",*existing_rules])
    row=QHBoxLayout()
    box.addLayout(row)
    row.addWidget(rulelist,1)
    def remove():
        if rulelist.currentIndex()>0:
            existing_rules.pop(rulelist.currentText(),None)
            rulelist.removeItem(rulelist.currentIndex())
    row.addWidget(button("Forget profile",remove))
    row.addWidget(button("Save settings",d.accept,"red"))
    if d.exec():
        try:urls=list(dict.fromkeys(collection(x,True) for x in feed.toPlainText().split()))
        except ValueError as exc:QMessageBox.warning(s,"Unsupported channel",str(exc))
        else:
            name=line.text().strip().casefold()
            if name:existing_rules[name]={k:v for k,v in s.options().items() if k not in ("bandwidth","quality","theme","accent","tray")}
            for k,v in [("channels","\n".join(urls)),("on",enabled.isChecked()),("auto",auto.isChecked()),("rules",json.dumps(existing_rules))]:
                s.prefs.setValue("feeds/"+k,v)
            s.feed_next=0
            s.bottom.setText("Channel settings saved.")
    d.deleteLater()

def tick(s):
    now=time.time()
    due=int(s.prefs.value("feeds/schedule","0",type=str) or 0)
    if due and due<=now:
        s.prefs.remove("feeds/schedule")
        if s.prefs.value("feeds/daily",False,type=bool):
            nxt=QDateTime.fromSecsSinceEpoch(due)
            while nxt.toSecsSinceEpoch()<=now:nxt=nxt.addDays(1)
            s.prefs.setValue("feeds/schedule",str(nxt.toSecsSinceEpoch()))
        if now-due<300:s.start()
        else:s.bottom.setText("Scheduled time missed. Start manually when ready.")
    if s.feed_worker or now<s.feed_next or not s.prefs.value("feeds/on",False,type=bool):return
    urls=s.prefs.value("feeds/channels","",type=str).split()
    if not urls:return
    s.feed_next=now+1800
    def scan(emit,stop):
        result={}
        for url in urls:
            if stop.is_set():break
            try:result[url]=children(url,stop,True)
            except (OSError,RuntimeError,ValueError):result[url]=None
        return result
    task=s.task_cls(scan)
    s.feed_worker=task
    def finish():
        s.feed_worker=None
        task.deleteLater()
        if task.cancel.is_set() or not s.prefs.value("feeds/on",False,type=bool):return
        seen=json.loads(s.prefs.value("feeds/seen","{}",type=str))
        incoming=[]
        failed=0
        for url,items in (task.result or {}).items():
            if url not in s.prefs.value("feeds/channels","",type=str).split():continue
            if items is None:
                failed+=1
                continue
            if url in seen:incoming.extend(x for x in reversed(items) if x not in seen[url])
            seen[url]=list(dict.fromkeys(items+seen.get(url,[])))[:500]
        if incoming and add(s,incoming) and s.mode=="Stopped" and s.prefs.value("feeds/auto",False,type=bool):s.start()
        s.prefs.setValue("feeds/seen",json.dumps(seen))
        s.bottom.setText(f"Channel check · {len(incoming)} new items · {failed} unavailable")
    task.finished.connect(finish,Qt.QueuedConnection)
    task.start()

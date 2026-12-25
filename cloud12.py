"""Explicit YouTube outbox actions. Never called by AI Studio."""
from pathlib import Path
import re,time,datetime,copy
from PySide6.QtCore import Qt,QDateTime
from PySide6.QtWidgets import (QDialog,QFormLayout,QVBoxLayout,QHBoxLayout,QComboBox,QLineEdit,QLabel,
    QPlainTextEdit,QCheckBox,QSpinBox,QDateTimeEdit,QMessageBox,QListWidget,QProgressBar)
from intake import button
import youtube_api as api,creator9,studio_media as media
LIMITS=["Unlimited","0.5","1","2","4","8","16"]
KINDS=["All exports","Vertical clips","Landscape clips","Montages"]
def route(rule,clip,kind):
    copy10=(clip or {}).get("_copy10") or {}
    return route_details(rule,copy10,kind,(clip or {}).get("game",""))
def route_details(rule,d,kind,default):
    game=(d.get("game") or default or "").casefold()
    fmt="Montages" if kind=="Montage" else d.get("canvas12","")
    result=rule.copy()
    matches=[v for v in rule.get("routes12",[]) if (not v["game"] or v["game"].casefold()==game) and v["kind"] in ("All exports",fmt)]
    if matches:
        target=max(matches,key=lambda x:int(bool(x["game"]))*2+int(x["kind"]!="All exports"))
        for k in ("playlist","playlist_name","title","description"):
            if target.get(k):result[k]=target[k]
    return result
def settings(panel):
    channel=panel.channel()
    if not channel:return
    account=panel.p.channels[channel]
    config=account.get("upload12",{})
    routes=copy.deepcopy(config.get("routes12",[]))
    d=QDialog(panel);d.setWindowTitle("Upload settings  /  "+account["title"]);d.resize(680,525)
    form=QFormLayout(d)
    speed=QComboBox();speed.addItems(LIMITS);speed.setCurrentText(config.get("mb12","Unlimited"))
    form.addRow("Upload limit (MB/s)",speed)
    notify=QCheckBox("Request subscriber notifications for public releases")
    notify.setChecked(config.get("notify12",False));form.addRow(notify)
    form.addRow(QLabel("Rules for future automatic exports. Load playlists in Creator Studio first."))
    game=QLineEdit();game.setPlaceholderText("Exact game, e.g. GTA VI. Leave blank for all.")
    typ=QComboBox();typ.addItems(KINDS)
    title=QLineEdit("{title}");desc=QPlainTextEdit("{description}");desc.setMaximumHeight(62)
    playlist=QComboBox()
    for i in range(panel.playlist.count()):playlist.addItem(panel.playlist.itemText(i),panel.playlist.itemData(i))
    for k,w in [("Game",game),("Format",typ),("Title template",title),("Description",desc),("Playlist override",playlist)]:form.addRow(k,w)
    listing=QListWidget();form.addRow(listing)
    def show():
        listing.clear()
        for r in routes:listing.addItem((r["game"] or "All games")+"   /   "+r["kind"]+"   /   "+r["title"]+"   /   "+(r.get("playlist_name") or "Default"))
    def add():
        item=dict(game=game.text().strip(),kind=typ.currentText(),title=title.text().strip(),description=desc.toPlainText(),
                  playlist=playlist.currentData() or "",playlist_name=playlist.currentText() if playlist.currentData() else "")
        routes[:]=[r for r in routes if (r["game"].casefold(),r["kind"])!=(item["game"].casefold(),item["kind"])]
        routes.append(item);show()
    def remove():
        i=listing.currentRow()
        if i>=0:routes.pop(i);show()
    def load(i):
        if i<0:return
        r=routes[i];game.setText(r["game"]);typ.setCurrentText(r["kind"]);title.setText(r["title"]);desc.setPlainText(r["description"])
        playlist.setCurrentIndex(max(0,playlist.findData(r["playlist"])))
    listing.currentRowChanged.connect(load);show()
    form.addRow(button("Add / replace rule",add,"outline"),button("Remove rule",remove))
    def save():
        new=dict(routes12=routes,mb12=speed.currentText(),notify12=notify.isChecked())
        accounts=dict(panel.p.channels);accounts[channel]=dict(account,upload12=new)
        try:api.write(panel.p.account_file,accounts)
        except (OSError,RuntimeError):return QMessageBox.warning(d,"Settings","Could not save channel settings.")
        panel.p.channels=accounts
        if panel.p.rule and panel.p.rule["channel"]==channel:panel.p.rule=None
        panel.report("Saved channel settings. Review and enable automatic uploads again to apply them.")
        d.accept()
    form.addRow(button("Cancel",d.reject),button("Save channel settings",save,"red"))
    d.exec()

def inspect(panel):
    job=panel.selected()
    if not job:return panel.report("Choose a draft or an upload.")
    p=Path(job["path"])
    def run(emit,stop):
        import edit12,publish
        if publish.stamp(p)!=job["stamp"]:raise ValueError("File changed. Re-add the export.")
        api.metadata(dict(job,publish=0))
        return edit12.quality(p,stop)+"\n\n"+__import__("creator13").report(job)
    def done(text):
        panel.report("Local preflight completed.")
        QMessageBox.information(panel,"Local preflight",text+"\n\nCheck captions, private information and soundtrack rights before sharing.")
    creator9.task(panel,run,done)

def status(panel):
    j=panel.selected()
    if not j or not j.get("video"):return panel.report("Select an uploaded video.")
    channel=panel.p.channels.get(j["channel"])
    if not channel:return panel.report("Reconnect the original channel.")
    def run(emit,stop):
        token=api.refresh(channel)
        if stop.is_set():raise media.Cancelled()
        response=creator9.request(token,api.API+"/youtube/v3/videos",dict(part="status,processingDetails",id=j["video"]))
        if not response.get("items"):raise ValueError("Video unavailable to the selected channel.")
        v=response["items"][0];s=v.get("status",{});p=v.get("processingDetails",{})
        return "   ·   ".join(str(x) for x in [s.get("uploadStatus"),p.get("processingStatus"),s.get("privacyStatus"),s.get("publishAt"),s.get("failureReason"),s.get("rejectionReason")] if x)
    def done(value):
        j.update(detail=value or "No processing details yet.")
        panel.p.persist();panel.report("Processing status refreshed.")
    creator9.task(panel,run,done)

def filter_rows(panel,*_):
    target=panel.search12.text().strip().casefold()
    state=panel.filter12.currentText()
    for i,j in enumerate(panel.p.jobs):
        if i>=panel.list.count():break
        match=target in (j["title"]+" "+j.get("game","")+" "+j["path"]+" "+panel.p.channels.get(j["channel"],{}).get("title","")).casefold()
        show=state=="All" or state=="Drafts" and j["state"]=="Draft" or state=="Needs attention" and j["state"] in ("Failed","Cover pending","Playlist pending","Paused") or state=="Uploaded" and bool(j.get("video")) or state=="Scheduled" and j.get("publish")
        panel.list.item(i).setHidden(not bool(match and show))
    if panel.list.currentItem() and panel.list.currentItem().isHidden():panel.list.setCurrentRow(-1)

def bulk(panel):
    channel=panel.channel()
    if not channel:return
    jobs=[j for i,j in enumerate(panel.p.jobs) if j["channel"]==channel and j["state"]=="Draft" and not panel.list.item(i).isHidden()]
    if not jobs:return panel.report("Show drafts for the selected channel first.")
    d=QDialog(panel);d.setWindowTitle("Plan visible drafts  /  "+panel.p.channels[channel]["title"]);d.resize(580,445)
    form=QFormLayout(d)
    note=QLabel("Set release times or prepare private drafts. Upload still requires individual approval.")
    note.setWordWrap(True);form.addRow(note)
    listing=QListWidget()
    for j in jobs:listing.addItem(j["title"])
    form.addRow(listing)
    public=QCheckBox("Schedule future public releases");form.addRow(public)
    first=QDateTimeEdit(QDateTime.currentDateTime().addDays(1));first.setCalendarPopup(True);first.setDisplayFormat("dd MMM yyyy HH:mm")
    gap=QSpinBox();gap.setRange(5,10080);gap.setValue(180)
    cap=QSpinBox();cap.setRange(1,100);cap.setValue(min(100,panel.days.value()))
    form.addRow("Start in local time",first);form.addRow("Gap (min)",gap);form.addRow("Releases per day",cap)
    def save():
        import autopilot
        rule=dict(channel=channel,first10=first.dateTime().toSecsSinceEpoch(),gap10=gap.value(),daily10=cap.value())
        if public.isChecked() and rule["first10"]<time.time()+900:return note.setText("Choose a time at least 15 minutes ahead.")
        plan=[j for j in panel.p.jobs if j not in jobs]
        new=[]
        for j in jobs:
            t=autopilot.next_release(rule,plan,time.time()) if public.isChecked() else 0
            job=dict(j,publish=t,privacy="public" if t else "private",automatic=False,detail="Review required")
            plan.append(job);new.append(job)
        for a,b in zip(jobs,new):a.update(b)
        panel.p.persist();panel.report(f"Prepared {len(jobs)} local drafts. No videos sent.");d.accept()
    form.addRow(button("Cancel",d.reject),button("Save draft plan",save,"red"));d.exec()

def controls(panel,box):
    first=QHBoxLayout();box.addLayout(first)
    panel.search12=QLineEdit();panel.search12.setPlaceholderText("Search title, game, file or channel");panel.search12.setClearButtonEnabled(True)
    panel.filter12=QComboBox();panel.filter12.addItems(["All","Drafts","Scheduled","Needs attention","Uploaded"])
    first.addWidget(panel.search12,1);first.addWidget(panel.filter12)
    first.addWidget(button("Plan drafts",lambda:bulk(panel),"outline"))
    first.addWidget(button("Channel settings",lambda:settings(panel),"outline"))
    second=QHBoxLayout();box.addLayout(second)
    panel.meter12=QProgressBar();panel.meter12.setRange(0,100);second.addWidget(panel.meter12,1)
    second.addWidget(button("Check file",lambda:inspect(panel)))
    second.addWidget(button("Check YouTube status",lambda:status(panel)))
    panel.search12.textChanged.connect(lambda *_:filter_rows(panel))
    panel.filter12.currentTextChanged.connect(lambda *_:filter_rows(panel))

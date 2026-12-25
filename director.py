"""Local, transparent clip planning. Natural language only maps to known editor actions."""
import json,re,os,math
from pathlib import Path
from copy import deepcopy
from PySide6.QtWidgets import (QDialog,QLabel,QPlainTextEdit,QVBoxLayout,QHBoxLayout,QComboBox,
    QCheckBox,QFileDialog,QLineEdit,QSpinBox,QFormLayout,QMessageBox)
from PySide6.QtCore import Qt
import games,creator,automation,extensions,scout
from intake import button
from studio_media import clip_length,clip_marks,clip_spans

EXAMPLES=["Best 3 highlights with zoom, thumbnails and titles",
          "Make a 60 second montage of my best clutches with slow motion",
          "Top 5 reactions with animated captions and facecam on top",
          "Top 10 headshots in 9:16 with a kill counter",
          "Best 3 clips with a cinematic look, fades and a cover",
          "Best 5 varied VALORANT clips with at least 3 kills and score above 70",
          'Top 3 clips where the streamer says "no way" with captions']
KINDS=[("Clutch",r"clutch(?:es)?|1v[1-5]"),("Ace","aces?"),("Headshot",r"head ?shots?"),
       ("Reaction","reactions?|screams?"),("Funny","funny|laughs?"),("Fail","whiffs?|fails?|deaths?"),
       ("Favorite","favou?rites?"),("Motion","motion"),("Victory","victor(?:y|ies)")]
def parse(text):
    text=text.lower().replace("-"," ")
    numbers="zero one two three four five six seven eight nine ten".split()
    text=re.sub(r"\b("+"|".join(numbers)+r")\b(?=\s+(?:kills?|seconds?|minutes?|eliminations?)\b)",lambda m:str(numbers.index(m[1])),text)
    features={}
    events=[]
    minimum=re.search(r"\b(?:score(?:d)?(?: above| over| of)?|at least)\s*(\d{1,3})(?:\+|/100| points?)?(?!\d)(?!\s*(?:kill|elimination|headshot|seconds?))",text)
    kills=re.search(r"(?:at least |minimum |with |\b)(\d+)\+?\s*(?:kills?|eliminations?|k\b)",text)
    quote=re.search(r'(?:says?|saying|said|dialogue|phrase|mentions?)\s+"([^"]{1,90})"',text)
    if quote:features["speech"]=True
    if "variety" in text or "varied" in text or "different" in text:features["variety"]=True
    text=re.sub(r'(?:says?|saying|said|dialogue|phrase|mentions?)\s+"[^"]+"',"",text)
    request=games.detect(text) if text.strip() else games.UNIVERSAL
    event_text=re.sub(r"\bslow\s+motion\b","",text)
    for tag,pattern in KINDS:
        if re.search(r"\b(?:"+pattern+r")\b",event_text):events.append(tag)
    for k in ("sheriff","operator","phantom","vandal","awp","defuse","goal","win","knock","overtake","jumpscare"):
        if re.search(r"\b"+k+r"s?\b",text):events.append(k)
    label=re.search(r'(?:event|tag)\s+"([^"]{1,42})"',text)
    if label:events.append(label[1])
    number=re.search(r"\b(?:best|top|pick|select|first)\s+(\d+|three|five|ten)\b(?!\s*(?:sec|s\b))",text)
    count=0
    if number:
        count=min(100,int({"three":"3","five":"5","ten":"10"}.get(number[1],number[1])))
    budget=re.search(r"\b(\d{1,3})\s*(seconds?|secs?|s|minutes?|mins?)\b",text)
    seconds=int(budget[1])*(60 if budget[2].startswith("m") else 1) if budget else 0
    for field,pattern in [("slow","slow motion|slow mo|slowmo"),("zoom","zoom|punch in"),("duck","ducking"),
                          ("counter","kill counter|counter"),("animated","animated captions|karaoke"),
                          ("captions","subtitles?|captions?|karaoke"),("fade","fades?|fade in"),
                          ("montage","montage|compilation"),("dynamic","reaction zoom|dynamic facecam"),
                          ("thumb","thumbnails?"),("kit","cover|titles?|hashtags?|creator kit"),
                          ("story","story"),("guides","safe zones?")]:
        if re.search(r"\b(?:"+pattern+r")\b",text):
            features[field]=not bool(re.search(r"(?:no|without) (?:animated )?(?:"+pattern+r")\b",text))
    if features.get("captions")==False:features["animated"]=False
    if re.search(r"\b(beat|beats|sync to music|music sync)\b",text):features.update(beat=True,continuous=True,montage=True)
    if "noise reduction" in text or "denoise" in text:features["denoise"]=True
    if seconds in (15,30,45,60,90) and re.search(r"\b(?:each|per clip|per short|(?:second|seconds|s) (?:vertical )?(?:shorts|clips))\b",text) and "montage" not in text:
        features["duration9"]=f"{seconds} s"
        seconds=0
    if "smooth zoom" in text:features.update(zoom=True,smooth=True)
    if "reframe" in text:features["smartframe"]=True
    if re.search(r"\b(youtube shorts|reels|tiktok)\b",text):features.update(format="9:16",kit=True)
    if "cinematic" in text:features.update(grade="Cinema")
    if "full round" in text:features["cut_mode"]="Full round"
    elif "instant" in text:features["cut_mode"]="Instant"
    elif "story" in text:features["cut_mode"]="Story"
    elif "viral" in text:features["cut_mode"]="Viral Shorts"
    if "vivid" in text:features.update(grade="Vivid")
    if "hindi" in text:features.update(language="Hindi")
    if "english" in text:features.update(language="English")
    if "shorts" in text or "vertical" in text or "9:16" in text:features["format"]="9:16"
    if "square" in text or "1:1" in text:features["format"]="1:1"
    if "4:5" in text:features["format"]="4:5"
    if "landscape" in text:features["format"]="Original landscape"
    cam="bottom" if "bottom" in text else "top" if re.search(r"(?:on top|top facecam|top camera)",text) else ""
    return dict(count=count,budget=seconds,events=events,settings=features,camera=cam,game=request,
                any_event=bool(len(events)>1 and re.search(r"\b(?:include|including|mix|variety|or|varied)\b",text)),
                wants_youtube=bool(re.search(r"\b(?:upload|publish|post)\b",text) and "youtube" in text),
                floor=min(100,int(minimum[1])) if minimum else None,kills=int(kills[1]) if kills else 0,
                phrase=quote[1] if quote else "",valid=bool(kills or minimum or count or seconds or events or features or cam or "highlight" in text or "clips" in text))

def matches(c,tag):
    if tag=="Funny" and c.get("laugh_candidate"):return True
    if tag=="Clutch" and (c.get("clutch") or c.get("opponents")):return True
    if tag=="Ace" and c.get("ace"):return True
    if tag=="Headshot" and c.get("heads"):return True
    if c.get(tag.lower()):return True
    return tag.casefold() in [x.casefold() for x in [c.get("event",""),c.get("weapon10",""),c.get("map10",""),c.get("mode10",""),*c.get("also",[])]]

def duration(c,p):
    cut=creator.story_cut(c,p)
    return clip_length(cut)+(.625 if p.get("slow") and len(clip_marks(cut))>=2 else 0)

def plan(records,recipe,prefs):
    # Deduplicate overlapping candidates within a recording and apply one budget across the project.
    selected=[]
    candidates=[]
    for r in records:
        for c in r.clips:
            if recipe.get("game",games.UNIVERSAL)!=games.UNIVERSAL and r.profile.get("game") and recipe["game"]!=c.get("game",r.profile["game"]):continue
            floor=recipe.get("floor")
            if floor is None:floor=int(prefs.get("floor","0").split()[0])
            if scout.rank(c)<floor or c.get("duplicate") and prefs.get("dedup",True):continue
            if not games.precision.qualify(c,prefs):continue
            if len(clip_marks(c))<recipe.get("kills",0):continue
            if recipe.get("phrase","") not in c.get("speech","").casefold():continue
            match=any if recipe.get("any_event") else all
            if not match(matches(c,tag) for tag in recipe["events"]):continue
            if c.get("fail") and not recipe["events"]:continue
            rank=automation.predicted(c) if prefs.get("personal") else scout.rank(c)
            candidates.append((rank,r,c))
    available=recipe["budget"] or float("inf")
    if recipe["settings"].get("variety"):
        order=scout.choose([(r,c) for _,r,c in candidates],True)
    else:order=((r,c) for _,r,c in sorted(candidates,key=lambda row:row[0],reverse=True))
    for r,c in order:
        if any(scout.duplicate(c,y,r is x) for x,y in selected):continue
        if recipe["count"] and len(selected)>=recipe["count"]:break
        if any(x is r and min(c["end"],y["end"])-max(c["start"],y["start"])>.75*min(
            c["end"]-c["start"],y["end"]-y["start"]) for x,y in selected):continue
        length=duration(c,prefs)
        if length>available+.001:continue
        selected.append((r,c))
        available-=length
    return selected

def describe(recipe):
    rows=[]
    if recipe["game"]!=games.UNIVERSAL:rows.append("New scans · "+recipe["game"])
    if recipe["count"]:rows.append("Top "+str(recipe["count"]))
    if recipe["budget"]:rows.append(str(recipe["budget"])+" s maximum")
    if recipe.get("floor") is not None:rows.append(f"Score ≥ {recipe['floor']}")
    if recipe.get("kills"):rows.append(f"{recipe['kills']}+ kills")
    if recipe.get("phrase"):rows.append("Says “"+recipe["phrase"]+"”")
    if recipe.get("any_event"):rows.append("Any of "+" / ".join(recipe["events"]))
    else:rows.extend(recipe["events"])
    if recipe.get("wants_youtube"):rows.append("Requires separate YouTube approval")
    labels={"kit":"Cover + post copy","thumb":"Thumbnail","animated":"Animated text","slow":"Slow motion","dynamic":"Facecam close-up"}
    for k,v in recipe["settings"].items():
        title=labels.get(k,k.capitalize())
        rows.append((title if v else "No "+title.lower()) if type(v)==bool else str(v))
    if recipe["camera"]:rows.append("Camera "+recipe["camera"])
    return "   /   ".join(rows) or ("All highlights" if recipe["valid"] else "Try an example above.")

def apply(w,recipe,export):
    profile={**w.studio.options(),**recipe["settings"]}
    selected=plan(w.records,recipe,profile)
    if not selected:
        w.note("No clips fit the event filters or time limit. Try a longer duration or fewer filters.")
        return
    if (profile.get("animated") or profile.get("captions")) and profile.get("language")!="Odia / source SRT" and not (extensions.installed("Captions") or extensions.installed("CaptionsLite")):
        w.note("Install the Captions pack under Studio → System, or choose no captions.")
        return
    w.projects.tick()
    ids={id(c) for r,c in selected}
    w.studio.set_options(recipe["settings"])
    for r in w.records:
        for c in r.clips:c["checked"]=id(c) in ids
        if recipe["camera"]:r.layout.position=recipe["camera"]
    w.filter.setCurrentIndex(0)
    w.show_page(w.editor)
    r,c=selected[0]
    r.selected=r.clips.index(c)
    w.files.setCurrentIndex(w.records.index(r))
    w.update_controls()
    w.populate()
    w.projects.tick()
    w.note(f"Auto edit selected {len(ids)} clips · review the checklist or export.")
    if recipe.get("wants_youtube"):
        if w.publisher and w.publisher.rule:w.publisher.rule=None
        w.youtube()
        if w.publisher.ui:w.publisher.ui.tabs.setCurrentIndex(1 if w.publisher.channels else 2)
        if w.publisher.ui:
            w.publisher.ui.mode.setCurrentText("Private review")
            w.publisher.ui.visibility.setCurrentText("private")
            w.publisher.update()
        w.note("Confirm After export before sending. Then choose Export selected.")
    elif export:w.export()

def translate(text,model,port):
    # Explicit loopback only. Send the prompt, never file paths, clips or transcripts.
    import http.client
    client=http.client.HTTPConnection("127.0.0.1",int(port),timeout=18)
    goal=("Translate the request into one short English video editing command. Use only explicitly requested settings. "
          "Examples: Best 3 clips with at least 2 kills and zoom. Top 5 funny reactions with animated captions. "
          "Make a 60 second varied montage with smooth zoom, denoise, vertical, fades and slow motion. "
          "Add score above 70 only when requested. Use tag in double quotes for a custom event. "
          "For a spoken phrase use says followed by the phrase in double quotes. Return only the command.")
    data=json.dumps(dict(model=model,messages=[dict(role="system",content=goal),dict(role="user",content=text[:1500])],
                        stream=False,temperature=0,max_tokens=160))
    try:
        client.request("POST","/v1/chat/completions",data,{"Content-Type":"application/json"})
        result=client.getresponse()
        if result.status!=200:raise ValueError("The local server declined this request.")
        command=json.loads(result.read(65536))["choices"][0]["message"]["content"]
        if not isinstance(command,str) or not parse(command[:450])["valid"]:raise ValueError("Try a different example.")
        return command.strip()[:450]
    finally:client.close()

def dialog(w,initial=""):
    if w.task:return w.note("Finish the current job before editing.")
    w.pause()
    d=QDialog(w)
    d.setWindowTitle("AI Director Pro")
    d.resize(710,428)
    box=QVBoxLayout(d)
    box.setContentsMargins(26,22,26,22)
    box.setSpacing(13)
    title=QLabel("AI Director Pro")
    title.setObjectName("heading")
    box.addWidget(title)
    hint=QLabel("Choose a starting point or write a request. Only the settings shown below will be applied.")
    hint.setWordWrap(True)
    hint.setObjectName("sub")
    box.addWidget(hint)
    examples=QComboBox()
    examples.addItems(EXAMPLES)
    box.addWidget(examples)
    text=QPlainTextEdit()
    text.setMaximumHeight(85)
    text.setPlainText(initial or EXAMPLES[0])
    examples.currentTextChanged.connect(text.setPlainText)
    box.addWidget(text)
    if w.studio.fields["local_model"].text().strip():
        local=button("Rewrite request with my local model",lambda:rewrite(),"outline")
        local.setToolTip("Sends only this text to your configured server on this PC. Review changes before applying.")
        box.addWidget(local)
        def rewrite():
            from PySide6.QtCore import QEventLoop
            request=text.toPlainText()
            name=w.studio.fields["local_model"].text().strip()
            port=w.studio.fields["model_port"].currentText()
            task=w.studio.task_cls(lambda *_:translate(request,name,port))
            wait=QEventLoop()
            task.finished.connect(wait.quit)
            settings.setText("Waiting for your local model…")
            d.setEnabled(False)
            task.start()
            wait.exec()
            d.setEnabled(True)
            if task.result:
                text.selectAll()
                text.insertPlainText(task.result)
                refresh()
                hint.setText("Review the model’s suggestion. Ctrl+Z in the request box restores your previous text.")
            else:
                refresh()
                hint.setText("The local model could not rewrite the request. Check its name and port under Studio → Automation.")
            task.deleteLater()
    settings=QLabel()
    settings.setTextFormat(Qt.PlainText)
    settings.setWordWrap(True)
    settings.setObjectName("good")
    box.addWidget(settings)
    hint2=QLabel('Use tag "Goal" to match a taught event. Funny includes manual tags and possible laughter. A time limit selects whole cuts.')
    hint2.setWordWrap(True)
    hint2.setObjectName("sub")
    box.addWidget(hint2)
    source=QComboBox()
    if w.records:source.addItem("Current project","current")
    source.addItem("Choose recordings to scan","open")
    source.addItem("Set the recipe for new queue jobs","queue")
    box.addWidget(source)
    row=QHBoxLayout()
    box.addLayout(row)
    export=QCheckBox("Export automatically")
    row.addWidget(export)
    row.addStretch()
    row.addWidget(button("Cancel",d.reject,"flat"))
    ok=button("Apply edit",d.accept,"red")
    row.addWidget(ok)
    def refresh(*_):
        recipe=parse(text.toPlainText())
        summary=describe(recipe)
        valid=recipe["valid"]
        if source.currentData()=="current" and valid:
            prefs={**w.studio.options(),**recipe["settings"]}
            clips=plan(w.records,recipe,prefs)
            summary+=f"\n{len(clips)} matching clips · about {sum(duration(c,prefs) for _,c in clips):.1f} s"
            valid=bool(clips)
        if source.currentData()=="queue":summary+="\nApplies per recording. Clear the recipe under Automation."
        export.setVisible(source.currentData()!="queue")
        settings.setText(summary)
        ok.setEnabled(valid)
    from PySide6.QtCore import QTimer
    timer=QTimer(d)
    timer.setSingleShot(True)
    timer.timeout.connect(refresh)
    def changing():
        ok.setEnabled(False)
        timer.start(160)
    text.textChanged.connect(changing)
    source.currentIndexChanged.connect(refresh)
    refresh()
    if d.exec():
        recipe=parse(text.toPlainText())
        mode=source.currentData()
        if mode=="queue":
            w.studio.fields["recipe"].setText(text.toPlainText().replace("\n"," ")[:450])
            w.studio.open_page(0)
            w.studio.bottom.setText("Auto edit enabled for new jobs · "+describe(recipe))
        elif mode=="current":apply(w,recipe,export.isChecked())
        else:
            from roundsnip import VIDEO_FILTER
            paths,_=QFileDialog.getOpenFileNames(w,"Scan recordings",str(Path.home()/"Videos"),VIDEO_FILTER)
            if paths:
                prefs=w.studio.options()
                prefs.update(recipe["settings"])
                if recipe["game"]!=games.UNIVERSAL:prefs["game"]=recipe["game"]
                if set(recipe["events"])&{"Reaction","Funny"}:prefs["reaction"]=True
                if set(recipe["events"])&{"Clutch","Headshot"}:prefs["deep"]=True
                w.auto_plan=(recipe,export.isChecked())
                w.import_files([Path(x) for x in paths],options=prefs)
    d.deleteLater()

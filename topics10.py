"""On-device publishing copy. Export never grants permission to send a file."""
from pathlib import Path
import hashlib,json,re,threading,os,tempfile
from datetime import datetime

LANGUAGES=["English","Hindi","Hinglish","Odia"]
TONES=["Straightforward","Dramatic","Funny","Professional"]
lock=threading.RLock()
def clean(value,n=70):
    return " ".join(re.sub(r"[<>\x00-\x1f]+"," ",str(value or "")).split())[:n].strip()

def game_name(value):
    g=clean(value,45)
    return "Gameplay" if g.lower() in ("","universal","auto","auto detect","other · sound peaks","mixed","unknown") else g

def theme(c):
    if c.get("montage10"):return "Montage"
    if c.get("uncertain9") or c.get("excluded"):return "Match highlight"
    if c.get("fail"):return "Close call"
    if c.get("funny") or c.get("laugh_candidate"):return "Funny moment"
    event=clean(c.get("event"),40)
    marks=[m for m in c.get("marks",[]) if c.get("start",0)<=m<=c.get("end",float("inf")) and not any(a<=m<b for a,b in c.get("cuts",[]))]
    if c.get("marks") and not marks:return "Match highlight"
    if c.get("confirmed10") and len(marks)==len(c.get("marks",[])):
        if c.get("heads") and len(c.get("marks",[]))==1:return "Headshot"
        if c.get("ace"):return "Ace round"
        if c.get("clutch"):return "Clutch"
        count=c.get("gain10") or len(c.get("marks",[]))
        if count:return str(count)+" elimination"+("s" if count!=1 else "")
    if c.get("template") and not c.get("uncertain9") and not c.get("excluded") and event.lower() not in ("","motion","game hud","hud change","sound","activity"):
        return event
    if c.get("reaction"):return "Live reaction"
    if c.get("tension10"):return "Under pressure"
    if c.get("objective10"):return "Objective play"
    if c.get("round"):return "Round "+clean(c["round"],6)
    if event in ("Goal","Overtake","Save","Discovery","Chase","Jump scare","Conversation","Final lap","Overtime") and not c.get("uncertain9"):return event
    return "Match highlight"

def safe_name(title):
    s=re.sub(r'[\\/:*?"<>|]'," ",title)
    s=" ".join(s.split())[:62].strip(" .")
    return "RS "+(s or "Highlight")

def compose(c,profile,identity="",wide=False,chapters=""):
    g=game_name(c.get("game") or profile.get("game"))
    event=theme(c)
    lang=profile.get("copy_language","English")
    tone=profile.get("copy_tone","Straightforward")
    parts=[clean(c.get(k),24) for k in ("map10","mode10","weapon10") if c.get(k)]
    detail=" · ".join(dict.fromkeys(parts))
    label=event+(" · "+detail if detail else "")
    t=float(c.get("peak") or c.get("start") or 0)
    point=f"{int(t)//60:02d}:{int(t)%60:02d}"
    montage=bool(c.get("montage10"))
    length=max(0,round(c.get("end",0)-c.get("start",0)))
    where=(" · "+str(length)+"s") if length and not montage else ""
    game_tag="#"+re.sub(r"[^\w]","",g)[:28]
    hashtags=list(dict.fromkeys([game_tag if len(game_tag)>1 else "#Gameplay","#Gaming"]+([] if wide or montage else ["#Shorts"])))
    if lang=="Hindi":
        label={"Montage":"बेहतरीन पल","Match highlight":"खेल की झलक","Live reaction":"लाइव प्रतिक्रिया","Funny moment":"मज़ेदार पल","Under pressure":"दबाव का पल","Close call":"बाल-बाल बचे","Objective play":"लक्ष्य की ओर","Rare discovery":"दुर्लभ खोज","Headshot":"हेडशॉट","Clutch":"क्लच","Ace round":"ऐस राउंड","Goal":"गोल","Overtake":"ओवरटेक","Save":"बचाव","Chase":"पीछा","Jump scare":"अचानक डर","Final lap":"आखिरी लैप","Victory":"जीत","Conversation":"बातचीत"}.get(event,event)+(" · "+detail if detail else "")
        label=re.sub(r"^(\d+) eliminations?",r"\1 एलिमिनेशन",label)
        label=re.sub(r"^Round (\d+)",r"राउंड \1",label)
        hooks=["देखिए ये पल","आगे क्या हुआ?","ये क्या हो गया!","मैच की समीक्षा","आप क्या करते?"]
        body=f"{g} के इस वीडियो में देखिए {label}।"
        ask="आपको कौन सा पल सबसे अच्छा लगा?" if montage else "आप इस पल में क्या करते?"
    elif lang=="Odia":
        label={"Montage":"ସ୍ମରଣୀୟ ମୁହୂର୍ତ୍ତ","Match highlight":"ଖେଳର ଝଲକ","Live reaction":"ସିଧା ପ୍ରତିକ୍ରିୟା","Funny moment":"ମଜାଦାର ମୁହୂର୍ତ୍ତ","Chase":"ଗୋଡ଼ାଗୋଡ଼ି","Victory":"ବିଜୟ","Rare discovery":"ବିରଳ ଆବିଷ୍କାର"}.get(event,event)+(" · "+detail if detail else "")
        hooks=["ଏହି ମୁହୂର୍ତ୍ତ ଦେଖନ୍ତୁ","ତା’ପରେ କ’ଣ ହେଲା?","ଆରେ ବାଃ!","ଖେଳ ସମୀକ୍ଷା","ଆପଣ କ’ଣ କରିଥାନ୍ତେ?"]
        body=f"{g} ଖେଳର ଏହି ଦୃଶ୍ୟ ଦେଖନ୍ତୁ — {label}।"
        ask="ଆପଣଙ୍କୁ କେଉଁ ମୁହୂର୍ତ୍ତଟି ସବୁଠୁ ଭଲ ଲାଗିଲା?" if montage else hooks[4]
    elif lang=="Hinglish":
        hooks=["Ye moment dekho","Phir kya hua?","Arre yaar!","Gameplay review","Aap kya karte?"]
        body=f"{g} ka ye moment dekho — {label}."
        ask="Aapka favourite moment kaunsa tha?" if montage else "Aap meri jagah kya karte?"
    else:
        hooks=["Watch this play","What happens next?","Well, that happened","Match review","Your move?"]
        body=f"{g} highlights in one cut." if montage else f"{label} from {g}."
        ask="Which moment would you replay?" if montage else "What would you do here?"
    topic=f"{g} • {label}"
    options=[f"{label} | {g}",f"{hooks[1]} {g} – {label}",f"{hooks[2]} | {g} • {label}",
             f"{g} | {hooks[3]} • {label}",f"{hooks[0]} | {g} • {label}",f"{g} • {label}{where} | {hooks[4]}"]
    first=TONES.index(tone) if tone in TONES else 0
    options.insert(0,options.pop(first))
    options=[clean(v,92) for v in options]
    title=options[0]
    if event=="Match highlight" and not montage and t>0 and tone=="Straightforward":
        title=clean(title,80)+" · "+point
    footer=clean(profile.get("copy_footer"),320)
    channel=clean(profile.get("copy_brand"),48)
    if channel:title=clean(title,97-len(channel))+" | "+channel
    description="\n\n".join(x for x in [body,chapters,ask,footer," ".join(hashtags)] if x)
    tags=list(dict.fromkeys([x.replace(","," ") for x in [g,event,*parts,"gaming","gameplay highlights"] if x]))
    more=[clean(s,96) for s in (f"{g} • {label} | {hooks[1]}",f"{hooks[4]} – {label} ({g})",f"{hooks[3]} | {label} • {g}",f"{label} — {hooks[0]} ({g})",f"{label} | {hooks[2]} • {g}")]
    risk=bool(c.get("uncertain9") or c.get("conflict12") or c.get("excluded") or c.get("recovered12") and not c.get("reviewed"))
    return dict(schema=10,topic=topic,title=title,alternatives=options[1:],description=description,
                canvas12="Montages" if montage else "Landscape clips" if wide else "Vertical clips",
                subtopics=parts,more12=more,community=body+" "+ask,social=label+" · "+g+" "+" ".join(hashtags),
                check12="Verify event before publishing" if risk else "Check wording and thumbnail",
                hashtags=hashtags,tags=tags,game=g,event=event,thumbnail=label[:36],playlist=g+" Highlights",
                filename=safe_name(title)+".mp4",comment=ask,language=lang,tone=tone)

def read(path):
    f=Path(path).with_suffix(".post.json")
    try:
        if f.stat().st_size>60000:return {}
        data=json.loads(f.read_text(encoding="utf8"))
        if (not isinstance(data,dict) or data.get("schema")!=10 or
            not all(isinstance(data.get(k),str) for k in ("topic","title","description","game","event"))):return {}
        for k in ("alternatives","tags","hashtags"):
            if not isinstance(data.get(k),list) or not all(isinstance(v,str) for v in data[k]):return {}
        if not isinstance(data.get("more12",[]),list) or not all(isinstance(v,str) for v in data.get("more12",[])):return {}
        return data
    except (OSError,ValueError,RecursionError):return {}

def formatted(d):
    return "\n\n".join([d["topic"],d["title"],d["description"],"Title options\n"+"\n".join(d["alternatives"]+d.get("more12",[])),
        "Tags\n"+", ".join(d["tags"]),*(k.title()+"\n"+str(d.get(k,"")) for k in ("thumbnail","playlist","comment","community","social","filename"))])+"\n"

def save(path,d,replace=False):
    with lock:
        for ext,data in [(".post.json",json.dumps(d,ensure_ascii=False,indent=2)),(".post.txt",formatted(d))]:
            f=Path(path).with_suffix(ext)
            if not replace:
                try:
                    with f.open("x",encoding="utf8") as stream:stream.write(data)
                except FileExistsError:pass
            else:
                with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",delete=False,dir=f.parent) as t:t.write(data)
                try:os.replace(t.name,f)
                finally:Path(t.name).unlink(missing_ok=True)

def finish(out,c,profile,wide=False,chapters=""):
    if not profile.get("copy10",True):return {}
    out=Path(out)
    d=compose(c,profile,out.stem,wide,chapters)
    with lock:
        # Use generated data for automatic drafts. Never import adjacent text into an unattended upload.
        previous=read(out)
        if not previous:
            history=out.parent/".roundsnip-titles.json"
            try:
                seen=json.loads(history.read_text(encoding="utf8")) if history.stat().st_size<300000 else {}
                if not isinstance(seen,dict):seen={}
            except (ValueError,OSError,RecursionError):seen={}
            if d["title"] in seen and seen[d["title"]]!=out.name:
                base=clean(d["title"],87)
                n=2
                while base+" #"+str(n) in seen:n+=1
                d["title"]=base+" #"+str(n)
                d["filename"]=safe_name(d["title"])+".mp4"
            seen[d["title"]]=out.name
            try:
                with history.open("w",encoding="utf8") as f:json.dump(dict(list(seen.items())[-400:]),f,ensure_ascii=False)
            except OSError:pass
            save(out,d)
        elif previous!=d:
            # A previously reviewed draft remains editable, but requires explicit approval.
            c["delivery_warning"]="Existing copy found. Review the saved text before uploading."
    return d

def chapters(paths,total):
    from studio_media import probe
    labels=[]; t=0.
    for i,p in enumerate(paths[:30]):
        entry=read(p)
        if (not labels or t-labels[-1][0]>=10) and total-t>=10:
            labels.append((int(t),clean(entry.get("event") or f"Clip {i+1}",42)))
        t+=probe(p)["duration"]
    if len(labels)<3:return ""
    return "\n".join(f"{s//60:02d}:{s%60:02d} {label}" for s,label in labels)

def edit_dialog(studio):
    from PySide6.QtWidgets import (QDialog,QFileDialog,QFormLayout,QLineEdit,QPlainTextEdit,QComboBox,
        QPushButton,QLabel,QMessageBox,QApplication)
    path,_=QFileDialog.getOpenFileName(studio,"Select an export",str(studio.win.export_dir or ""),"Videos (*.mp4 *.mkv *.mov *.webm)")
    if not path:return
    current=read(path) or compose({},studio.options(),Path(path).stem)
    d=QDialog(studio)
    if current.get("language") in ("Hindi","Odia"):d.setStyleSheet('QLineEdit,QPlainTextEdit,QComboBox,QAbstractItemView {font-family:"Nirmala UI"}')
    d.setWindowTitle("Post details  /  "+Path(path).name);d.resize(685,510)
    f=QFormLayout(d)
    topic=QLineEdit(current["topic"]);title=QLineEdit(current["title"]);title.setMaxLength(100)
    choices=QComboBox();choices.addItems([current["title"],*current["alternatives"],*current.get("more12",[])]);choices.textActivated.connect(title.setText)
    desc=QPlainTextEdit(current["description"]);tags=QLineEdit(", ".join(current["tags"]))
    f.addRow("Topic",topic);f.addRow("Ideas",choices);f.addRow("Title",title);f.addRow("Description",desc);f.addRow("Tags",tags)
    f.addRow("Playlist",QLabel(clean(current.get("playlist"))))
    status=QLabel("Updates the two local post files only. No upload.");status.setWordWrap(True);f.addRow(status)
    def values():
        return dict(current,topic=topic.text().strip(),title=title.text().strip(),description=desc.toPlainText(),
            tags=[t.strip() for t in tags.text().split(",") if t.strip()],filename=safe_name(title.text())+".mp4")
    def apply():
        try:
            import youtube_api
            youtube_api.metadata(dict(values(),privacy="private"))
            if not topic.text().strip():raise ValueError("Enter a topic.")
            save(path,values(),True);d.accept()
        except (ValueError,OSError) as exc:status.setText(str(exc))
    copy=QPushButton("Copy all");copy.clicked.connect(lambda:QApplication.clipboard().setText(formatted(values())))
    done=QPushButton("Save local details");done.clicked.connect(apply);f.addRow(copy,done);d.exec()

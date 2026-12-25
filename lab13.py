"""Offline evaluation against manually annotated highlight timestamps."""
from pathlib import Path
import json
from PySide6.QtWidgets import QPlainTextEdit,QSpinBox,QFileDialog
import cut13, library12 as lib
from intake import button

def attach(d,tabs):
    from studio12 import pages,label,row,stamp
    box=pages(tabs,"Accuracy")
    head=label("Check a recording against your own timestamps","title")
    box.addWidget(head)
    box.addWidget(label("Select a clip in Highlights or choose an indexed video. Enter one peak time per expected highlight for this game, including missed moments. Use a different recording to check the threshold later."))
    current=label("No recording selected.")
    write=QPlainTextEdit();write.setMaximumHeight(78)
    write.setPlaceholderText("Example    00:18   01:32   03:40   05:17.5")
    tolerance=QSpinBox();tolerance.setRange(1,15);tolerance.setValue(3);tolerance.setSuffix(" s")
    floor=QSpinBox();floor.setRange(0,100);floor.setSpecialValueText("Off")
    output=QPlainTextEdit();output.setReadOnly(True)
    active={}
    def load(path,game=None):
        try:
            r=lib.read(lib.file(path));lib.check(r)
            names={c["game"] for c in r["clips"] if c.get("game")}
            if not game and len(names)>1:raise ValueError("Choose a game under Library and models or use a selected clip.")
            game=game or next(iter(names),d.game.currentText())
            if game in ("Auto detect",""):raise ValueError("Choose the game in Library and models first.")
            if names and game not in names:raise ValueError("Select a game that matches this recording.")
            active.clear();active.update(path=path,row=r,game=game)
            current.setText(game+"   /   "+Path(path).name+"   ·   "+stamp(r["duration"]))
            times=r.get("reference13",{}).get(game,[])
            write.setPlainText("  ".join(str(t) for t in times))
            floor.setValue(cut13.read_settings().get(game,0))
            output.setPlainText("Enter the reference times, then compare. Each prediction can match one event.")
        except (OSError,ValueError,TypeError,KeyError) as exc:
            active.clear();current.setText("No usable recording selected.")
            output.setPlainText("Index the video in Highlights before comparing. "+str(exc))
    def pick():
        path,_=QFileDialog.getOpenFileName(d,"Indexed recording","","Videos (*.mp4 *.mkv *.mov *.avi *.m4v *.webm *.ts)")
        if not path or not lib.is_local(path):return
        load(Path(path),d.game.currentText() if d.game.currentText()!="Auto detect" else None)
    def selected():
        if d.current():load(d.current()[0]["path"],d.current()[1]["game"])
        else:output.setPlainText("Select a clip first or choose a video.")
    def calc():
        if not active:raise ValueError("Select an indexed video first.")
        r=active["row"];g=active["game"]
        refs=cut13.moments(write.toPlainText(),r["duration"])
        if not refs:raise ValueError("Enter at least one expected highlight.")
        cuts=[c for c in r["clips"] if c.get("game")==g]
        a,b,(v,opt)=cut13.evaluate(cuts,refs,tolerance.value(),floor.value())
        return dict(game=g,reference_seconds=refs,tolerance=tolerance.value(),floor=floor.value(),checked=a,
                    threshold_only=b,suggestion=v,projected=opt)
    def compare():
        try:
            r=calc()
            def pct(x):return f"{100*x:.1f}%" if x is not None else "n/a"
            def result(k):
                a=r[k]
                return f'{a["hit"]} matched  ·  {len(a["extra"])} extra  ·  {len(a["missed"])} missed  ·  Precision {pct(a["precision"])}  ·  Recall {pct(a["recall"])}  ·  F1 {pct(a["f1"])}'
            times=lambda k:", ".join(stamp(t) for t in r["checked"][k][:30]) or "None"
            output.setPlainText("Checked clips     "+result("checked")+"\nThreshold only   "+result("threshold_only")+
                "\nMissed   "+times("missed")+"\nExtra   "+times("extra")+
                "\nBest threshold in this sample   "+str(r["suggestion"])+"   ·   F1 "+pct(r["projected"]["f1"])+
                "\nThreshold simulation excludes flagged, recovered and unscored moments. Other selection settings may reduce the final count.")
        except ValueError as e:output.setPlainText(str(e))
    def save():
        if not active:return
        try:
            with lib.lock:
                r=lib.read(lib.file(active["path"]));lib.check(r)
                if r["source"]!=active["row"]["source"]:raise ValueError("Recording changed. Reopen it first.")
                r.setdefault("reference13",{})[active["game"]]=cut13.moments(write.toPlainText(),r["duration"])
                lib.write(r)
            d.note.setText("Reference times saved in this local index.")
        except (OSError,ValueError) as e:d.note.setText(str(e))
    def apply():
        if not active:return
        try:
            cut13.set_threshold(active["game"],floor.value())
            d.note.setText(f'{active["game"]}   ·   Threshold {floor.text()} applies to future scans. Lower scores stay available for review.')
        except (ValueError,OSError) as e:d.note.setText(str(e))
    def export():
        try:
            result=calc()
            path,_=QFileDialog.getSaveFileName(d,"Save results","accuracy.json","JSON (*.json)")
            if path and lib.is_local(path):Path(path).write_text(json.dumps(result,indent=2),encoding="utf8")
        except (OSError,ValueError) as e:output.setPlainText(str(e))
    row(box,current,None,button("Use selected clip",selected,"outline"),button("Choose video…",pick,"outline"))
    box.addWidget(write)
    row(box,label("Time tolerance"),tolerance,label("Evidence threshold"),floor,None,button("Compare",compare,"red"))
    box.addWidget(output,1)
    row(box,button("Save reference",save,"outline"),button("Export results",export,"outline"),None,button("Set game threshold",apply,"outline"))
    tabs.currentChanged.connect(lambda i:selected() if i==4 and not active and d.current() else None)

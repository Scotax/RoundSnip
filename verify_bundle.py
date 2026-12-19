"""Offline smoke test invoked by RoundSnip.exe --check."""
import os,sys,tempfile,traceback,time
from pathlib import Path
os.environ["QT_QPA_PLATFORM"]="offscreen"
def check():
    import clipper,studio_media as m,roundsnip,link_import,cv2,numpy,PySide6,acceleration
    from PySide6.QtCore import QSettings
    from PySide6.QtMultimedia import QMediaPlayer
    from review_player import ReviewPlayer
    root=Path(__file__).resolve().parent
    assert all(Path(mod.__file__).resolve().is_relative_to(root) for mod in [clipper,m,cv2,numpy,PySide6])
    # Windows temp paths can use a short (8.3) spelling of the profile.
    assert Path(sys.executable).resolve().is_relative_to(root)
    assert Path(link_import.command()[0]).resolve().is_relative_to(root)
    with tempfile.TemporaryDirectory() as td:
        d=Path(td)
        engine=clipper._engine()
        assert engine.is_relative_to(root)
        os.environ["ADITOR_ENGINE"]=str(engine)
        clipper.RUNTIME=d
        app=roundsnip.create_app()
        win=roundsnip.RoundSnip(QSettings(str(d/"test.ini"),QSettings.IniFormat))
        win.show()
        win.studio.open_page()
        source=d/"example.mp4"
        m.run([m.FF,"-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=24:duration=2","-f","lavfi","-i","sine=duration=2","-c:v","libx264","-c:a","aac",str(source)])
        doc=clipper.analyze(source,"valorant",hwaccel=False)
        assert doc["game"]=="valorant"
        out=d/"round.mp4"
        m.render_clip(source,m.probe(source),m.Layout(),dict(start=0,end=1.75,marks=[1]),out,engine="CPU")
        assert m.probe(out)["height"]==1920
        detector=cv2.FaceDetectorYN.create(str(root/"models/yunet.onnx"),"",(640,360),.62)
        assert detector is not None
        review=ReviewPlayer(win,[out])
        review.volume.setValue(0)
        review.show()
        end=time.monotonic()+10
        while time.monotonic()<end:
            app.processEvents()
            if not review.screen_view.frame.isNull() and not win.studio.busy_on_close():break
            time.sleep(.02)
        assert not review.screen_view.frame.isNull()
        review.accept()
        win.studio.hide()
        win.close()
        app.processEvents()

if __name__=="__main__":
    try:check()
    except Exception:
        traceback.print_exc(file=sys.stdout or sys.stderr or open(Path(tempfile.gettempdir())/"RoundSnip-check.log","w"))
        sys.exit(1)

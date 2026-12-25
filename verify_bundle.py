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
    runtime=Path(sys.executable).resolve().parent if (root/"runtime.sha256").exists() else root/"runtime"
    assert all(Path(mod.__file__).resolve().is_relative_to(root) for mod in [clipper,m,roundsnip])
    assert all(Path(mod.__file__).resolve().is_relative_to(runtime) for mod in [cv2,numpy,PySide6])
    # Windows temp paths can use a short (8.3) spelling of the profile.
    assert Path(sys.executable).resolve().is_relative_to(runtime)
    import extensions
    if extensions.installed("Links"):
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
        import intelligence,selective,creator9,control9,engine10,autopilot,topics10
        import director,games,intake,scout,workbench,soundtrack,tracks7,studio8,precision,publish,youtube_api
        assert win.publisher is None
        win.youtube()
        assert win.publisher.ui and not win.publisher.rule
        win.publisher.ui.hide()
        youtube_api.write(d/"vault-test.bin",{"test":1})
        assert youtube_api.read(d/"vault-test.bin")=={"test":1}
        assert scout.rating(dict(start=0,end=3,marks=[1]))>0
        assert "13.0" in win.windowTitle()
        import local12,library12,studio12,edit12,cloud12,lab13,cut13,creator13
        assert cut13.compare([8,16],[7,16],2)["hit"]==2
        assert creator13.options({"caption13":"Off"})["captions"] is False
        assert len(games.CATALOG)>=350 and games.detect("Grand Theft Auto VI")=="GTA VI"
        assert len(games.CATALOG)>=154 and win.home_game.findText("BGMI")>=0
        assert director.parse("Best 3 clips")["count"]==3
        assert win.studio.style_data()["roundsnip_style"]==1
        win.studio.open_page()
        source=d/"example.mp4"
        m.run([m.FF,"-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=24:duration=2","-f","lavfi","-i","sine=duration=2","-c:v","libx264","-c:a","aac",str(source)])
        doc=clipper.analyze(source,"valorant",hwaccel=False)
        assert doc["game"]=="valorant"
        out=d/"round.mp4"
        m.render_clip(source,m.probe(source),m.Layout(),dict(start=0,end=1.75,marks=[1]),out,engine="CPU")
        assert m.probe(out)["height"]==1920
        data=topics10.finish(out,dict(game="Rocket League",event="Goal",template=True,start=0,end=1.75,marks=[]),{})
        assert len(data["alternatives"])==5 and "Goal" in data["topic"]
        assert publish.draft(out,None,"test")["title"]==data["title"]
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

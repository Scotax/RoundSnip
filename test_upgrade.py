import os
os.environ["QT_QPA_PLATFORM"]="offscreen"
import tempfile,time,json,unittest,threading
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QSettings
from roundsnip import RoundSnip,create_app,Recording
from studio_media import Layout,Cancelled,highlights,clip_spans
import acceleration,batch,clipper
import automation,editing,signals_hud
from studio_media import FF,probe,run

class Upgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=create_app()

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp=Path(temp.name)
        self.enterContext(patch.dict(os.environ,ADITOR_ENGINE=str(clipper._engine())))
        self.enterContext(patch.object(clipper,"RUNTIME",self.tmp))
        self.win=RoundSnip(QSettings(str(self.tmp/"app.ini"),QSettings.IniFormat))
        self.win.export_dir=self.tmp/"clips"
        self.s=self.win.studio
        self.s.alerts.setChecked(False)
        self.addCleanup(self.finish)

    def wait(self,test,seconds=10):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.app.processEvents()
            if test():return
            time.sleep(.015)
        self.fail(str(self.s.jobs))
    def finish(self):
        self.s.pause()
        self.wait(lambda:not self.s.busy_on_close(),30)
        self.win.close()

    def test_parallel_resume(self):
        files=[self.tmp/(str(i)+".mp4") for i in range(3)]
        for p in files:p.touch()
        self.assertEqual(self.s.enqueue(files+files),3)
        self.s.open_page()
        def scan(j,emit,stop):
            time.sleep(.09)
            return Recording(Path(j["path"]),{},clips=[{}])
        def export(j,emit,stop):
            time.sleep(.23)
            return ["out.mp4"]
        self.s.scan,self.s.export=scan,export
        self.s.start()
        self.wait(lambda:len(self.s.work)==2)
        self.assertEqual([j["state"] for j in batch.load_jobs(self.s.file)],["Waiting"]*3)
        self.s.pause()
        self.wait(lambda:not self.s.work)
        self.s.start()
        self.wait(lambda:self.s.mode=="Stopped")
        self.assertEqual([j["state"] for j in self.s.jobs],["Done"]*3)

    def test_cpu_fallback(self):
        with patch.object(acceleration,"available",return_value=False):
            self.assertEqual(acceleration.pick("ffmpeg","AMD"),"CPU")

    def test_filter_only_shown(self):
        w=self.win
        r=Recording(Path("game.mp4"),dict(duration=90))
        r.clips=[dict(start=0,end=50,marks=[10,11,20,26,42],checked=True),
                 dict(start=60,end=80,marks=[67],checked=True)]
        w.active=r
        w.records=[r]
        with patch.object(w,"seek"):
            w.populate()
            w.filter.setCurrentIndex(5)
            w.only_visible.click()
        self.assertEqual([c["checked"] for c in r.clips],[True,False])
        self.assertEqual(w.export_btn.text(),"Export selected  (1)")

    def test_evidence_preserves_fast_ace(self):
        hits=[10,11.25,13,33,33.5]
        doc=dict(game="valorant",replay=True,video=dict(duration=60),rounds=[dict(start=0,end=46)],
            events=[dict(id=str(t),type="kill",counted=True,t=t) for t in hits])
        data=signals_hud.apply(doc,dict(names=hits,medals=[10,11,13,33],clutches=[43,44]),[0]*600,True)
        clip,=signals_hud.enrich(highlights(data),data)
        self.assertEqual(clip["marks"],hits)
        self.assertTrue(clip["ace"] and clip["clutch"])
        self.assertEqual(len(doc["events"]),5)

    def test_detailed_signals_do_not_turn_sound_alone_into_kills(self):
        doc=dict(events=[],game="valorant",video=dict(duration=50),rounds=[])
        data=signals_hud.apply(doc,dict(medals=[1,2,6,7]),[0,0,300,2000]*120)
        self.assertFalse(data["events"])

    def test_render_failure_retries_without_hardware(self):
        import studio_media as media
        p=clipper.UPSTREAM/"engine/tests/parity/media/knocks.mp4"
        meta=probe(p)
        calls=[]
        real=media.encode
        def fallback(args,*a):
            calls.append(args)
            if "h264_nvenc" in args:raise RuntimeError("Encoder unavailable")
            return real(args,*a)
        with patch.object(acceleration,"disabled",set()),patch.object(acceleration,"last_error",""), \
             patch.object(acceleration,"available",return_value=True),patch.object(media,"encode",side_effect=fallback):
            media.render(p,meta,Layout(),0,1,self.tmp/"test.mp4",engine="NVIDIA")
        self.assertEqual(len(calls),2)
        self.assertIn("libx264",calls[-1])
        self.assertNotIn("-hwaccel",calls[-1])

    def test_watch_settles(self):
        watch=automation.Intake()
        existing=self.tmp/"old.mp4"
        existing.touch()
        self.assertEqual(watch.poll(self.tmp,0),[])
        new=self.tmp/"new.mp4"
        new.write_bytes(b"video")
        with patch("automation.probe",return_value={}):
            self.assertFalse(watch.poll(self.tmp,5))
            new.write_bytes(b"video changes")
            self.assertFalse(watch.poll(self.tmp,40))
            self.assertFalse(watch.poll(self.tmp,69))
            self.assertEqual(watch.poll(self.tmp,70),[new])
            self.assertFalse(watch.poll(self.tmp,100))

    def test_real_pipeline(self):
        files=[self.tmp/"test one.mp4",self.tmp/"test two.mp4"]
        strip=clipper.UPSTREAM/"engine/tests/fixtures/valorant/outlined-player-background.png"
        for file in files:
            run([FF,"-v","error","-loop","1","-framerate","6","-i",str(strip),"-f","lavfi","-i",
                 "sine=frequency=1000","-vf","pad=1920:1080:1316:84","-t","3","-c:v","libx264",
                 "-crf","10","-pix_fmt","yuv420p","-c:a","aac",str(file)])
        self.s.fields["format"].setCurrentText("4:5")
        self.s.fields["thumb"].setChecked(True)
        self.s.fields["zoom"].setChecked(True)
        self.s.fields["wave"].setChecked(True)
        self.s.presets.setEditText("Social")
        self.s.save_preset()
        self.s.fields["format"].setCurrentText("9:16")
        self.s.load_preset()
        self.s.enqueue(files)
        self.s.start()
        self.wait(lambda:self.s.mode=="Stopped",100)
        for j in self.s.jobs:
            self.assertEqual(j["state"],"Done",j)
            out=Path(j["outputs"][0])
            self.assertEqual(probe(out)["height"],1350)
            self.assertTrue(out.with_suffix(".jpg").exists())

    def test_rank_training(self):
        clips=[dict(start=0,end=12,marks=list(range(i)),checked=i>2) for i in range(1,6)]
        self.assertEqual(automation.train(clips),5)
        self.assertGreater(automation.predicted(clips[-1]),automation.predicted(clips[0]))

    def test_protect_round(self):
        doc=dict(video=dict(duration=100),events=[dict(id=str(t),t=t,type="kill",counted=True)
                 for t in (22,59)],rounds=[dict(start=0,end=90)])
        clips=highlights(doc)
        editing.range_edit(clips,doc,[0]*1000,{"silence":True,"approach":True})
        a,b=clip_spans(clips[0])
        self.assertLess(a[0],22)
        self.assertGreater(a[1],22)
        self.assertLess(b[0],59)
        self.assertEqual(b[1],90)

    def test_update_channel(self):
        import updater,io,hashlib
        with self.assertRaises(ValueError):updater.latest("not/a/channel",threading.Event())
        name="RoundSnip-13.1.0-Windows-x64.zip"
        blob=b"test bundle"
        asset={"name":name,"size":len(blob),"browser_download_url":"https://github.com/test/repo/releases/download/v13.1.0/"+name,
               "digest":"sha256:"+hashlib.sha256(blob).hexdigest()}
        def request(value,**kw):
            if isinstance(value,str):
                response=io.BytesIO(blob)
                response.url=value
                return response
            return io.BytesIO(json.dumps(dict(tag_name="v13.1.0",assets=[asset])).encode())
        with patch("updater.urlopen",side_effect=request):
            self.assertEqual(updater.latest("test/repo",threading.Event()).read_bytes(),blob)
            asset["digest"]="sha256:"+"0"*64
            with self.assertRaises(ValueError):updater.latest("test/repo",threading.Event())

    def test_effects_montage(self):
        p=clipper.UPSTREAM/"engine/tests/parity/media/knocks.mp4"
        paths=[]
        for fmt,h in [("1:1",1080),("4:5",1350)]:
            out,_=editing.deliver(p,probe(p),Layout(),dict(start=2,end=5,marks=[2.5,4]),self.tmp,
                        dict(format=fmt,slow=True,zoom=True,thumb=True),None,None)
            self.assertEqual(probe(out)["height"],h)
            # The fixture is 4 fps. A half frame rounds up to 0.125 seconds.
            self.assertAlmostEqual(probe(out)["duration"],3.625,delta=.5/probe(p)["fps"]+.001)
            paths.append(out)
        combined=editing.montage(paths,self.tmp,None)
        self.assertAlmostEqual(probe(combined)["duration"],sum(probe(q)["duration"] for q in paths),delta=.1)

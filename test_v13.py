"""Regression cases for local evaluation, recovery, audio and upload safety."""
import tempfile,threading,unittest,json,os
from pathlib import Path
from unittest.mock import patch
import numpy as np
import clipper,games,precision,cut13,creator13,library12 as lib,publish,youtube_api as api

class Version13(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        self.d=Path(td.name)
        self.enterContext(patch.object(clipper,"RUNTIME",self.d))
        self.stop=threading.Event()
        self.video=self.d/"video.mp4"
        self.video.write_bytes(b"a"*180)
        self.meta=dict(width=640,height=360,duration=60,audio=[])
        self.clip=dict(start=1,end=10,peak=5,marks=[],game="GTA VI",checked=True,detection=85)
    def test_times(self):
        self.assertEqual(cut13.moments("10 00:05.5, 10 01:00:00",4000),[5.5,10,3600])
        for t in ["None","3:60","1:00","-1","0:00.9:04","1e5"]:
            with self.assertRaises(ValueError):cut13.moments(t,60)
    def test_matching(self):
        stats=cut13.compare([2,3,19,49],[3,20,80],2)
        self.assertEqual(stats["hit"],2)
        self.assertEqual(stats["precision"],.5)
        self.assertEqual(stats["recall"],2/3)
        self.assertEqual(stats["missed"],[80])
        self.assertEqual(cut13.compare([8],[8,9],3)["hit"],1)
        self.assertIsNone(cut13.compare([],[],3)["precision"])
    def test_validation(self):
        raw,trial,(suggested,stats)=cut13.evaluate([self.clip,dict(self.clip,peak=22,detection=19)],[5],2,60)
        self.assertEqual(suggested,20)
        self.assertEqual(trial["f1"],1)
        self.assertEqual(raw["precision"],.5)
        self.assertEqual(stats["hit"],1)
    def test_personal_thresholds(self):
        cut13.set_threshold("GTA VI",65)
        self.assertEqual(cut13.read_settings(),{"GTA VI":65})
        self.assertFalse(precision.qualify(dict(self.clip,hold13=90),{}))
        self.assertTrue(precision.qualify(dict(self.clip,hold13=90,reviewed=True),{}))
        cut13.set_threshold("GTA VI",0)
        self.assertFalse(cut13.read_settings())
    def test_keep_reference(self):
        lib.record(self.video,self.meta,[self.clip])
        f=lib.file(self.video)
        r=lib.read(f)
        r["reference13"]={"GTA VI":[5]}
        lib.write(r)
        lib.record(self.video,self.meta,[self.clip])
        self.assertEqual(lib.read(f)["reference13"]["GTA VI"],[5])
        self.video.write_bytes(b"new")
        lib.record(self.video,self.meta,[self.clip])
        self.assertNotIn("reference13",lib.read(f))
    def test_consensus(self):
        self.assertIsNone(cut13.consensus({"A":2,"B":2}))
        self.assertIsNone(cut13.consensus({"A":1}))
        self.assertEqual(cut13.consensus({"A":1,"B":2}),"B")
    def test_temporal(self):
        speed=np.array([0.,1.,1.,0.,0.]);audio=np.array([0.,0.,0.,1.,0.])
        value,label=cut13.sequence(games.profile("GTA VI"),speed,np.zeros(5),audio)
        self.assertGreater(value[2],value[1])
        self.assertFalse(value[0])
        self.assertNotIn("kill",label)
    def test_hostile_cue(self):
        c=dict(self.clip,marks=[6],verified=dict(labels={"Enemy kill":3}))
        cut13.verify(c)
        self.assertTrue(c["conflict12"])
        self.assertFalse(c["checked"])
    def test_dialogue(self):
        c=dict(self.clip,speech="help",verified=dict(static=True))
        cut13.verify(c)
        self.assertTrue(c["checked"])
        c.pop("speech");cut13.verify(c)
        self.assertFalse(c["checked"])
    def test_cache(self):
        f=self.d/"key.rsz"
        data={"rows":[[1,2,3]]*400,"d":[["123",.5,0]]*400,"hits":[],"ignore":[]}
        cut13.save_chunk(f,data)
        self.assertEqual(cut13.read_chunk(f),data)
        self.assertLess(f.stat().st_size,len(json.dumps(data))//4)
        f.write_bytes(f.read_bytes()[:20])
        with self.assertRaises(ValueError):cut13.read_chunk(f)
    def test_static_frames(self):
        frame=bytes(192*108)
        with patch("signals_hud.combine",return_value=iter([frame]*8)),patch("scout.descriptor",return_value=("abc",.5,0)) as fn:
            r=precision.scan_frames(self.video,dict(self.meta,duration=2),games.profile("GTA VI"),self.stop,lambda *_:None,False,"Balanced")
            self.assertEqual(fn.call_count,1)
            self.assertEqual(len(r["rows"]),8)
            self.assertFalse(sum(sum(row) for row in r["rows"]))
    def test_controls(self):
        for mode in ("Quiet","Gaming Shield"):
            options=cut13.resources(dict(power=mode))
            self.assertEqual(options["speed"],"Performance")
            self.assertFalse(options["repair12"])
        self.assertTrue(creator13.options(dict(caption13="Animated + file"))["animated"])
        opts=creator13.options(dict(caption13="Off",captions=True,mute_cues=True,animated=True))
        self.assertFalse(opts["animated"] or opts["captions"] or opts["mute_cues"])
    def test_voice(self):
        fx={}
        creator13.voice(fx,dict(voice13="Second track"))
        with self.assertRaises(ValueError):creator13.balance([],0,{},fx,1)
        stages=[]
        creator13.balance(stages,0,{0:("v","a")},fx,2)
        self.assertIn("sidechaincompress","".join(stages))
    def test_subtitle(self):
        f=self.d/"recording.srt"
        f.write_text("1\n00:00:00,100 --> 00:00:04,100\none two three four five six seven eight\n",encoding="utf8")
        creator13.timed_lines(f,"3")
        text=f.read_text()
        self.assertEqual(text.count("-->"),3)
        self.assertIn("00:00:04,100",text)
        self.assertIn("00:00:00,100",text)
        self.assertIn("eight",text)
    def test_post_warnings(self):
        self.assertTrue(creator13.warnings(dict(title="1v4 clutch",event="Motion")))
        self.assertTrue(creator13.warnings(dict(title="Goal",description="C:\\Folder\\example.mp4")))
        self.assertFalse(creator13.warnings(dict(title="A race",description="#Highlights")))
    def test_resume_approval(self):
        j=publish.draft(self.video,self.clip,"a")
        self.assertNotEqual(creator13.approval(j),creator13.approval(dict(j,privacy="public")))
        with patch("publish.media.probe",return_value=self.meta),patch.object(api,"read",return_value=dict(session="test",id=j["id"],approval13="wrong")),patch.object(api,"refresh",side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError,"approved"):publish.send(j,{},self.d,lambda *_:None,self.stop)
    def test_auto_hold(self):
        j=publish.draft(self.video,self.clip,"a",dict(title="Contact person@example.com"))
        with patch("publish.media.probe",return_value=self.meta),patch.object(api,"refresh",side_effect=AssertionError):
            self.assertEqual(publish.send(j,{},self.d,lambda *_:None,self.stop)["state"],"Draft")
    def test_stop_transfer_on_source_change(self):
        j=publish.draft(self.video,self.clip,"a")
        url=api.API+"/upload/youtube/v3/videos?upload_id=demo"
        def mock(method,url,data,headers):
            self.video.write_bytes(b"changed")
            return 308,{"range":"bytes=0-9"},{}
        with self.assertRaisesRegex(api.ServiceError,"file changed"):
            api.transfer(self.video,j,"dummy",dict(session=url),lambda *_:None,lambda *_:None,self.stop,mock)

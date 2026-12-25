import unittest,threading,tempfile,datetime,time
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import cv2,numpy as np
import engine10 as engine,autopilot as auto,topics10 as topics,creator,youtube_api as api,publish,editing,games,intake,scout,director

class Upgrade10(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.video=Path(folder.name)/"my recording.mp4"
        self.video.write_bytes(b"mock")
        self.clip=dict(game="Rocket League",event="Goal",start=4,end=12,marks=[],peak=8,template=True)
    def test_copy(self):
        for lang in topics.LANGUAGES:
            for tone in topics.TONES:
                info=topics.compose(self.clip,dict(copy_language=lang,copy_tone=tone,copy_brand="Channel"))
                self.assertEqual(len(set(info["alternatives"])),5)
                self.assertIn("Rocket League",info["topic"])
                self.assertNotIn("my recording",info["description"])
                self.assertIn("Channel",info["title"])
                api.metadata(dict(info,privacy="private"))
    def test_safety(self):
        c=dict(self.clip,marks=[1,2,3,4,5],event="Ace",template=False,uncertain9=True,speech="private voice")
        data=topics.compose(c,{})
        self.assertNotIn("Ace",data["title"])
        self.assertNotIn("private voice",str(data))
        self.assertNotIn("#Shorts",topics.compose(c,{},wide=True)["hashtags"])
        self.assertEqual(topics.finish(self.video,c,dict(copy10=False)),{})
        self.assertFalse(self.video.with_suffix(".post.json").exists())
    def test_files(self):
        details=topics.finish(self.video,self.clip,{})
        self.assertEqual(topics.read(self.video),details)
        topics.save(self.video,dict(details,title="My changes"),True)
        topics.finish(self.video,self.clip,{})
        self.assertEqual(topics.read(self.video)["title"],"My changes")
        job=publish.draft(self.video,None,"id")
        self.assertEqual(job["title"],"My changes")
        rule=dict(title="{topic}",description="{title} / {description}")
        job=publish.draft(self.video,dict(self.clip,_copy10=details),"id",rule)
        self.assertEqual(job["title"],details["topic"])
        self.assertNotIn("My changes",str(job))
        self.assertEqual(api.metadata(job)["snippet"]["tags"],details["tags"])
        with self.assertRaises(ValueError):api.metadata(dict(job,tags=["x"*501]))
    def test_digits(self):
        for text in ("0","1","12","25","42","87","100"):
            a=np.zeros((45,94),np.uint8)
            cv2.putText(a,text,(3,35),cv2.FONT_HERSHEY_SIMPLEX,1.35,255,2)
            self.assertEqual(engine.number(a),int(text))
            self.assertEqual(engine.number(255-a),int(text))
        self.assertIsNone(engine.number(np.full((40,40),128,np.uint8)))
        self.assertIsNone(engine.movement([1,None,None,None,None,4]))
    def test_readings(self):
        frame=np.zeros((48,92),np.uint8)
        cv2.putText(frame,"8",(5,35),cv2.FONT_HERSHEY_SIMPLEX,1.35,255,2)
        box=[0.,0.,1.,1.]
        pack=[games.sample(frame,box,"Kill counter"),games.sample(frame,box,"Map Ascent")]
        self.assertEqual(games.matches(frame,pack),{})
        stats={}
        for i in range(4):engine.collect(frame,pack,stats)
        self.assertEqual(stats["Kill counter"],[8]*4)
        self.assertEqual(stats["Map Ascent"],4)
    def test_ownership(self):
        c=dict(self.clip,game="VALORANT",marks=[8])
        test=dict(labels={"My kill":3,"Headshot":3},readings={"Kill counter":[2]*4+[3]*5,"Health value":[83]*4+[15]*5,"Weapon Vandal":4})
        engine.interpret(c,{},test)
        self.assertTrue(c["confirmed10"])
        self.assertEqual(c["weapon10"],"Vandal")
        self.assertTrue(c["tension10"])
        self.assertEqual(topics.theme(c),"Headshot")
        other=dict(self.clip,game="VALORANT",marks=[8])
        engine.interpret(other,{},dict(test,labels={"Teammate kill":3}))
        self.assertTrue(other["uncertain9"])
        self.assertFalse(other.get("confirmed10"))
        blocked=dict(self.clip)
        engine.interpret(blocked,{},dict(test,labels={"Replay":3}))
        self.assertEqual(blocked["excluded"],"Replay")
        overlap=dict(self.clip)
        engine.interpret(overlap,dict(examples=[dict(label="Kill counter",box=[.2,.1,.2,.1])]),test,[.2,.1,.3,.2])
        self.assertNotIn("gain10",overlap)
    def test_reaction(self):
        c=dict(self.clip,end=9)
        levels=[0]*100+[1800]*10+[0]*60
        engine.align(c,levels,None,15)
        self.assertGreater(c["end"],11)
        self.assertTrue(c["reaction"])
        engine.align(c,levels,levels,15)
        self.assertFalse(c.get("reaction"))
    def test_source_subtitles(self):
        srt=self.video.with_suffix(".or.srt")
        srt.write_text("1\n00:00:03,000 --> 00:00:06,000\nଓଡ଼ିଆ\n\n2\n00:00:09,000 --> 00:00:10,500\nHi\n",encoding="utf8")
        result=self.video.with_suffix(".srt")
        editing.source_srt(srt,result,dict(self.clip,cuts=[[6,8]]),False)
        saved=result.read_text(encoding="utf8")
        self.assertIn("00:00:03,000 --> 00:00:04,500",saved)
        self.assertIn("ଓଡ଼ିଆ",saved)
    def test_governor(self):
        self.assertTrue(auto.cooling("GPU 89°C",False))
        self.assertFalse(auto.cooling("",True))
        self.assertTrue(auto.cooling("80°C",True))
        self.assertFalse(auto.cooling("76°C",True))
        self.assertEqual(auto.config(dict(power="Maximum Accuracy"))["precision"],"Precision")
        self.assertEqual(auto.config(dict(power="Battery Saver"),True)["speed"],"Performance")
    def test_schedule(self):
        start=int(datetime.datetime(2032,3,12,14).timestamp())
        rule=dict(first10=start,gap10=45,daily10=2,channel="x")
        now=start-3600
        jobs=[]
        for hour,minute,day in [(14,0,12),(14,45,12),(14,0,13)]:
            t=auto.next_release(rule,jobs,now)
            self.assertEqual(datetime.datetime.fromtimestamp(t),datetime.datetime(2032,3,day,hour,minute))
            jobs.append(dict(publish=t,channel="x"))
        self.assertEqual(auto.next_release({},jobs,now),0)
    def test_collect(self):
        with patch.object(intake,"download",return_value=dict(path=str(self.video))) as get:
            files,skipped=auto.collect([self.video],["https://youtu.be/abcdefghijk"],self.video.parent,dict(sections9=True),lambda *_:None,threading.Event())
            self.assertEqual((len(files),skipped),(1,0))
            self.assertFalse(get.call_args.args[0]["options"]["sections9"])
        self.assertEqual(auto.original_time([(3,5),(10,12)],3),11)
    def test_one_total(self):
        recordings=[SimpleNamespace(path=Path(str(i)),profile={},clips=[dict(self.clip,score=i,checked=True)]) for i in range(12)]
        recipe=director.parse("Best 5 varied highlights")
        recipe["count"]=5
        self.assertEqual(len(director.plan(recordings,recipe,{})),5)
    def test_neighbors(self):
        reviews={i:dict(vector10=engine.vector(self.clip),verdict="Good",game=self.clip["game"]) for i in range(6)}
        models=engine.train(reviews)
        self.assertGreater(engine.predict(self.clip,models),0)
        self.assertEqual(engine.predict(dict(self.clip,game="Other"),models),0)
    def test_probe_cache(self):
        import studio_media as m
        with patch.object(m,"_probe",return_value={"audio":["track"]}) as probe:
            m.probe(self.video)["audio"].clear()
            self.assertEqual(m.probe(self.video)["audio"],["track"])
            self.video.write_bytes(b"new recording")
            m.probe(self.video)
            self.assertEqual(probe.call_count,2)

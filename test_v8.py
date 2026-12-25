from pathlib import Path
import tempfile,threading,unittest,json,time,os
from unittest.mock import patch
import numpy as np
import clipper,editing,finishing,games,director,scout,soundtrack,studio_media as m,roundsnip as rs,link_import
import studio8,precision,intake
class V8(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=rs.create_app()
    def setUp(self):
        temp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.tmp=Path(temp.name)
        self.enterContext(patch.object(clipper,"RUNTIME",self.tmp))
        self.stop=threading.Event()
    def test_catalog(self):
        print("Games",len(games.CATALOG),"zones",len(precision.ZONES))
        self.assertGreater(len(games.CATALOG),125)
        for name in precision.ZONES:
            x,y,w,h=precision.ZONES[name]
            self.assertTrue(0<=x<x+w<=1.00001 and 0<=y<y+h<=1.00001,name)
        self.assertEqual(games.detect("my match in Fortnite 04"),"Fortnite")
    def test_examples(self):
        clip=dict(start=0,end=20,peak=15,marks=[],hud_strength=.7,sound_strength=.6)
        precision.verify(None,{"duration":20},{},[clip],{"blocked":[(15.5,"Spectating")]},self.stop,lambda *_:None)
        self.assertEqual(precision.evidence(clip),0)
        self.assertFalse(precision.qualify(clip,{}))
        clip.pop("excluded")
        before=precision.evidence(clip)
        check=dict(labels={"Victory":4},sustained=9,blank=0,static=False,zoned=3)
        with patch.object(precision,"check_window",return_value=check):
            precision.verify(None,{"duration":20},{},[clip],{},self.stop,lambda *_:None)
        self.assertGreater(precision.evidence(clip),before)
        self.assertEqual(clip["event"],"Victory")
        self.assertFalse(precision.qualify(dict(clip,detection=32),dict(evidence_floor="60")))
    def test_cut(self):
        clip=dict(start=0,end=20,peak=15,marks=[],cuts=[[1,5]])
        precision.story(clip,dict(cut_mode="Instant"),30,[],[])
        self.assertEqual((clip["start"],clip["end"],clip["cuts"]),(12.5,17.5,[]))
        precision.story(clip,dict(cut_mode="Story"),17,[(4,"go")],[1]*170)
        self.assertTrue(0<=clip["start"]<15<clip["end"]<=17)
    def test_model_snapshot(self):
        items=[dict(start=0,end=4,marks=[1],checked=bool(i%2),heads=i%2,feedback="Excellent" if i%2 else "Wrong detection") for i in range(8)]
        first=scout.train("Pro",items)
        second=scout.train("Pro",items)
        self.assertEqual(first,json.loads(scout.model_path("Pro").with_suffix(".previous").read_text(encoding="utf8")))
        self.assertEqual(second["count"],16)
    def test_links(self):
        self.assertEqual(link_import.parse_link("twitch.tv/videos/123456").site,"Twitch")
        for bad in ["twitch.tv/videos/latest","twitch.tv.fake.com/videos/12345","twitch.tv/abc"]:
            with self.assertRaises(ValueError):link_import.parse_link(bad)
        with patch.object(link_import,"command",return_value=["exe","--no-playlist","a","b"]),patch.object(link_import,"lines",return_value=[
                '{"id":"a1234567890"}','{"id":"a1234567890"}','{"id":"z1234567890","live_status":"is_live"}']) as lines:
            self.assertEqual(len(intake.children("youtube.com/@demo",self.stop,archive=True)),1)
            self.assertIn("1000",lines.call_args.args[0])
    def test_layers(self):
        src=self.tmp/"test.mp4"
        voice=self.tmp/"click.wav"
        m.run([m.FF,"-v","error","-f","lavfi","-i","testsrc2=size=480x270:rate=15:duration=3","-f","lavfi","-i","sine=duration=3","-c:v","libx264","-c:a","aac",str(src)])
        m.run([m.FF,"-v","error","-f","lavfi","-i","sine=duration=1",str(voice)])
        rows=[dict(kind=k,source=str(name),start=.1,end=1.75,x=2,y=12,x2=42,y2=30,gain=20,size=25) for k,name in zip(studio8.KINDS,[src,"Test",voice,""])]
        c=dict(start=0,end=1.9,marks=[.8],peak=.8,focus=.6,verified={"track":[.6,.48,.3,.66,.5]},checked=True,layers=rows)
        with self.assertRaises(ValueError):studio8.check_layers([dict(rows[0],gain=float("nan"))])
        profile=dict(smartframe=True,format="1:1")
        result,_=editing.deliver(src,m.probe(src),m.Layout(),c,self.tmp,profile,None,self.stop)
        self.assertTrue(m.probe(result)["audio"])
        self.assertIn("1080",studio8.inspect_media(result,self.stop))
        result.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:01,800\nword\n",encoding="utf-8")
        mute=studio8.mute_cues(result,"word",self.stop,None)
        self.assertNotEqual(mute,result)
        self.assertTrue(m.probe(mute)["audio"])
        self.assertEqual(studio8.mute_cues(result,"no",self.stop,None),result)

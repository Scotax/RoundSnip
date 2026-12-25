"""Regression checks for 4.0. Source media comes from local fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest,threading,zipfile
from unittest.mock import patch
import numpy as np
import clipper,creator,editing,insights,workspace,extensions,studio_media,signals_hud
from roundsnip import Recording

class V4(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp=Path(d.name)
        self.enterContext(patch.object(clipper,"RUNTIME",self.tmp))
        self.stop=threading.Event()
        self.video=clipper.UPSTREAM/"engine/tests/parity/media/knocks.mp4"

    def test_story(self):
        c=dict(start=0,end=61,marks=[8,31,46],cuts=[(11,21)],full_round=True)
        cut=creator.story_cut(c,creator.STYLES["Story"])
        self.assertLess(studio_media.clip_length(cut),30)
        self.assertEqual(cut["end"],61)
        self.assertEqual(c["cuts"],[(11,21)])
        for t in c["marks"]:self.assertTrue(any(a<t<b for a,b in studio_media.clip_spans(cut)))

    def test_selection(self):
        clips=[dict(start=t,end=t+25,rank=r,marks=[],checked=True) for t,r in [(0,1),(2,5),(26,4),(60,2)]]
        insights.select(clips,"Under 60 s")
        self.assertEqual([x["rank"] for x in clips if x["checked"]],[5,4])

    def test_duels_and_noise(self):
        self.assertEqual(insights.duel([(2,1,3),(2.25,1,3),(2.5,1,3)],1,5),3)
        self.assertEqual(insights.duel([(2,1,4),(2.25,2,4),(2.5,1,4)],1,5),0)
        patch=np.zeros((46,260),np.uint8)
        patch[:,:104]=np.random.default_rng(2).integers(0,255,size=(46,104),dtype=np.uint8)
        self.assertEqual(insights.alive(patch),2)
        c=dict(start=0,end=9,marks=[3])
        levels=[12]*90
        levels[40]=32000
        insights.reactions([c],levels)
        self.assertFalse(c["reaction"])
        levels[44:49]=[2300]*5
        insights.reactions([c],levels)
        self.assertTrue(c["reaction"])

    def test_fail_candidates_stay_unchecked(self):
        levels=[0]*120+[5000]*5+[0]*60
        death=dict(type="death",t=13)
        clip,=insights.missed_plays(dict(events=[death]),levels,18)
        self.assertFalse(clip["checked"])
        self.assertFalse(insights.missed_plays(dict(events=[death,dict(type="kill",t=12,counted=True)]),levels,18))

    def test_games(self):
        for game in insights.GAMES:
            clips=insights.highlights(game,[],[0]*50+[40]*2+[0]*55,55)
            self.assertTrue(clips)
            self.assertEqual(clips[0]["marks"],[])
            self.assertEqual(insights.highlights(game,[0]*100,[0]*20,10),[])

    def test_extension_refuses_wrong_content(self):
        with zipfile.ZipFile(self.tmp/"fake.zip","w") as archive:
            archive.writestr("models/ggml-tiny.bin",b"invalid")
        with self.assertRaises(ValueError):extensions.install(self.tmp/"fake.zip",self.stop)

    def test_cleanup_ignores_projects(self):
        path=self.tmp/"tracking"
        path.mkdir()
        (path/("a"*64+".json")).write_text("test")
        (path/"manual.json").write_text("personal")
        insights.cleanup(0,True)
        self.assertEqual(len(list(path.iterdir())),1)
        self.assertTrue((path/"manual.json").exists())

    def test_restore_and_invalidate(self):
        r=Recording(self.video,studio_media.probe(self.video))
        r.clips=[dict(start=.1,end=2,marks=[1],favorite=True,checked=False)]
        r.layout.zoom=128
        file=self.tmp/"match.roundsnip"
        data=workspace.session([r],{},0,False)
        workspace.batch.atomic(file,data)
        _,records=workspace.recover(file,self.stop)
        self.assertEqual(records[0].layout.zoom,128)
        self.assertEqual(records[0].clips,r.clips)
        data["records"][0]["source"][1]+=1
        workspace.batch.atomic(file,data)
        with self.assertRaises(ValueError):workspace.recover(file,self.stop)

    def test_ass_cues(self):
        script=creator.karaoke("1\n00:00:01,120 --> 00:00:02,250\nHello {\\i1} test\n",1920)
        self.assertIn(r"\kf",script)
        self.assertNotIn(r"\i1",script)
        self.assertIn("0:00:01.12,0:00:02.25",script)

    def test_compatible_requires_extradata_match(self):
        def cfg(h):return dict(signature=[dict(codec_name="h264",extradata_hash=h)])
        self.assertTrue(editing.compatible([cfg("a"),cfg("a")]))
        self.assertFalse(editing.compatible([cfg("a"),cfg("b")]))

    def test_animation_and_duck(self):
        src=self.tmp/"sample.mp4"
        studio_media.run([studio_media.FF,"-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=12:duration=2",
            "-f","lavfi","-i","sine=duration=2","-map","0:v","-map","1:a","-map","1:a",
            "-c:v","libx264","-c:a","aac",str(src)])
        info=studio_media.probe(src)
        signals=signals_hud.inspect_hud(src,info,"",self.stop,lambda *_:None)
        self.assertEqual(len(signals["teams"]),8)
        with patch.object(signals_hud,"blocks",side_effect=AssertionError("Expected cached audio")):
            self.assertGreaterEqual(len(signals_hud.waveform(src,info)),19)
        c=dict(start=0,end=2,marks=[.6,1],checked=True)
        profile=dict(creator.STYLES["Story"],brand="Studio",blur=True,format="1:1")
        out,made=editing.deliver(src,studio_media.probe(src),studio_media.Layout(mic=1),c,self.tmp,profile,None,self.stop)
        self.assertTrue(made)
        out.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:01,500\nTest clip\n")
        subtitled=creator.animate(out,self.stop,None)
        self.assertEqual(studio_media.probe(subtitled)["width"],1080)
        result=insights.proxy(src,studio_media.probe(src),self.tmp,"Performance",self.stop,lambda *_:None)
        self.assertEqual(len(studio_media.probe(result)["audio"]),2)

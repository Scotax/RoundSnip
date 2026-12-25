from pathlib import Path
import tempfile,threading,unittest,json,time,os
from unittest.mock import patch
import numpy as np
import clipper,editing,finishing,games,director,scout,soundtrack,studio_media as m,roundsnip as rs,link_import
class V7(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=rs.create_app()
    def setUp(self):
        temp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.tmp=Path(temp.name)
        self.enterContext(patch.object(clipper,"RUNTIME",self.tmp))
        self.stop=threading.Event()
    def test_scoring(self):
        a=dict(start=0,end=6,marks=[1],checked=True)
        b=dict(a,marks=[1,2,3,4,5],heads=2,reaction=True,opponents=4)
        self.assertGreater(scout.rating(b),scout.rating(a))
        self.assertLessEqual(b["score"],100)
        self.assertTrue("Reaction" in b["why"])
        self.assertTrue(scout.duplicate(a,b,True))
        self.assertFalse(scout.duplicate(a,b,False))
        self.assertTrue(scout.duplicate(dict(a,fingerprint="1"*80),dict(b,fingerprint="1"*79+"2"),False))
    def test_profiles(self):
        c=[dict(start=i,end=i+7,marks=[i+2],checked=i%2==0,heads=i%2) for i in range(10)]
        model=scout.train("abc",c)
        self.assertEqual(model,scout.read_model("AbC"))
        self.assertEqual(scout.read_model("x"),{})
        scout.personal(c[0],model)
        scout.personal(c[1],model)
        self.assertGreater(c[0]["preference"],c[1]["preference"])
        with self.assertRaises(ValueError):scout.validate(dict(model,weights=[float("nan")]*16))
    def test_command(self):
        r=rs.Recording(self.tmp/"a.mp4",{},profile={"game":"VALORANT"})
        c=dict(start=0,end=5,marks=[1,2,3],score=81,speech="No way!")
        r.clips=[c,dict(c,score=65),dict(c,marks=[1]),dict(c,speech="a")]
        query=director.parse('Top 3 VALORANT clips with at least 3 kills and score above 70 where she says "no way"')
        self.assertEqual(query["kills"],3)
        self.assertEqual(director.parse("Best 10 clips with at least three kills")["kills"],3)
        self.assertEqual(query["floor"],70)
        self.assertEqual(director.plan([r],query,{}),[(r,c)])
    def test_srt(self):
        p=self.tmp/"a.srt"
        p.write_text("1\n00:00:01,200 --> 00:00:03,000\nNo way HAHA!\n")
        c=dict(start=0,end=5,marks=[1])
        scout.listen(c,[],scout.words(p))
        self.assertTrue(c["reaction"] and c["laugh_candidate"])
        finishing.redact(p,"no way")
        self.assertNotIn("No way",p.read_text(encoding="utf-8"))
    def test_section(self):
        self.assertEqual(link_import.section("02:01-00:04:02"),(121,242))
        for value in ("2:60-4:02","1-0","-2-42","abc"):
            with self.assertRaises(ValueError):link_import.section(value)
    def test_render(self):
        src=self.tmp/"test.mp4"
        voice=self.tmp/"click.wav"
        m.run([m.FF,"-v","error","-f","lavfi","-i","testsrc2=size=480x270:rate=15:duration=4","-f","lavfi","-i","sine=duration=4","-c:v","libx264","-c:a","aac",str(src)])
        m.run([m.FF,"-v","error","-f","lavfi","-i","aevalsrc=if(lt(mod(t\\,0.5)\\,0.04)\\,sin(440*2*PI*t)\\,0):d=5",str(voice)])
        period,phase=soundtrack.grid(voice,self.stop)
        self.assertAlmostEqual(period,.5,delta=.03)
        c=dict(start=0,end=1.88,marks=[.8],focus=.55,checked=True)
        p=dict(privacy="Upper right",denoise=True,smooth=True,zoom=True,smartframe=True)
        result,_=editing.deliver(src,m.probe(src),m.Layout(),c,self.tmp,p,None,self.stop)
        self.assertEqual(m.probe(result)["height"],1920)
        mix=dict(beat=True,music=str(voice),narration=str(voice),voice_delay=".2",voice_gain="50%")
        out=editing.montage([result,result],self.tmp,self.stop,profile=mix)
        self.assertTrue(m.probe(out)["audio"])
        self.assertGreater(m.probe(out)["duration"],3)
    def test_scout(self):
        path=clipper.UPSTREAM/"engine/tests/parity/media/knocks.mp4"
        meta=m.probe(path)
        self.assertFalse(games.scan(path,meta,games.profile("Universal"),self.stop,lambda *_:None)[0])
        path=self.tmp/"action.mp4"
        # A continuously moving test chart has no standout moment. Add a localized
        # action burst at a known time and check that the scan actually finds it.
        m.run([m.FF,"-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=24:duration=12",
               "-vf","drawbox=x=150:y=72:w=340:h=186:color=white:t=fill:enable='between(t,5,7)*lt(mod(t,0.5),0.25)'",
               "-c:v","libx264","-preset","ultrafast",str(path)])
        meta=m.probe(path)
        for n in range(2):
            begin=time.perf_counter()
            cuts,audio=games.scan(path,meta,games.profile("Universal"),self.stop,lambda *_:None)
            print("Pass",n,"seconds",round(time.perf_counter()-begin,4),"source",meta["duration"],"suggestions",len(cuts))
        self.assertTrue(cuts)
        self.assertTrue(4.75<=cuts[0]["peak"]<=7.25,cuts)
        self.assertTrue(all("reviewed_frames" in c and 0<=c["start"]<c["end"]<=meta["duration"] for c in cuts))

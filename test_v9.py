from pathlib import Path
import unittest,json,threading,tempfile,time,copy,os
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np,cv2
import intelligence as intel,precision,games,clipper,studio_media as m,roundsnip as rs,studio8
import selective,creator9,publish,batch,link_import as links,editing,director,creator,extensions,control9,intake

class V9(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=rs.create_app()
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.stop=threading.Event()
        self.enterContext(patch.object(clipper,"RUNTIME",self.root))
    def test_shift_and_group(self):
        cuts=[dict(start=10,end=17,peak=14,cuts=[[11,12]],marks=[13]),dict(start=18,end=20),dict(start=41,end=45)]
        self.assertEqual(selective.spans(cuts,46),[[8,22,[0,1]],[39,46,[2]]])
        local=selective.shifted(cuts[0],8)
        self.assertEqual((local["start"],local["marks"],local["cuts"]),(2,[5],[(3,4)]))
        self.assertEqual(cuts[0]["start"],10)
        self.assertEqual(selective.scheduled(dict(day_limit="2M",bandwidth="20M"),16)["bandwidth"],"2M")
        self.assertFalse(selective.enabled(dict(sections9=True,window="1-10")))
    def test_proxy_render(self):
        source=self.root/"source.mp4"
        piece=self.root/"piece.mp4"
        m.run([m.FF,"-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=20:duration=10","-c:v","libx264","-preset","ultrafast",str(source)])
        m.run([m.FF,"-v","error","-ss","2","-i",str(source),"-t","6","-c:v","libx264","-preset","ultrafast",str(piece)])
        r=SimpleNamespace(clips=[dict(start=4,end=6,marks=[5])],path=source,meta=m.probe(source))
        with patch.object(links,"import_link",return_value=SimpleNamespace(path=piece)) as fetch:
            data=selective.acquire(dict(options={},url="https://youtu.be/abcdefghijk"),r,lambda *_:None,self.stop)
            self.assertEqual(fetch.call_args.kwargs["options"]["window"],"2-8")
            self.assertEqual(data[0][2]["marks"],[3])
            with patch.object(selective,"compare",return_value=False),self.assertRaises(ValueError):
                selective.acquire(dict(options={},url="example"),r,lambda *_:None,self.stop)
        with patch.object(links,"import_link",return_value=SimpleNamespace(path=source,channel="x",date="20261017",site="Example",title="Clip")) as provider:
            result=intake.download(dict(url="a",dest=str(self.root),options=dict(sections9=True,quality="1080p")),lambda *_:None,self.stop)
            self.assertTrue(result["proxy9"])
            self.assertEqual(provider.call_args.kwargs["options"]["quality"],"480p")
    def test_reaction_tail(self):
        clip=dict(start=0,end=13,marks=[9],speech="अरे भाई!")
        intel.context(clip,[44]*152+[2600]*14+[20]*60,[],22,dict(reaction=True))
        self.assertGreater(clip["end"],16)
        self.assertIn("Surprise",clip["cue"])
        intel.context(clip,[],[(16,19)],22,dict(speech=True))
        self.assertGreater(clip["end"],19)
    def test_changes_and_blocks(self):
        p=games.profile("Universal")
        first=np.random.default_rng(1).integers(32,224,(270,480),dtype=np.uint8)
        second=np.random.default_rng(2).integers(32,224,(270,480),dtype=np.uint8)
        profiles={}
        for name,frame in [("Fortnite",first),("Minecraft",second)]:
            pack=games.profile(name)
            pack["examples"].append(games.sample(frame,[.12,.34,.24,.22],"Game HUD"))
            profiles[name]=pack
        path=self.root/"example.mov"
        path.touch()
        with patch.object(games,"installed",return_value=profiles),patch.object(intel.hud,"blocks",return_value=[f.tobytes() for f in (first,first,second,first,second,second)]):
            result=intel.switches(path,dict(duration=18,width=480,height=270),self.stop,lambda *_:None)
        self.assertEqual(result,[[0,"Fortnite"],[12,"Minecraft"]])
        self.assertIn("Teammate kill",precision.IGNORE)
        self.assertFalse(precision.qualify(dict(uncertain9=True),{}))
        self.assertFalse(precision.qualify(dict(excluded="Watching video"),{}))
        with self.assertRaises(ValueError):games.download_pack("https://other.invalid/example.json",self.stop)
    def test_personal_history(self):
        r=SimpleNamespace(path=self.root/"game.mp4",source_id=[123],profile={"game":"CS2"})
        for i,t in enumerate(["Good","Wrong detection","Missed event","Duplicate"]):
            intel.record(r,dict(start=i,end=i+10,marks=[],feedback=t))
        self.assertEqual(intel.tally(intel.ledger())["CS2"],[1,1,1,1])
    def test_director(self):
        recipe=director.parse("Best 10 highlights. Include clutches, funny reactions and headshots. 30-second vertical shorts with animated captions. Upload privately to YouTube.")
        self.assertTrue(recipe["any_event"])
        self.assertEqual(recipe["settings"]["duration9"],"30 s")
        self.assertEqual(recipe["budget"],0)
        self.assertTrue(recipe["wants_youtube"])
        self.assertEqual(len(list(intel.variants(dict(variants9="Square and landscape")))),2)
        cut=creator.story_cut(dict(start=0,end=110,marks=[72]),recipe["settings"])
        self.assertLessEqual(m.clip_length(cut),30)
        self.assertIn(72,m.clip_marks(cut))
    def test_vision(self):
        clip=dict(start=0,end=9,marks=[4],game="CS2")
        with patch("http.client.HTTPConnection") as client,patch.object(m,"snapshot",return_value=b"data"):
            conn=client.return_value
            response=conn.getresponse.return_value
            response.status=200
            for event,expected in [("Teammate kill","Teammate kill"),("Unverified answer","Unknown")]:
                response.read.return_value=json.dumps({"choices":[dict(message=dict(content=json.dumps(dict(event=event))))]})
                self.assertEqual(intel.vision_check(None,clip,"demo","1234",self.stop),expected)
            self.assertEqual(client.call_args.args[:2],("127.0.0.1",1234))
            self.assertEqual(len(json.loads(conn.request.call_args.args[2])["messages"][0]["content"]),4)
            with self.assertRaises(ValueError):intel.vision_check(None,clip,"demo","9090",self.stop)

    def test_playlist(self):
        with patch.object(creator9,"request",return_value={"items":[]}) as remote:
            creator9.insert("mock","playlist1","video1")
            self.assertEqual(remote.call_count,2)
        with patch.object(creator9,"request",return_value={"items":[{"id":"item"}]}) as remote:
            creator9.insert("mock","playlist1","video1")
            self.assertEqual(remote.call_count,1)
        report=dict(columnHeaders=[dict(name=n) for n in ["video","views","comments","likes","averageViewPercentage"]],rows=[["abc",42,3,5,74]])
        with patch.object(creator9,"request",return_value=report):
            result=creator9.reports("mock",[dict(video="abc",title="Trial",privacy="private")])
        self.assertIn("42 views",result[-1])
        self.assertIn("74.0%",result[-1])
    def test_hold(self):
        path=self.root/"file.mp4"
        path.write_bytes(b"test")
        manual=publish.draft(path,None,"id")
        self.assertEqual(manual["title"],"file")
        job=publish.draft(path,dict(marks=[],game="CS2",detection=24),"id",dict(mode="Automatic",hold=True,brand="{game} clips"))
        self.assertIn("CS2 clips",job["title"])
        with patch.object(m,"probe",return_value=dict(duration=15)),patch.object(creator9.api,"refresh",side_effect=AssertionError("No network")):
            result=publish.send(job,{},self.root,lambda *_:None,self.stop)
        self.assertEqual(result["state"],"Draft")
        self.assertTrue(creator9.similar(["ff"*14]*4,["ef"*14]+["ff"*14]*3))
        self.assertFalse(creator9.similar([""]*4,[""]*4))
    def test_queue_pages(self):
        w=rs.RoundSnip(rs.QSettings(str(self.root/"settings.ini"),rs.QSettings.IniFormat))
        s=w.studio
        try:
            urls=[f"https://youtu.be/v{i:010d}" for i in range(234)]
            self.assertEqual(intake.add(s,urls*2),234)
            s.refresh()
            self.assertEqual(s.list.count(),100)
            s.page_jobs(2)
            self.assertEqual(s.list.count(),34)
            s.list.setCurrentRow(2)
            self.assertIs(s.selected(),s.jobs[202])
            s.prioritize()
            self.assertTrue(s.jobs[0]["url"].endswith("v0000000202"))
            s.fields["workspace9"].setCurrentText("Focus")
            self.assertTrue(w.rail.parentWidget().isHidden())
            w.youtube()
            self.assertEqual(w.publisher.ui.tabs.count(),5)
            self.assertFalse(w.publisher.ui.read9.isChecked())
            self.assertFalse(w.publisher.ui.write9.isChecked())
            w.publisher.ui.hide()
        finally:
            limit=time.time()+40
            while s.busy_on_close() and time.time()<limit:
                self.app.processEvents()
                time.sleep(.02)
            w.close()
            self.app.processEvents()

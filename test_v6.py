"""Release checks for link queues, profile matching, local planning and export."""
from pathlib import Path
import json,tempfile,threading,time,unittest,os,shutil
from unittest.mock import patch
import numpy as np
os.environ["QT_QPA_PLATFORM"]="offscreen"
from PySide6.QtCore import QSettings
import clipper,roundsnip as rs,studio_media as m,link_import as links
import director,editing,games,intake,batch,finishing
YT="https://youtu.be/abcdefghijk"
KICK="https://kick.com/example/videos/12345"
PLAY="https://www.youtube.com/playlist?list=PLtesting1"

class Next(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=rs.create_app()
    def setUp(self):
        temp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.tmp=Path(temp.name)
        self.enterContext(patch.object(clipper,"RUNTIME",self.tmp))
        self.stop=threading.Event()
        self.sample=clipper.UPSTREAM/"engine/tests/parity/media/knocks.mp4"
    def wait(self,test,limit=45):
        start=time.monotonic()
        while time.monotonic()-start<limit:
            self.app.processEvents()
            if test():return
            time.sleep(.01)
        self.fail(getattr(self,"studio",None) and self.studio.jobs)
    def setup_ui(self):
        self.win=rs.RoundSnip(QSettings(str(self.tmp/"qa.ini"),QSettings.IniFormat))
        self.win.export_dir=self.tmp/"out"
        self.studio=self.win.studio
        self.studio.alerts.setChecked(False)
        self.addCleanup(self.close_ui)
        return self.studio
    def close_ui(self):
        self.studio.pause()
        self.wait(lambda:not self.studio.busy_on_close(),20)
        self.win.close()
    def test_safe_style(self):
        s=self.setup_ui()
        s.set_options({"grade":"Vivid","brand":"private","music":"C:/some/private/song.mp3"})
        style=s.style_data()
        self.assertNotIn("private",json.dumps(style))
        self.assertEqual(s.style_data(style)["grade"],"Vivid")
        for key,value in [("music","file.wav"),("grade","bad"),("story","oops"),("recipe","Top 2")]:
            with self.assertRaises(ValueError):s.style_data({"roundsnip_style":1,"settings":{key:value}})
        with patch.object(batch.QMessageBox,"information") as msg:
            s.storage()
            self.assertIn("Detector caches",msg.call_args.args[2])
        self.assertTrue(director.matches({"event":"Ace"},"Ace"))
        self.assertTrue(director.matches({"also":["Clutch"]},"Clutch"))
    def test_bulk(self):
        urls,dups,bad=intake.parse_many("url\n"+YT+","+KICK+"\nhttps://youtube.com/shorts/abcdefghijk\n"+PLAY+"\nhttps://unsupported.invalid")
        self.assertEqual((len(urls),dups,len(bad)),(3,1,1))
        self.assertEqual(len(intake.parse_many(" ".join("youtu.be/"+str(n).zfill(11) for n in range(200)))[0]),200)
        self.assertFalse(intake.parse_many("https://kick.com.example.com/u/videos/123")[0])
        for url in ("file:///a","https://a@youtube.com/@abc","example.com/@name","https://www.youtube.com@bad.com/@abc"):
            with self.assertRaises(ValueError):intake.collection(url,True)
    def test_playlist(self):
        rows=[json.dumps(r) for r in [dict(id="abcdefghijk"),dict(id="abcdefghijk"),dict(id="23456789012",is_live=True,live_status="is_live"),dict(id="zzzzzzzzzzz",availability="private")]]
        with patch.object(links,"lines",return_value=rows):
            self.assertEqual(intake.children(PLAY,self.stop),[links.parse_link(YT).url])
    def test_restart(self):
        j=intake.job_for(YT,self.tmp,{})
        j["state"]="Downloading"
        batch.atomic(self.tmp/"q.json",[j])
        self.assertEqual(batch.load_jobs(self.tmp/"q.json")[0]["state"],"Pending")
    def test_queue_stages(self):
        s=self.setup_ui()
        s.parallel.setChecked(True)
        s.fields["adaptive"].setChecked(False)
        paths=[self.tmp/f"{i}.mp4" for i in range(3)]
        for p in paths:p.touch()
        def download(url,emit,stop,options):
            time.sleep(.15)
            return links.Source(url,"test",paths[1 if "youtube" in url else 2])
        def scan(job,emit,stop):
            time.sleep(.28)
            return rs.Recording(Path(job["path"]),{},clips=[{}])
        def export(job,emit,stop):
            time.sleep(.4)
            return ["output.mp4"]
        s.scan,s.export=scan,export
        with patch.object(links,"import_link",download):
            s.enqueue([paths[0]])
            self.assertEqual(intake.add(s,[YT,KICK,YT]),2)
            s.start()
            self.wait(lambda:len(s.work)==3)
            self.wait(lambda:s.mode=="Stopped")
            self.assertEqual([j["state"] for j in s.jobs],["Done"]*3)
            self.assertEqual(intake.add(s,[YT,KICK]),0)
    def test_pause_resume_job(self):
        s=self.setup_ui()
        intake.add(s,[YT])
        s.list.setCurrentRow(0)
        intake.toggle(s)
        self.assertEqual(s.jobs[0]["state"],"Paused")
        with patch.object(s,"start") as fn:
            intake.toggle(s)
            fn.assert_called_once()
        self.assertEqual(s.jobs[0]["state"],"Pending")
    def test_detect_games(self):
        for title,name in [("My PUBg Mobile match","PUBG Mobile"),("Overwatch_2 wins","Overwatch 2"),("Free fire MAX 4k","Free Fire MAX"),("bgmi clip","BGMI"),("CS2 - demo","CS2"),("Recording 147","Universal")]:
            self.assertEqual(games.detect(title),name)
        self.assertGreaterEqual(len(games.CATALOG),40)
    def test_pack_and_false_example(self):
        frame=np.random.default_rng(10).integers(0,255,(144,320),dtype=np.uint8)
        p=games.profile("Test game")
        box=[.25,.3,.14,.35]
        p["examples"].append(games.sample(frame,box,"Victory"))
        self.assertIn("Victory",games.matches(frame,p["examples"]))
        p["examples"].append(games.sample(frame,box,"Victory",negative=True))
        self.assertFalse(games.matches(frame,p["examples"]))
        batch.atomic(games.pack_path("Test game"),games.validate(p))
        self.assertIn("Test game",games.names())
        p["examples"][0]["box"]=[0,0,2,1]
        with self.assertRaises(ValueError):games.validate(p)
    def test_game_camera(self):
        info=m.probe(self.sample)
        p=games.profile("BGMI")
        clips,levels=games.scan(self.sample,info,p,self.stop,lambda *_:None)
        self.assertTrue(all(not c["marks"] for c in clips))
        with patch("games.hud.combine",side_effect=AssertionError("redecoded")):
            self.assertEqual(games.scan(self.sample,info,p,self.stop,lambda *_:None)[0],clips)
    def test_recipe(self):
        request=director.parse("Top 3 Sheriff headshots with animated captions and zoom")
        self.assertTrue(request["settings"]["animated"])
        self.assertEqual(request["count"],3)
        c=dict(start=0,end=7,marks=[5],event="Sheriff",heads=1)
        r=rs.Recording(self.sample,{},clips=[c,dict(c,heads=0),dict(c,event="Goal")])
        self.assertEqual(director.plan([r],request,{}),[(r,c)])
        self.assertEqual(director.parse("Make a 60-second montage")["budget"],60)
        self.assertFalse(director.parse("do something")["valid"])
    def test_mobile_and_cover(self):
        src=self.tmp/"BGMI.mp4"
        sound=self.tmp/"track.wav"
        m.run([m.FF,"-v","error","-f","lavfi","-i","testsrc2=size=216x384:rate=12:duration=2","-c:v","libx264",str(src)])
        m.run([m.FF,"-v","error","-f","lavfi","-i","sine=duration=0.9",str(sound)])
        records=rs.inspect_files([src],lambda *_:None,self.stop,False,profile=dict(game=games.AUTO,skip_face=True))
        self.assertEqual(records[0].profile["game"],"BGMI")
        self.assertFalse(records[0].layout.feed_w)
        c=dict(start=0,end=1.75,marks=[],peak=1,checked=True,game="BGMI")
        p=dict(grade="Cinema",music=str(sound),fade=True,kit=True)
        out,_=editing.deliver(src,m.probe(src),records[0].layout,c,self.tmp,p,None,self.stop)
        self.assertTrue(m.probe(out)["audio"])
        self.assertGreater(out.with_suffix(".cover.jpg").stat().st_size,100)
        self.assertIn("BGMI",out.with_suffix(".post.txt").read_text())
    def test_end_to_end_link_queue(self):
        from functools import partial
        from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
        class Quiet(SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        s=self.setup_ui()
        local=self.tmp/"public"
        local.mkdir()
        for stem in ["one","two"]:shutil.copyfile(self.sample,local/(stem+".mp4"))
        server=ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=local))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        real=links.lines
        def loop(args,*rest):
            name="one" if "youtube" in args[-1] else "two"
            return real(args[:-1]+[f"http://127.0.0.1:{server.server_port}/{name}.mp4"],*rest)
        with patch.object(links,"RECORDINGS",self.tmp/"downloads"),patch.object(links,"lines",loop),patch.dict(os.environ,ADITOR_ENGINE=str(rs.ROOT/".runtime/aditor.exe")):
            opts=dict(s.options(),game="Apex Legends",skip_face=True,recipe="Best 1 highlight with titles")
            intake.add(s,[YT,KICK],opts)
            s.start()
            self.wait(lambda:s.mode=="Stopped",120)
            for j in s.jobs:
                self.assertEqual(j["state"],"Done",j)
                self.assertTrue(Path(j["outputs"][0]).with_suffix(".post.txt").exists())

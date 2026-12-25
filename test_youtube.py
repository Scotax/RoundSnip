"""Offline tests. No Google requests, sign-in or publishing during tests."""
import unittest,threading,tempfile,time,os,json
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import clipper,youtube_api as api,publish
from studio_media import Cancelled

class YouTubeTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.dir=Path(d.name)
        self.stop=threading.Event()
        self.path=self.dir/"trial.mp4"
        self.path.write_bytes(b"123456789")
        self.j=publish.draft(self.path,dict(marks=[],event="Goal",game="Rocket League"),"channel1")
        self.location=api.API+"/upload/youtube/v3/videos?upload_id=demo"
        self.session={}
        self.emit=lambda *_:None
    def test_vault(self):
        if os.name!="nt":self.skipTest("Windows storage")
        p=self.dir/"secret.bin"
        api.write(p,{"token":"local example only"})
        self.assertEqual(api.read(p)["token"],"local example only")
        self.assertNotIn(b"local example only",p.read_bytes())
    def test_manual_private_and_schedule(self):
        data=api.metadata(self.j)
        self.assertEqual(data["status"],{"privacyStatus":"private"})
        self.j.update(privacy="public",publish=5000,audience="No")
        data=api.metadata(self.j,100)
        self.assertEqual(data["status"]["privacyStatus"],"private")
        self.assertIn("publishAt",data["status"])
        with self.assertRaises(ValueError):api.metadata(self.j,4990)
        with self.assertRaises(ValueError):api.metadata(dict(self.j,title="x"*101),100)
        with self.assertRaises(ValueError):api.metadata(dict(self.j,description="✿"*2000),100)
    def test_endpoints(self):
        for url in ("https://www.googleapis.com.fake/upload/","http://www.googleapis.com/upload/","https://bad@www.googleapis.com/upload/","https://127.0.0.1/upload/","https://oauth2.googleapis.com/upload/"):
            with self.assertRaises(api.ServiceError):api.secure_url(url,True)
    def test_changed_account(self):
        with patch.object(api,"exchange",return_value=dict(access_token="mock")),patch.object(api,"identity",return_value=("other","Other")):
            with self.assertRaises(api.ServiceError):api.refresh(dict(client_id="id",client_secret="secret",refresh_token="refresh",channel="mine"))
    def test_resume(self):
        requests=[]
        def mock(method,url,body,headers):
            requests.append((method,headers.get("Content-Range"),body))
            if method=="POST":return 200,{"location":self.location},{}
            if headers["Content-Range"]=="bytes 0-3/9":return 308,{"range":"bytes=0-3"},{}
            if len(requests)==3:raise api.Retry("Offline")
            if not body:return 308,{"range":"bytes=0-5"},{}
            return 201,{},dict(id="abcdefghijk")
        def send():
            return api.transfer(self.path,self.j,"fake",self.session,lambda _:None,self.emit,self.stop,mock)
        with patch.object(api,"CHUNK",4):
            with self.assertRaises(api.Retry):send()
            self.assertEqual(send(),"abcdefghijk")
        self.assertEqual([x[0] for x in requests].count("POST"),1)
        self.assertEqual(requests[-1][1:],("bytes 6-8/9",b"789"))
        self.assertNotIn("session",self.session)
    def test_duplicate(self):
        if os.name!="nt":self.skipTest("Windows storage")
        def transfer(path,job,token,state,save,emit,stop):
            state.update(video="abcdefghijk",completed=time.time())
            save(state)
        service=SimpleNamespace(transfer=transfer,refresh=lambda _:"fake")
        with patch.object(publish.media,"probe",return_value=dict(duration=8)):
            first=publish.send(self.j,{},self.dir,self.emit,self.stop,service)
            second=publish.send(dict(self.j,id="different"),{},self.dir,self.emit,self.stop,service)
            self.assertEqual(first["state"],"Uploaded")
            self.assertEqual(second["state"],"Duplicate")
        self.path.write_bytes(b"changed")
        with self.assertRaises(ValueError):publish.send(self.j,{},self.dir,self.emit,self.stop,service)
    def test_limit(self):
        now=time.time()
        jobs=[dict(completed=now,channel="abc")]
        self.assertGreater(publish.due_time(jobs,"abc",1,0,now),now)
        self.assertEqual(publish.due_time(jobs,"abc",2,3,now),now+180)
        self.assertLess(publish.due_time(jobs,"other",2,3,now),now)
    def test_panel_and_consent(self):
        import roundsnip as rs
        app=rs.create_app()
        with patch.object(clipper,"RUNTIME",self.dir):
            w=rs.RoundSnip(rs.QSettings(str(self.dir/"test.ini"),rs.QSettings.IniFormat))
            self.assertIsNone(w.publisher)
            with patch.object(api,"call",side_effect=AssertionError("Network disabled")):
                w.youtube()
                p=w.publisher
                p.exported(self.path,{})
                self.assertFalse(p.jobs)
                p.channels["id"]=dict(title="Example channel",channel="id")
                p.ui.reload_accounts("id")
                with patch.object(publish,"ask",return_value=False):p.ui.arm()
                self.assertIsNone(p.rule)
                with patch.object(publish,"ask",return_value=True),patch.object(p,"pump"):
                    p.ui.arm()
                    p.exported(self.path,dict(marks=[],score=65))
                    self.assertEqual(p.jobs[0]["privacy"],"private")
                    p.stop()
                    self.assertEqual(p.jobs[0]["state"],"Paused")
                p.ui.hide()
            app.processEvents()
            limit=time.monotonic()+40
            while w.studio.hardware_task and time.monotonic()<limit:
                app.processEvents()
                time.sleep(.02)
            w.close()
            app.processEvents()

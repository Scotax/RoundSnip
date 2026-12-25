import unittest,tempfile,time,threading,json,os
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
import clipper,games,local12 as local,library12 as lib,edit12,studio12,publish,topics10,youtube_api as api,cloud12,engine10,precision
class Studio12Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name);self.enterContext(patch.object(clipper,"RUNTIME",self.d))
        self.p=self.d/"GTA6.mp4";self.p.write_bytes(b"x"*500003)
        self.c=dict(game="GTA VI",event="Police pursuit",peak=8,marks=[],start=2,end=14,score=81,
                    speech="private phrase",checked=True,detection=90,template=True,persistent12=True)
        self.meta=dict(width=1920,height=1080,duration=60)
        self.stop=threading.Event()
    def test_gta(self):
        self.assertGreaterEqual(len(games.CATALOG),350)
        for name in ["gta 6","Grand Theft Auto VI","GTA VI 4k","GTA6","GTAVI","grand theft auto 6"]:
            self.assertEqual(games.detect(name),"GTA VI")
        self.assertNotEqual(games.detect("GTA V"),"GTA VI")
        self.assertIn("Police pursuit",games.profile("GTA VI")["tags"])
    def test_local(self):
        for path in [r"\\server\recording.mp4","https://invalid","rtmp://foo","//server/path"]:
            self.assertFalse(lib.is_local(path))
        self.assertTrue(lib.is_local(self.p))
        with patch("socket.create_connection",side_effect=AssertionError("network")):
            lib.record(self.p,self.meta,[self.c])
            self.assertFalse(lib.search("private phrase"))
            self.assertEqual(len(lib.search("GTA 6 police")),1)
            self.assertEqual(len(lib.search("pursuit","Confirmed")),1)
            lib.record(self.p,self.meta,[self.c],True)
            self.assertEqual(len(lib.search("private phrase")),1)
    def test_feedback(self):
        lib.record(self.p,self.meta,[self.c])
        lib.update(self.p,self.c,dict(favorite=True))
        lib.record(self.p,self.meta,[self.c])
        self.assertEqual(len(lib.search("","Favorites")),1)
        self.p.write_bytes(b"changed")
        with self.assertRaises(ValueError):lib.check(lib.search("")[0][0])
    def test_uploaded(self):
        lib.record(self.p,self.meta,[self.c])
        lib.update(self.p,self.c,dict(export=self.p))
        self.assertEqual(len(lib.search("unpublished")),1)
        lib.upload_log(self.p)
        self.assertFalse(lib.search("not uploaded"))
    def test_search(self):
        lib.record(self.p,self.meta,[dict(self.c,counters10={"Health value":[90,12]})])
        self.assertEqual(len(lib.search("below 20 hp")),1)
        self.assertFalse(lib.search("below 10 hp"))
        self.assertFalse(lib.search("last month"))
        self.assertEqual(len(lib.search("last seven recordings")),1)
    def test_best(self):
        rows=[(dict(path="src"),self.c),(dict(path="src"),dict(self.c,start=2.1)),(dict(path="x"),dict(self.c,recovered12=True))]
        self.assertEqual(len(lib.best(rows,4)),1)
        self.assertEqual(len(lib.best(rows,4,True)),2)
    def test_prompt(self):
        lib.record(self.p,self.meta,[self.c])
        rows=lib.search("")
        selected,fx=lib.recipe(rows,"Top 3 GTA VI vertical clips with slow motion",5)
        self.assertEqual(len(selected),1)
        self.assertTrue(fx["slow"])
        self.assertEqual(fx["format"],"9:16")
        with self.assertRaises(ValueError):lib.recipe(rows,"Upload 3 clips to YouTube",5)
        self.assertFalse(lib.recipe(rows,"Top 1 VALORANT clips",5)[0])
    def test_sharper(self):
        cut=dict(self.c,fingerprint="1"*80)
        a=dict(path="a",width=640,height=360)
        b=dict(path="b",width=1920,height=1080)
        self.assertEqual(lib.best([(a,cut),(b,cut)],2),[(b,cut)])
    def test_archive(self):
        import extensions,hashlib
        p=self.d/"models/sample.bin";p.parent.mkdir();p.write_bytes(b"model")
        dest=self.d/"pack.zip"
        with patch.object(clipper,"ROOT",self.d),patch.object(extensions,"PACKS",{"Test":{"models/sample.bin":hashlib.sha256(b"model").hexdigest()}}):
            extensions.archive("Test",dest,self.stop)
            self.assertFalse(p.exists())
            self.assertEqual(extensions.install(dest,self.stop),"Test")
            self.assertEqual(p.read_bytes(),b"model")
            p.write_bytes(b"other")
            with self.assertRaises(ValueError):extensions.archive("Test",self.d/"two.zip",self.stop)
            self.assertTrue(p.exists())
    def test_recovery(self):
        rows=[[0,0,0] for i in range(150)]
        for i in range(40,44):rows[i]=[34,25,0]
        audio=[0]*400;audio[100:111]=[1800]*11
        p=games.profile("GTA VI")
        data=dict(rows=rows,fps=4)
        cuts=local.recover(p,data,audio,37.5,[],self.stop)
        self.assertEqual(len(cuts),1)
        self.assertFalse(cuts[0]["checked"])
        self.assertEqual(local.review_band(cuts[0]),"Recovered")
        self.assertFalse(precision.qualify(cuts[0],{}))
        self.assertFalse(local.recover(p,data,audio,37.5,cuts,self.stop))
        self.assertFalse(local.recover(p,data,[0]*400,37.5,[],self.stop))
    def test_ownership(self):
        c=dict(self.c,marks=[7],verified=dict(labels={"Teammate kill":3,"My kill":3}))
        local.verify(c,{},50);local.rate(c)
        self.assertLessEqual(c["detection"],41)
        self.assertEqual(local.review_band(c),"Verify")
        self.assertEqual(topics10.theme(c),"Match highlight")
    def test_exclude(self):
        c=dict(self.c,verified=dict(labels={"Lobby":4}))
        local.verify(c,{},50);local.rate(c)
        self.assertFalse(c["checked"]);self.assertEqual(c["detection"],0)
    def test_sequences(self):
        c=dict(self.c,start=7,end=9,event="Chase",reaction=True,segment=(3,12))
        local.verify(c,dict(sequence12=True),50)
        self.assertEqual((c["start"],c["end"]),(3,12))
    def test_models(self):
        p=self.d/"model.json"
        p.write_text(json.dumps({"game":"GTA VI","version":12,"examples":[[0]*12+[1]]*7}))
        self.assertEqual(local.load_model(p)[0],"GTA VI")
        p.write_text('{"game":"GTA VI","version":12,"examples":[1,2,3,4,5]}')
        with self.assertRaises(ValueError):local.load_model(p)
    def test_offset(self):
        a=np.random.default_rng(2).integers(25,3000,1200).tolist()
        b=[425]*26+a
        self.assertEqual(edit12.offset(a,b),2.6)
        self.assertEqual(edit12.offset(b,a),-2.6)
        with self.assertRaises(ValueError):edit12.offset([40]*100,[60]*100)
    def test_caption_clean(self):
        f=self.d/"a.srt";f.write_text("1\n00:00:01,000 --> 00:00:02,000\num jayt jayt wins .\n")
        edit12.clean_srt(f,dict(terms12="jayt=Jett",caption_clean12=True))
        self.assertIn("Jett wins.",f.read_text())
        self.assertIn("00:00:01,000 -->",f.read_text())
    def test_languages(self):
        for name in topics10.LANGUAGES:
            d=topics10.compose(self.c,dict(copy_language=name))
            self.assertEqual(len(set(d["alternatives"]+d["more12"])),10)
            self.assertNotIn("private phrase",str(d))
            self.assertEqual(d["canvas12"],"Vertical clips")
    def test_profiles(self):
        v=local.power(dict(power="Ultra Lite"))
        self.assertTrue(v["skip_face"]);self.assertFalse(v["repair12"])
    def test_rules(self):
        rule=dict(routes12=[dict(game="GTA VI",kind="Vertical clips",title="New {topic}",playlist="test")])
        cut=dict(self.c,_copy10=topics10.compose(self.c,{}))
        self.assertIn("title",cloud12.route(rule,cut,"Clip"))
        self.assertNotIn("title",cloud12.route(rule,cut,"Montage"))
        self.assertNotIn("title",rule)
    def test_transfer(self):
        j=publish.draft(self.p,self.c,"id")
        urls=[];sizes=[];events=[]
        def transport(method,url,data,headers):
            if method=="POST":
                urls.append(url)
                return 200,dict(location=api.API+"/upload/youtube/v3/videos?upload_id=a"),{}
            sizes.append(len(data))
            if len(sizes)==1:return 308,dict(range="bytes=0-262143"),{}
            return 201,{},dict(id="abcdefghijk")
        state={}
        api.transfer(self.p,dict(j,mb12="0.5",notify12=True), "fake",state,lambda *_:None,lambda *a:events.append(a),self.stop,transport)
        self.assertIn("notifySubscribers=false",urls[0])
        self.assertEqual(sizes,[262144,237859])
        self.assertIn(("progress",100),events)
    def test_quota(self):
        with self.assertRaises(api.Retry):api.check(403,{},dict(error=dict(errors=[dict(reason="userRateLimitExceeded")])))
        with self.assertRaisesRegex(api.ServiceError,"quota"):api.check(403,{},dict(error=dict(errors=[dict(reason="quotaExceeded")])))

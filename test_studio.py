"""Real FFmpeg exports and native Aditor detection. No network or personal files."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import numpy as np
import unittest

import clipper
from studio_media import FF, PROBE, Layout, highlights, personal, probe, render, render_clip, run, indexed_preview


class StudioTests(unittest.TestCase):
    def setUp(self):
        td=TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name)

    def video(self,name,rate=30,color="blue",sound=True,seconds=2):
        target=self.root/(name+".mp4")
        args=[FF,"-v","error","-nostdin","-f","lavfi","-i",f"color=c={color}:s=640x360:r={rate}"]
        if sound:
            args+=["-f","lavfi","-i","sine=f=1000:r=48000"]
        run(args+["-vf","drawbox=0:0:160:90:red:t=fill","-t",str(seconds),"-c:v","libx264",
                  "-pix_fmt","yuv420p","-c:a","aac",str(target)])
        return target

    def sample(self,path,t,x,y):
        return tuple(run([FF,"-v","error","-ss",str(t),"-i",str(path),"-frames:v","1","-vf",
                          f"crop=4:4:{x}:{y},scale=1:1","-pix_fmt","rgb24","-f","rawvideo","pipe:1"]))

    def test_personal_and_grouping(self):
        kinds=["death","kill","kill","multikill","kill","ace","kill","kill"]
        events=[dict(id=str(i),t=2*i+1,type=k,counted=True) for i,k in enumerate(kinds)]
        events[-1]["deleted"]=True
        events[-2]["counted_override"]=False
        doc=dict(events=events,video=dict(duration=30))
        self.assertEqual([e["t"] for e in personal(doc)],[3,5,9])
        cs=highlights(doc)
        self.assertEqual([(c["start"],c["end"],c["marks"]) for c in cs],[(0,12,[3,5,9])])

    def test_silent_and_audio_both_layouts(self):
        for rate,sound in [(30,False),(60,True)]:
            path=self.video(str(rate),rate,sound=sound)
            meta=probe(path)
            for order in ("top","bottom"):
                with self.subTest(fps=rate,order=order):
                    cfg=Layout(mode="embedded",camera=(0,0,.25,.25),position=order,mic=0)
                    out=self.root/f"{order}_{rate}.mp4"
                    self.assertTrue(render(path,meta,cfg,.25,1.25,out,marks=[.75]))
                    self.assertFalse(render(path,meta,cfg,.25,1.25,out))
                    result=probe(out)
                    self.assertEqual((result["width"],result["height"],result["fps"]),(1080,1920,rate))
                    self.assertEqual(result["codec"],"h264")
                    self.assertEqual(result["audio"],["AAC"] if sound else [])
                    self.assertAlmostEqual(result["duration"],1,delta=.05)
                    for t in [.04,.93]:
                        red,_,blue=self.sample(out,t,500,300 if order=="top" else 1500)
                        self.assertGreater(red,blue+100)
                        red,_,blue=self.sample(out,t,500,1500 if order=="top" else 300)
                        self.assertGreater(blue,red+100)

    def test_synced_camera_two_tracks(self):
        path=self.video("game")
        camera=self.root/"camera.mp4"
        run([FF,"-v","error","-f","lavfi","-i","color=red:s=320x180:r=30",
             "-f","lavfi","-i","sine=f=300:r=44100","-vf","drawbox=0:0:iw:ih:blue:t=fill:enable='gte(t,1)'",
             "-t","2","-c:v","libx264","-c:a","aac",str(camera)])
        out=self.root/"synced.mp4"
        cfg=Layout(mode="separate",external=str(camera),offset=.5,mic=1,mic_volume=50)
        render(path,probe(path),cfg,.25,1.25,out)
        # Color flips at webcam time 1, which maps to output time .25.
        self.assertGreater(self.sample(out,.05,160,110)[0],180)
        self.assertGreater(self.sample(out,.38,160,110)[2],180)
        self.assertGreater(self.sample(out,.94,160,110)[2],180)
        tracks=json.loads(run([PROBE,"-v","error","-show_entries",
                              "stream=codec_name,duration,pix_fmt,channels,sample_rate","-of","json",str(out)]))["streams"]
        self.assertEqual(tracks[0]["pix_fmt"],"yuv420p")
        self.assertEqual((tracks[1]["channels"],tracks[1]["sample_rate"]),(2,"48000"))
        self.assertAlmostEqual(float(tracks[1]["duration"]),1,delta=.05)
        cfg.offset=-2
        with self.assertRaises(ValueError):
            render(path,probe(path),cfg,0,1,self.root/"bad.mp4")

    def test_feed_gated_and_game_only(self):
        p=self.video("bare")
        out=self.root/"inset.mp4"
        cfg=Layout(feed=(0,0,.25,.25),feed_x=0,feed_y=0)
        render(p,probe(p),cfg,0,1,out,marks=[.6])
        self.assertGreater(self.sample(out,.05,100,100)[2],180)
        self.assertGreater(self.sample(out,.75,100,100)[0],180)

    def test_joined_round_exports(self):
        p=self.root/"two.mp4"
        run([FF,"-v","error","-f","lavfi","-i","color=red:s=320x180:r=30",
             "-f","lavfi","-i","sine=f=300:r=44100",
             "-vf","drawbox=0:0:iw:ih:blue:t=fill:enable='gte(t,2)'",
             "-t","3","-c:v","libx264","-c:a","aac",str(p)])
        game=self.video("silent",sound=False,seconds=3)
        cfg=Layout(mode="separate",external=str(p),offset=.1,audio=0)
        c=dict(start=.1,end=2.7,marks=[.4,2.45],cuts=[(.6,2.2)])
        for path,layout,wide,sound in [(p,Layout(),True,True),(game,Layout(),False,False),
                                      (game,cfg,False,True)]:
            out=self.root/f"joined-{wide}-{sound}.mp4"
            render_clip(path,probe(path),layout,c,out,landscape=wide)
            info=probe(out)
            self.assertAlmostEqual(info["duration"],1,delta=.06)
            self.assertEqual(bool(info["audio"]),sound)
            if sound:
                self.assertGreater(self.sample(out,.25,150,100)[0],180)
                self.assertGreater(self.sample(out,.75,150,100)[2],180)

    def test_transport_stream_seeks_and_sound_sync(self):
        # Reproduce a transport stream saved with an MP4 extension. Each
        # flash has a matching tone, and neither cut begins at a keyframe.
        video=self.root/"stream.mp4"
        pulse="between(t,2.1,2.3)+between(t,5.1,5.3)"
        run([FF,"-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=30",
             "-f","lavfi","-i",f"aevalsrc='if({pulse},sin(2*PI*700*t)*0.5,0)':s=48000",
             "-vf",f"drawbox=0:0:iw:ih:white:t=fill:enable='{pulse}'",
             "-t","7","-g","90","-sc_threshold","0","-c:v","libx264","-c:a","aac",
             "-f","mpegts",str(video)])
        meta=probe(video)
        proxy=indexed_preview(video,meta,self.root)
        self.assertIn("matroska",probe(proxy)["container"])
        c=dict(start=1.5,end=5.5,marks=[2.1,5.1],cuts=[(2.5,4.5)])
        for wide in (True,False):
            out=self.root/f"flash-{wide}.mp4"
            render_clip(video,meta,Layout(feed_w=0),c,out,landscape=wide)
            frames=run([FF,"-v","error","-i",str(out),"-an","-vf","scale=64:64,format=gray",
                        "-f","rawvideo","-"])
            imgs=np.frombuffer(frames,np.uint8).reshape(-1,64,64).astype(float)
            audio=run([FF,"-v","error","-i",str(out),"-vn","-ar","48000","-ac","1","-f","f32le","-"])
            samples=np.abs(np.frombuffer(audio,np.float32))
            self.assertEqual(len(imgs),60)
            for i in (0,1):
                section=imgs[i*30:i*30+30]
                self.assertGreater(np.abs(section[0]-section[1]).mean(),.4)
                flash=np.where(section.mean(axis=(1,2))>245)[0][0]/30
                tone=np.where(samples[i*48000:(i+1)*48000]>.15)[0][0]/48000
                self.assertAlmostEqual(flash,.6,delta=.055)
                self.assertAlmostEqual(flash,tone,delta=1/30)


if __name__=="__main__":
    unittest.main()

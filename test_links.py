"""Exercise imports with real yt-dlp/FFmpeg against a loopback test recording."""
from functools import partial
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import threading
import time
from unittest import TestCase, mock

import link_import as links
import live_capture as live
from studio_media import probe, Cancelled

YOUTUBE="https://www.youtube.com/watch?v=abcdefghijk"
KICK="https://kick.com/gamer/videos/12345678-1234-1234-a234-123456789abc"


class TestLinks(TestCase):
    def test_public_links(self):
        for v in ("youtu.be/abcdefghijk?si=xyz",YOUTUBE+"&list=abc","youtube.com/live/abcdefghijk",
                  "https://youtube.com/shorts/abcdefghijk?t=10"):
            self.assertEqual(links.parse_link(v).url,YOUTUBE)
        self.assertEqual(links.parse_link(KICK).url,KICK)
        self.assertEqual(links.parse_link("https://kick.com/gamer?clip=clip_abc").url,
                         "https://kick.com/gamer/clips/clip_abc")
        for unsupported in ("http://localhost","https://youtube.com.fake.example/watch?v=abcdefghijk",
                            "file:///secret","youtube.com/playlist?list=abc","https://a@kick.com/user",
                            "kick.com/user/videos","--help", "kick.com/categories"):
            with self.assertRaises(ValueError):
                links.parse_link(unsupported)

    def test_recordings_only(self):
        stop=threading.Event()
        for u in ("kick.com/player","youtube.com/@example/live"):
            with self.assertRaises(ValueError):
                links.parse_link(u)
        with mock.patch.object(links,"identify",return_value=dict(is_live=True)):
            for u in (KICK,YOUTUBE):
                with self.assertRaisesRegex(ValueError,"still live"):
                    links.import_link(u,lambda *_:None,stop)
        with self.assertRaises(ValueError):
            live.stream_input(YOUTUBE)
        self.assertIn("-listen",live.stream_input(live.OBS))

    def test_restricted(self):
        with mock.patch.object(links,"lines",return_value=['{"id":"abc","age_limit":18}']):
            with self.assertRaisesRegex(RuntimeError,"restricted"):
                links.identify(links.parse_link(YOUTUBE),threading.Event())

    def test_stop_while_waiting(self):
        stop=threading.Event()
        threading.Timer(.35,stop.set).start()
        t=time.monotonic()
        with self.assertRaises(Cancelled):
            list(links.lines([sys.executable,"-c","import time;time.sleep(20)"],stop))
        self.assertLess(time.monotonic()-t,6)

    def test_import_real_downloader(self):
        class Quiet(SimpleHTTPRequestHandler):
            def log_message(self,*args):
                pass
        folder=links.ROOT/"upstream/Aditor/engine/tests/parity/media"
        server=ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=folder))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        endpoint=f"http://127.0.0.1:{server.server_port}/knocks.mp4"
        real=links.lines
        calls=[]
        def local(args,*rest):
            calls.append(args)
            return real(args[:-1]+[endpoint],*rest)
        with tempfile.TemporaryDirectory() as folder,mock.patch.object(links,"lines",local):
            messages=[]
            emit=lambda *args:messages.append(args)
            url=links.import_link(YOUTUBE,emit,threading.Event(),folder)
            self.assertEqual(probe(url.path)["duration"],12)
            self.assertTrue(any(k=="percent" for k,_ in messages))
            repeated=links.import_link(YOUTUBE,emit,threading.Event(),folder)
            self.assertEqual(url.path,repeated.path)
            self.assertEqual(sum("--no-simulate" in cmd for cmd in calls),1)
            self.assertTrue(all("--no-playlist" in args and "--ignore-config" in args for args in calls))

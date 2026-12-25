"""Offscreen Qt playback checks. No GUI session required."""
import os
os.environ["QT_QPA_PLATFORM"]="offscreen"
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import tempfile
import threading
from pathlib import Path
import time
from unittest import TestCase,mock
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import Qt,QSettings,QTimer
from PySide6.QtWidgets import QCheckBox,QSpinBox
from PySide6.QtGui import QKeyEvent
from PySide6.QtCore import QEvent, QCoreApplication

from roundsnip import RoundSnip,create_app,Recording
from review_player import ReviewPlayer, saved_title, saved_order
from studio_media import probe,ROOT,run,FF,highlights,clip_spans
import link_import as links


class TestReview(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=create_app()
        if os.name=="nt":
            for font in ["segoeui","segoeuib","seguisb","consola","seguisym"]:
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+font+".ttf")

    def wait(self,seconds):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            self.app.processEvents()
            time.sleep(.008)

    def setUp(self):
        self.window=RoundSnip()
        self.window.show()
        self.addCleanup(self.window.close)
        self.file=ROOT/"upstream/Aditor/engine/tests/parity/media/knocks.mp4"
        self.wait(.05)

    def test_saved_rounds_play_in_order_per_recording(self):
        first=Path("video_M1_R07_00-34-52_4K_short_c146d3564.mp4")
        second=Path("video_M2_R01_01-03-12_2K_short_aa12345b6.mp4")
        other=Path("other_M1_R03_00-05-01_1K_short_c146d3564.mp4")
        live=[Path(f"Live_20261217-203010-a37b_{n:03}_2K.mp4") for n in (2,3)]
        self.assertEqual(saved_order([second,other,first,*reversed(live)]),
                         [first,second,other,*live])

    def test_review_files(self):
        dialog=ReviewPlayer(self.window,[self.file,self.file])
        dialog.show()
        self.addCleanup(dialog.accept)
        self.wait(1)
        self.assertFalse(dialog.screen_view.frame.isNull())
        self.assertGreater(dialog.player.position(),0)
        self.assertEqual(dialog.seek.maximum(),12000)
        dialog.pause()
        dialog.scrub(6500)
        self.wait(.3)
        self.assertAlmostEqual(dialog.player.position(),6500,delta=300)
        dialog.next.click()
        self.wait(.45)
        self.assertEqual(dialog.list.currentRow(),1)
        self.assertLess(dialog.player.position(),1500)
        dialog.speed.setCurrentIndex(1)
        self.assertAlmostEqual(dialog.player.playbackRate(),.5)
        dialog.volume.setValue(0)
        self.assertEqual(dialog.audio.volume(),0)

    def test_review_planned(self):
        win=self.window
        clips=[dict(start=1,end=2,marks=[1.1],checked=True),dict(start=5,end=8,marks=[6],checked=True)]
        r=Recording(self.file,probe(self.file),clips=clips)
        win.show_page(win.editor)
        win.receive("source",r)
        self.wait(.4)
        dialog=ReviewPlayer(win,index=0)
        dialog.show()
        self.addCleanup(dialog.accept)
        self.wait(1.55)
        self.assertTrue(dialog.ended)
        self.assertFalse(dialog.player.isPlaying())
        self.assertFalse(dialog.screen_view.frame.isNull())
        dialog.keep.click()
        self.assertFalse(clips[0]["checked"])
        self.assertEqual(win.hits.item(0).checkState(),Qt.CheckState.Unchecked)
        dialog.loop.setChecked(True)
        dialog.resume()
        self.wait(1.4)
        self.assertTrue(dialog.player.isPlaying())
        self.assertLess(dialog.player.position(),2000)
        dialog.next_auto.setChecked(True)
        self.wait(1.2)
        self.assertEqual(dialog.list.currentRow(),1)
        self.assertEqual(win.active.selected,1)
        dialog.accept()
        self.assertFalse(win.game.isPlaying())

    def test_full_round_switch_and_playback(self):
        w=self.window
        doc=dict(video=dict(duration=12),rounds=[dict(start=0,end=11)],
                 events=[dict(type="kill",id="k1",counted=True,t=7)])
        r=Recording(self.file,probe(self.file),doc=doc,clips=highlights(doc))
        w.show_page(w.editor)
        w.receive("source",r)
        self.wait(.4)
        self.assertEqual(clip_spans(w.current()),[(1,11)])
        seen=[]
        def switch():
            win=self.app.activeModalWidget()
            try:
                check=next(c for c in win.findChildren(QCheckBox) if c.text()=="Play through the round result")
                seen.append((check.isChecked(),sum(x.isEnabled() for x in win.findChildren(QSpinBox))))
                check.click()
            finally:
                win.accept()
        for end in (10,11):
            QTimer.singleShot(50,switch)
            w.adjust_group()
            self.assertEqual(clip_spans(w.current()),[(1,end)])
        self.assertEqual(seen,[(True,2),(False,4)])
        dialog=ReviewPlayer(w,index=0)
        self.addCleanup(dialog.accept)
        dialog.pause()
        self.assertEqual(dialog.seek.maximum(),10000)
        dialog.scrub(9000)
        self.wait(.2)
        self.assertAlmostEqual(w.game.position(),10000,delta=150)

    def test_round_playback_and_seek(self):
        w=self.window
        clip=dict(start=1,end=10,marks=[1.2,9.2],cuts=[(1.5,9)],checked=True,match=1,round=7)
        w.show_page(w.editor)
        w.receive("source",Recording(self.file,probe(self.file),clips=[clip]))
        self.wait(.4)
        self.assertAlmostEqual(w.game.position(),1000,delta=100)
        self.assertIn("M1 R07",w.hits.item(0).text())
        self.assertIn("M1 R07",saved_title(Path("foo_M1_R07_00-34-52_4K_short_c146d3564.mp4")))
        w.play_cut()
        self.wait(.94)
        self.assertGreaterEqual(w.game.position(),9000)
        w.pause()
        dialog=ReviewPlayer(w,index=0)
        dialog.show()
        self.addCleanup(dialog.accept)
        self.wait(.92)
        self.assertEqual(dialog.seek.maximum(),1500)
        self.assertGreaterEqual(w.game.position(),9000)
        dialog.pause()
        dialog.scrub(250)
        self.wait(.2)
        self.assertAlmostEqual(w.game.position(),1250,delta=150)
        dialog.jump(1000)
        self.wait(.2)
        self.assertAlmostEqual(w.game.position(),9750,delta=150)
        dialog.resume()
        self.wait(.7)
        self.assertTrue(dialog.ended)

    def test_link_routes(self):
        from link_import import Source
        w=self.window
        url="https://kick.com/example/videos/12345678-1234-1234-a234-123456789abc"
        with mock.patch("roundsnip.links.import_link",return_value=Source(url,"Kick",path=self.file)), \
             mock.patch.object(w,"import_files") as inspect:
            w.link.setText(url)
            w.download.click()
            self.wait(.5)
            inspect.assert_called_once_with([self.file])
        with mock.patch("roundsnip.links.import_link",side_effect=ValueError("This broadcast is still live.")), \
             mock.patch.object(w,"begin_live") as begin, mock.patch.object(w,"alert") as alert:
            w.link.setText("https://www.youtube.com/watch?v=abcdefghijk")
            w.download.click()
            self.wait(.5)
            begin.assert_not_called()
            alert.assert_called_once()
            self.assertIs(w.pages.currentWidget(),w.home)

    def test_paste_menu_downloads_recording(self):
        w=self.window
        url="https://youtu.be/abcdefghijk"
        with mock.patch.object(w,"launch") as launch:
            self.app.clipboard().setText(url)
            w.link.paste()
            launch.assert_called_once()
            self.assertEqual(launch.call_args.args[0],"link")

    def test_default_layout_and_export_destination(self):
        w=self.window
        w.show_page(w.editor)
        c=dict(start=1,end=1.5,marks=[1.3],checked=True,match=1,round=3)
        r=Recording(self.file,probe(self.file),clips=[c])
        w.receive("source",r)
        original=(0,.1,.27,.26)
        w.receive("detected",(r,original))
        w.drawn("camera",(.3,.3,.2,.2))
        w.drawn("move",(10,36))
        w.position.setCurrentIndex(1)
        w.zoom.setValue(156)
        w.feed.setValue(500)
        w.gain.setValue(41)
        w.default_btn.click()
        self.assertEqual((r.layout.mode,r.layout.camera,r.layout.position),("embedded",original,"top"))
        self.assertEqual((r.layout.zoom,r.layout.feed_w,r.layout.feed_x,r.layout.feed_y),(100,756,162,96))
        self.assertEqual(r.layout.game_volume,41)
        self.assertEqual(r.clips,[c])
        self.assertIs(w.vertical.config,r.layout)
        with tempfile.TemporaryDirectory() as tmp:
            # Windows can return an 8.3 alias for TEMP. The app stores its resolved path.
            expected=Path(tmp).resolve()
            ini=str(expected/"test.ini")
            w.settings=QSettings(ini,QSettings.Format.IniFormat)
            with mock.patch("roundsnip.QFileDialog.getExistingDirectory",return_value=tmp):
                w.folder_btn.click()
            self.assertEqual(w.export_dir,expected)
            w.export()
            until=time.monotonic()+25
            while w.task and time.monotonic()<until:
                self.wait(.1)
            self.assertIsNone(w.task)
            self.assertEqual(len(list(expected.glob("*.mp4"))),1)
            self.assertEqual(w.last_saved.parent,expected)
            other=RoundSnip(QSettings(ini,QSettings.Format.IniFormat))
            self.assertEqual(other.export_dir,expected)
            self.assertIn("RoundSnip",other.windowTitle())
            other.close()
            with mock.patch("roundsnip.QFileDialog.getExistingDirectory",return_value=""):
                w.folder_btn.click()
            self.assertEqual(w.export_dir,expected)

    def test_paste_through_download_to_kill_review(self):
        # Substitute only the network endpoint. Exercise yt-dlp, FFmpeg, Aditor and Qt.
        class Quiet(SimpleHTTPRequestHandler):
            def log_message(self,*args):
                pass
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            target=root/"test.mp4"
            run([FF,"-v","error","-nostdin","-loop","1","-framerate","4","-i",
                 str(ROOT/"upstream/Aditor/engine/tests/fixtures/valorant/outlined-player-background.png"),
                 "-f","lavfi","-i","sine=frequency=440:sample_rate=48000",
                 "-vf","pad=1920:1080:1316:84","-t","3","-c:v","libx264","-crf","10",
                 "-pix_fmt","yuv420p","-c:a","aac",str(target)])
            server=ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=tmp))
            threading.Thread(target=server.serve_forever,daemon=True).start()
            endpoint=f"http://127.0.0.1:{server.server_port}/test.mp4"
            real=links.lines
            w=self.window
            try:
                with mock.patch.object(links,"lines",lambda args,*a:real(args[:-1]+[endpoint],*a)), \
                     mock.patch.object(links,"RECORDINGS",root/"Recordings"), \
                     mock.patch("clipper.RUNTIME",root/"cache"), \
                     mock.patch("clipper._engine",return_value=ROOT/".runtime/aditor.exe"), \
                     mock.patch.object(w,"alert") as error:
                    self.app.clipboard().setText("https://kick.com/player/videos/12345678-1234-1234-a234-123456789abc")
                    w.link.setFocus()
                    for event in (QEvent.Type.KeyPress,QEvent.Type.KeyRelease):
                        QCoreApplication.sendEvent(w.link,QKeyEvent(event,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier,"v"))
                    self.assertEqual(w.kind,"link")
                    until=time.monotonic()+60
                    while w.task and time.monotonic()<until:
                        self.wait(.1)
                    self.assertIsNone(w.task)
                    error.assert_not_called()
                    self.assertIs(w.pages.currentWidget(),w.editor)
                    self.assertEqual(w.active.path.parent,root/"Recordings")
                    self.assertEqual(w.current()["marks"],[0.0])
                    self.assertTrue(w.review_all.isEnabled())
            finally:
                from PySide6.QtCore import QUrl
                w.game.setSource(QUrl())
                self.wait(.2)
                server.shutdown()
                server.server_close()

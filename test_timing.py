"""Verify onset correction independently of any user's recording."""
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import numpy as np
from feed_timing import earlier_by, refine, result_cut, result_visible
from studio_media import highlights, clip_spans, Cancelled, show_feed
import threading


class TimingTests(unittest.TestCase):
    def test_result_panel_must_persist(self):
        blank=np.zeros((212,640),np.uint8)
        banner=blank.copy()
        for y in (27,165):
            for x in (192,433):
                banner[y:y+5,x:x+15]=240
        self.assertFalse(result_visible(banner))
        for x in (253,306,355):
            banner[52:124,x:x+30]=240
        self.assertTrue(result_visible(banner))
        self.assertEqual(result_cut([blank]*8+[banner]*5+[blank]*27,40,50,39),45)
        self.assertEqual(result_cut([blank]*8+[banner]+[blank]*31,40,50,39),50)
        self.assertEqual(result_cut([blank]*40,40,50,39),50)

    def test_early_result_is_cached_and_shortens_only_full_round(self):
        doc=dict(game="valorant",video=dict(duration=100),
                 rounds=[dict(start=0,end=90,winner="ally",ally=1,enemy=0)],
                 events=[dict(id="k",type="kill",t=63,counted=True,source="auto")])
        with TemporaryDirectory() as tmp, patch("feed_timing.read_feed",return_value=0), \
             patch("feed_timing.read_result",return_value=84) as read:
            timed=refine(Path(__file__),{},doc,tmp)
            self.assertEqual(timed,refine(Path(__file__),{},doc,tmp))
            read.assert_called_once()
        self.assertEqual(clip_spans(highlights(timed)[0]),[(57,84)])
        self.assertEqual(clip_spans(highlights(timed,full_round=False)[0]),[(57,66)])
        for invalid in (51,63,96):
            timed["result_ends"]["k"]=invalid
            self.assertEqual(highlights(timed)[0]["end"],93)

    def test_kill_inset_yields_to_result(self):
        c=dict(start=2,end=14,marks=[11],full_round=True)
        self.assertTrue(show_feed(c,11.5))
        self.assertFalse(show_feed(c,13))
        self.assertTrue(show_feed(dict(c,full_round=False),13))
        self.assertTrue(show_feed(dict(c,marks=[]),13))

    def test_track_feed_before_trigger_and_after_row_shift(self):
        frames=np.zeros((39,256,600,3),dtype=np.uint8)
        row=np.zeros((34,600,3),dtype=np.uint8)
        row[:,150:365]=(140,190,45)
        row[:,366:584]=(40,45,200)
        row[:2,150:340]=(40,230,240)
        row[3:30,150:181]=(40,230,240)
        row[6:26,408:572:8]=255
        frames[20:28,50:84]=row
        frames[28:,11:45]=row
        self.assertEqual(earlier_by(frames,36),2)
        frames[:20,50:84]=row
        self.assertEqual(earlier_by(frames,36),0)
        self.assertEqual(earlier_by(np.zeros_like(frames),36),0)

    def test_correction_is_cached_and_does_not_change_event_order(self):
        doc=dict(game="valorant",video=dict(duration=80),rounds=[dict(start=0,end=70)],
                 events=[dict(id=str(i),type="kill",t=t,counted=True,source="auto")
                         for i,t in enumerate([12,13,60])])
        with TemporaryDirectory() as tmp, patch("feed_timing.read_feed",return_value=2) as read:
            c=refine(Path(__file__),{},doc,tmp)
            self.assertEqual(c,refine(Path(__file__),{},doc,tmp))
            self.assertEqual(read.call_count,3)
            self.assertEqual([e["t"] for e in doc["events"]],[12,13,60])
            self.assertEqual([e["t"] for e in c["events"]],[10,13,58])
            self.assertEqual(clip_spans(highlights(c)[0]),[(4,70)])
            self.assertEqual(clip_spans(highlights(c,full_round=False)[0]),[(4,16),(52,61)])
            stop=threading.Event()
            stop.set()
            with self.assertRaises(Cancelled):
                refine(Path(__file__),{},doc,tmp,stop=stop)

    def test_missing_hud_keeps_the_original_kill(self):
        doc=dict(game="valorant",video=dict(duration=80),rounds=[dict(start=0,end=70)],
                 events=[dict(id="a",type="kill",t=15,counted=True,source="auto")])
        with patch("feed_timing.read_feed",side_effect=RuntimeError("Missing frames")):
            self.assertIs(refine(Path(__file__),{},doc),doc)

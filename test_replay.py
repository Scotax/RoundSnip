"""Replay HUD tests without game assets or personal files."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import replay_hud as hud
from studio_media import Cancelled, clip_spans, highlights


class ReplayTests(unittest.TestCase):
    def setUp(self):
        rng=np.random.default_rng(17)
        self.icon=rng.integers(0,256,(30,38),np.uint8)
        self.name=rng.integers(0,256,(19,95),np.uint8)
        self.victims=rng.integers(0,256,(5,26,54),np.uint8)
        self.key=np.full((32,32),207,np.uint8)
        cv2.rectangle(self.key,(0,0),(31,31),255,1)
        cv2.putText(self.key,"T",(9,22),0,.55,45,2)

    def frame(self,ids):
        frame=np.zeros((320,600),np.uint8)
        frame[248:280,540:572]=self.key
        for x in (132,408):
            cv2.putText(frame,"0",(x-8,308),0,.85,255,2)
        for row,i in enumerate(ids):
            y=14+round(39.2*row)
            frame[y:y+30,120:158]=self.icon
            frame[y+5:y+24,174:269]=self.name
            frame[y+2:y+28,524:578]=self.victims[i]
        return frame

    def test_ace_and_three_kills_do_not_duplicate_scrolling_rows(self):
        for count in (3,5):
            with self.subTest(count=count):
                frames=[self.frame([])]*40
                for i in range(count):
                    frames.extend([self.frame(list(range(max(0,i-1),i+1)))]*2)
                frames.extend([self.frame([count-1])]*12)
                with patch("replay_hud.frames",return_value=frames):
                    doc=hud.scan("sample",{"duration":len(frames)/4},(self.icon,self.name))
                self.assertEqual([e["t"] for e in doc["events"]],[10+i/2 for i in range(count)])
                clip,=highlights(doc)
                self.assertEqual(clip_spans(clip),[(4,len(frames)/4)])

    def test_other_player_death_and_one_frame_noise(self):
        frame=self.frame([1])
        frame[19:38,174:269]=0
        frame[14:44,535:573]=self.icon
        self.assertEqual(list(hud.attackers(frame[:248],(self.icon,self.name))),[])
        tracker=hud.Tracker()
        tracker.update(5,hud.attackers(self.frame([1])[:248],(self.icon,self.name)))
        self.assertFalse(tracker.kills)

    def test_round_transition_and_replay_seek(self):
        readings=[(0,0)]*40+[(0,1)]*40+[None]*8+[(2,2)]*36
        readings[5:7]=[(2,0)]*2
        rounds=hud.boundaries(readings,31)
        self.assertEqual([(r["end"],r["number"],r["partial"]) for r in rounds],
                         [(13,1,False),(20,2,True),(31,5,True)])
        doc=dict(game="valorant",replay=True,rounds=rounds,video=dict(duration=31),
                 events=[dict(id=f"k{t}",type="kill",counted=True,t=t) for t in (8,16,26)])
        clips=highlights(doc)
        self.assertEqual([c["round"] for c in clips],[1,2,5])
        self.assertTrue(clips[1]["partial"])
        self.assertFalse(clips[0].get("partial"))

    def test_key_and_normal_gameplay(self):
        self.assertTrue(hud.replay_key(self.key))
        self.assertFalse(hud.replay_key(np.full_like(self.key,205)))
        self.assertFalse(hud.replay_key(np.zeros_like(self.key)))
        with tempfile.TemporaryDirectory() as tmp, patch("replay_hud.identify",return_value=None) as check:
            for _ in range(2):
                self.assertIsNone(hud.analyze(Path(__file__),{"duration":100},tmp))
            check.assert_called_once()

    def test_cancelled_before_sampling(self):
        stop=threading.Event()
        stop.set()
        with self.assertRaises(Cancelled):
            hud.identify("anything.mp4",25,stop)

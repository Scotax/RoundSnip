"""Integration tests using the actual engine, upstream fixtures and FFmpeg."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import clipper

FIXTURES = clipper.UPSTREAM / "engine/tests"
APEX = FIXTURES / "parity/media/knocks.mp4"


class ClipperTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        # Isolate analysis caches while still using the selected engine.
        engine = clipper._engine()
        self.enterContext(patch.dict(os.environ, ADITOR_ENGINE=str(engine)))
        self.enterContext(patch.object(clipper, "RUNTIME", self.folder))

    def test_planner_matches_all_upstream_examples(self):
        cases = json.loads((FIXTURES / "parity/phase_b.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cases["autoclip"]), 16)
        for case in cases["autoclip"]:
            with self.subTest(case=case["test"]):
                result = clipper.plan_clips(case["events"], case["duration"], **case["params"])
                self.assertEqual(result, case["expected"])

    def test_apex_detection_export_and_overwrite_protection(self):
        progress = []
        doc = clipper.analyze(APEX, force=True, progress=lambda t, d: progress.append(t))
        self.assertEqual(progress[-1], 12)
        self.assertEqual([(e["type"], e["t"]) for e in doc["events"]], [("knock", 1), ("knock", 6)])
        self.assertEqual(clipper.plan_clips(doc["events"], 12), [])
        clips = clipper.plan_clips(doc["events"], 12, n=2, before=0.5, after=1)
        self.assertEqual([(c["start"], c["end"]) for c in clips], [(0.5, 7)])
        path, = clipper.export_clips(APEX, clips, self.folder)
        original = Path(path).read_bytes()
        self.assertAlmostEqual(clipper._probe(path)["duration"], 6.5, places=2)
        with self.assertRaises(FileExistsError):
            clipper.export_clips(APEX, clips, self.folder)
        self.assertEqual(Path(path).read_bytes(), original)

    def test_valorant_hud_and_audio(self):
        # BANNER_REF from the native profile, normalized to 1920 x 1080.
        strip = FIXTURES / "fixtures/valorant/outlined-player-background.png"
        video = self.folder / "test with audio.mp4"
        subprocess.run([
            os.getenv("ADITOR_FFMPEG") or "ffmpeg", "-v", "error", "-n",
            "-loop", "1", "-framerate", "4", "-i", strip, "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=48000",
            "-vf", "pad=1920:1080:1316:84", "-t", "3", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-crf", "10", "-c:a", "aac", video,
        ], check=True)
        doc = clipper.analyze(video, "valorant")
        self.assertEqual([(e["type"], e["counted"]) for e in doc["events"]], [("kill", True)])
        clips = clipper.plan_clips(doc["events"], 3, n=1, after=2)
        path, = clipper.export_clips(video, clips, self.folder)
        streams = subprocess.check_output([
            os.getenv("ADITOR_FFPROBE") or "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_name,duration", "-of", "json", path,
        ])
        info = json.loads(streams)["streams"]
        self.assertEqual([s["codec_name"] for s in info], ["h264", "aac"])
        for stream in info:
            self.assertAlmostEqual(float(stream["duration"]), 2, delta=0.05)

    def test_external_events_via_cli(self):
        markers = self.folder / "moments.json"
        markers.write_text('[{"t":2},{"t":5},{"t":6,"counted":false}]', encoding="utf-8")
        data = subprocess.check_output([
            sys.executable, clipper.__file__, APEX, "--events", markers,
            "--min-events", "2", "--before", "1", "--after", "1", "--out", self.folder,
        ])
        result = json.loads(data)
        plan = json.loads(Path(result["plan"]).read_text(encoding="utf-8"))
        self.assertEqual(plan["game"], "external")
        self.assertEqual(result["files"], [])
        self.assertEqual(plan["clips"][0]["event_ids"], ["external-0", "external-1"])
        self.assertEqual((result["clips"][0]["start"], result["clips"][0]["end"]), (1, 6))

    def test_reject_bad_inputs(self):
        for records in [[{"t": -1}], [{"t": 13}], [{"t": float("nan")}],
                        [{"id": "same", "t": 2}, {"id": "same", "t": 3}]]:
            with self.assertRaises(ValueError):
                clipper.plan_clips(records, 12)
        with self.assertRaises(ValueError):
            clipper.plan_clips([], 12, n=0)
        with self.assertRaises(ValueError):
            clipper.export_clips(APEX, [{"start": 9, "end": 7}], self.folder)


if __name__ == "__main__":
    unittest.main()

"""Round grouping, stream boundaries and timeline mapping."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import clipper
from live_capture import Rolling
from studio_media import (Layout, highlights, clip_length, clip_spans, clip_marks,
                          source_at, elapsed_at, skip_to, output_path)


def recording(times, rounds, duration=200):
    return dict(video=dict(duration=duration),
                events=[dict(id=str(i), type="kill", counted=True, t=t)
                        for i,t in enumerate(times)],
                rounds=[dict(start=a, end=b) for a,b in rounds])


class RoundTests(unittest.TestCase):
    def test_first_kill_through_result_then_next_round(self):
        doc=recording([12,84,128,232],[(0,100),(100,165),(165,190),(190,240)],240)
        a,b,c=highlights(doc, gap=1, after=1)
        self.assertEqual([x["round"] for x in (a,b,c)],[1,2,4])
        self.assertEqual([clip_spans(x) for x in (a,b,c)],[[(6,100)],[(122,165)],[(226,240)]])
        self.assertEqual(a["marks"],[12,84])
        self.assertEqual(clip_length(a),94)
        self.assertEqual(skip_to(a,43),43)
        self.assertEqual(source_at(a,62),68)
        self.assertEqual(highlights(doc,minimum=2),[a])

    def test_result_banner_stays_in_its_own_clip(self):
        doc=recording([18,69,112],[(0,70),(70,150)],151)
        doc["game"]="valorant"
        for i,r in enumerate(doc["rounds"]):
            r.update(winner="ally",ally=i+1,enemy=0)
        a,b=highlights(doc)
        self.assertEqual(clip_spans(a),[(12,73)])
        self.assertEqual(clip_spans(b),[(106,151)])
        old=highlights(doc,full_round=False)[0]
        self.assertEqual(clip_spans(old),[(12,21),(63,72)])

    def test_distant_kills_and_minimum(self):
        doc = recording([99, 5, 11, 160, 97], [(0,110),(110,180)])
        a,b = highlights(doc,full_round=False)
        self.assertEqual(a["marks"], [5,11,97,99])
        self.assertEqual(a["event_ids"], ["1","2","4","0"])
        self.assertEqual(clip_spans(a), [(0,14),(91,102)])
        self.assertEqual(clip_length(a), 25)
        self.assertEqual(b["marks"], [160])
        self.assertEqual(highlights(doc, minimum=3,full_round=False), [a])
        continuous, = highlights(doc, minimum=3, skip_idle=False,full_round=False)
        self.assertEqual(clip_spans(continuous), [(0,102)])
        self.assertNotEqual(output_path(".", __file__, continuous, Layout()),
                            output_path(".", __file__, a, Layout()))

    def test_round_edges_and_new_matches(self):
        doc = recording([19,20,21,95], [(0,20),(20,40),(90,110)])
        a,b,c = highlights(doc, gap=20)
        self.assertEqual([a["marks"],b["marks"],c["marks"]], [[19],[20,21],[95]])
        self.assertEqual(a["end"], b["start"])
        self.assertEqual([(v["match"],v["round"]) for v in [a,b,c]],[(1,1),(1,2),(2,1)])

    def test_native_score_change_grace_and_outside_kills(self):
        doc = recording([5,47,50.75,53,76,130], [(30,50),(50,100)])
        doc["game"]="valorant"
        for i,r in enumerate(doc["rounds"]):
            r.update(winner="ally", ally=i+1, enemy=0)
        a,b = highlights(doc)
        self.assertEqual(a["marks"], [47,50.75])
        self.assertEqual(b["marks"], [53,76])
        clips=highlights(doc,include_extra=True)
        self.assertEqual([c["marks"] for c in clips],[[5],[47,50.75],[53,76],[130]])
        self.assertTrue(all(c["end"]<=n["start"] for c,n in zip(clips,clips[1:])))

    def test_trim_and_scrub(self):
        c, = highlights(recording([5,29,85],[(0,100)]),before=3,after=2,gap=6,full_round=False)
        self.assertEqual(clip_length(c), 15)
        self.assertEqual([source_at(c,t) for t in (0,5,6,10,15)],[2,26,27,82,87])
        self.assertEqual([elapsed_at(c,t) for t in (2,8,26,27,86)],[0,5,5,6,14])
        self.assertEqual(skip_to(c,7.08),26)
        self.assertEqual(skip_to(c,84),84)
        c.update(start=25,end=86)
        self.assertEqual(clip_spans(c),[(25,31),(82,86)])
        self.assertEqual(clip_marks(c),[29,85])

    def test_lead_in_after_every_jump(self):
        c,=highlights(recording([17,26,65,68,82],[(0,94)]),full_round=False)
        self.assertEqual(clip_spans(c),[(11,29),(59,71),(76,85)])
        for a,b in clip_spans(c):
            kills=[t for t in c["marks"] if a<=t<=b]
            self.assertEqual(kills[0]-a,6)
            self.assertEqual(b-kills[-1],3)

    def rolling(self, minimum=1):
        return Rolling(Path("."), Path("."), Layout(), lambda *_:None,
                       dict(before=3,after=2,gap=6,minimum=minimum),False)

    def test_live_round_waits_for_score_and_only_exports_once(self):
        roll=self.rolling()
        self.assertEqual(roll.ready(recording([3,65],[],70),0,False),[])
        doc=recording([3,65,103],[(0,90)],110)
        a,=roll.ready(doc,0,False)
        self.assertEqual(a["marks"],[3,65])
        self.assertEqual(clip_spans(a),[(0,90)])
        self.assertEqual(roll.ready(doc,0,False),[])
        doc=recording([2,28,92],[(0,15),(15,100)],110)
        b,=roll.ready(doc,75,False)
        self.assertEqual(b["marks"],[28,92])
        self.assertEqual(clip_spans(b),[(25,100)])
        self.assertEqual(roll.ready(doc,75,True),[])

    def test_live_minimum_and_stop_partial(self):
        roll=self.rolling(2)
        doc=recording([11,87,134],[(0,60)],150)
        self.assertEqual(roll.ready(doc,0,False),[])
        c,=roll.ready(doc,0,True)
        self.assertEqual(c["marks"],[87,134])

    def test_live_waits_for_reaction_and_handles_no_score(self):
        roll=self.rolling()
        self.assertEqual(roll.ready(recording([17,79],[(0,80)],81),0,False),[])
        a,=roll.ready(recording([17,79],[(0,80)],90),0,False)
        self.assertEqual(a["marks"],[17,79])
        roll=self.rolling()
        a,=roll.ready(recording([5,7,180],[],224),0,False)
        self.assertEqual(a["marks"],[5,7])
        b,=roll.ready(recording([5,7,180],[],224),0,True)
        self.assertEqual(b["marks"],[180])

    def test_landscape_cli_uses_rounds(self):
        path=clipper.UPSTREAM/"engine/tests/parity/media/knocks.mp4"
        doc=recording([1,8,11],[(0,10),(10,12)],12)
        doc["game"]="valorant"
        with TemporaryDirectory() as folder, patch.object(clipper,"analyze",return_value=doc):
            result=clipper.main([str(path),"--game","valorant","--before",".5","--after",".5",
                                 "--gap","3","--out",folder,"--export"])
            self.assertEqual([c["marks"] for c in result["clips"]],[[1,8],[11]])
            self.assertEqual(len(result["files"]),2)
            self.assertAlmostEqual(clipper._probe(result["files"][0])["duration"],9.5,delta=.1)
            short=clipper.main([str(path),"--game","valorant","--before",".5","--after",".5",
                                 "--gap","3","--out",folder,"--short-highlights"])
            self.assertEqual(clip_length(short["clips"][0]),2)

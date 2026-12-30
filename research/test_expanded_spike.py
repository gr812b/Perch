"""Dependency-light regression checks for research corpus/provenance and caches."""
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import baseline_spike as b
import build_corpus as builder
import expanded_spike as x


class Frame:
    shape = (360, 640, 3)


class FakeDetector:
    name = "ssd"
    def call(self, frame, region, size):
        # All regions see the same harmless synthetic object in native coordinates.
        return [{"box": [100., 100., 140., 140.], "score": .8}]


class TestResearch(unittest.TestCase):
    def test_corpus_hash_and_timestamp(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            audit = p/"audit"
            archive = p/"archive"
            spike = p/"spike"
            for d in (audit, archive, spike): d.mkdir()
            clip=audit/"a.mp4";clip.write_bytes(b"example")
            (audit/"manifest.json").write_text(json.dumps([{"id":3,"source":"a.mp4","sha256":builder.digest(clip)}]))
            (spike/"spike.py").write_text("PILOT_RUN = 'audit'\nPILOT = {3: {0: [[1,2,3,4]]}}\nraise RuntimeError('not executed')\n")
            (archive/"events.jsonl").write_text('{"event_id":"e","camera":"backyard","start":1,"end":2}\n')
            rec=archive/"recordings"/"2026-12-25"/"17"/"backyard"
            rec.mkdir(parents=True)
            (rec/"50.00.mp4").write_bytes(b"segment")
            m=builder.build(audit,archive,spike,p/"corpus.json")
            self.assertEqual(len(m["clips"]),2)
            self.assertEqual(m["clips"][0]["pilot"],{0:[[1,2,3,4]]})
            self.assertIsNotNone(m["clips"][1]["clock"])
            self.assertEqual(builder.build(audit,archive,spike,p/"corpus.json"),m)
            clip.write_bytes(b"changed")
            with self.assertRaises(ValueError):builder.build(audit,archive,spike,p/"other.json")

    def test_cache_resume_and_reference(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            clip={"id":"audit-3","dataset":"audit","pilot":{"0":[[100,100,140,140]]}}
            fake=FakeDetector()
            def frames(source):
                for i in range(26):yield i,i/25,Frame()
            b.DEVICE="cpu"
            with patch.object(b,"read_frames",frames),patch.object(b,"cv2",None,create=True),patch.object(b,"np",None,create=True):
                out=x.cache_path(p,"screen","ssd",clip)
                self.assertTrue(x.propose(fake,clip,p/"test.mp4","screen",out,time.monotonic()+5,[]))
                rows=x.records(out)
                self.assertEqual([r["frame"] for r in rows],[0,25])
                self.assertTrue(rows[0]["regions"])
                # A deadline cannot publish a completed-looking partial result.
                missing=x.cache_path(p,"screen","frcnn",clip)
                self.assertFalse(x.propose(fake,clip,p/"test.mp4","screen",missing,time.monotonic()-1,[]))
                self.assertFalse(missing.exists())
                for name in x.REFERENCE:
                    out=x.cache_path(p,"reference",name,clip)
                    self.assertTrue(x.propose(fake,clip,p/"test.mp4","reference",out,time.monotonic()+5,[]))
            ref=x.reference_map(p,clip)
            self.assertEqual(len(ref),26)
            self.assertEqual(ref[0],[[100.,100.,140.,140.]])
            result=x.summarize(p,[clip])
            m=result["screen"]["ssd"]["methods"]["full320@0.25"]
            self.assertEqual(m["pilot_tp"],1)
            self.assertEqual(m["reference_coverage_proxy"],1.0)
            self.assertFalse(x.replay_complete(p,clip,"ssd"))

    def test_appearance_assignment(self):
        try:
            import numpy as np
            from scipy.optimize import linear_sum_assignment
        except ImportError:
            self.skipTest("SciPy and NumPy are required in the research environment")
        from association import AppearanceTracker
        tracker=AppearanceTracker()
        a=[{"box":[10.,10.,30.,30.],"score":.9},{"box":[50.,10.,70.,30.],"score":.8}]
        with patch.object(tracker,"descriptor",return_value=None):
            first=tracker.step(a,None,0.,100,100)
            self.assertEqual([d["id"] for d in first],[1,2])
            weak=[{"box":[12.,10.,32.,30.],"score":.10}]
            second=tracker.step(weak,None,.2,100,100)
            self.assertEqual(next(d for d in second if d["id"]==1)["source"],"detector")
            self.assertEqual(len(tracker.step(None,None,1.,100,100)),0)

    def test_replay_serialization(self):
        import gzip
        try:
            import numpy as np
            import scipy
        except ImportError:
            self.skipTest("SciPy and NumPy are required in the research environment")
        from association import AppearanceTracker
        class FakeCV:
            COLOR_BGR2GRAY=1
            INTER_AREA=1
            @staticmethod
            def resize(im,size,interpolation=None):return np.zeros((size[1],size[0],3),dtype=np.uint8)
            @staticmethod
            def cvtColor(im,kind):return im[:,:,0]
        def frames(source):
            for j in range(11):yield j,j/25,np.zeros((80,120,3),dtype=np.uint8)
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            clip={"id":"audit-4","dataset":"audit","pilot":{}}
            cache=x.cache_path(p,"dense","ssd",clip);cache.parent.mkdir(parents=True)
            rows=[{"frame":i,"width":120,"height":80,"methods":{k:[{"box":[10.,10.,30.,30.],"score":.8}] for k in x.POLICIES},
                   "costs":{k:[.001,1] for k in x.POLICIES},"scene_change":False} for i in (0,5,10)]
            cache.write_text("".join(json.dumps(row)+"\n" for row in rows))
            with patch.object(b,"read_frames",frames),patch.object(b,"cv2",FakeCV,create=True),patch.object(b,"np",np,create=True),patch.object(b,"flow_box",side_effect=lambda prev,gray,box,*args:box),patch.object(b,"template",return_value=None),patch.object(b,"template_box",side_effect=lambda gray,box,*args:box),patch.object(AppearanceTracker,"descriptor",return_value=None):
                self.assertTrue(x.replay(p,clip,p/"source.mp4","ssd",time.monotonic()+20,False))
            dest=p/"replay"/"ssd"/"audit-4.json.gz"
            self.assertTrue(x.replay_complete(p,clip,"ssd"))
            with gzip.open(dest,"rt") as f:output=json.load(f)
            self.assertEqual(len(output["methods"]),48)
            self.assertEqual(len(output["times"]),11)
            summary=x.summarize(p,[clip])
            self.assertEqual(len(summary["replay"]["ssd"]["methods"]),60)
            self.assertEqual(summary["replay"]["ssd"]["methods"]["full-hold-5hz"]["measured_boxes"],3)

    def test_dataset_schedule(self):
        clips=[{"id":"audit-9","dataset":"audit","pilot":{"0":[]}}]+[{"id":f"archive-{i}","dataset":"archive","pilot":{}} for i in range(390)]
        all_,dense,ref=x.choose_clips(clips,0,24)
        self.assertEqual(len(all_),391)
        self.assertEqual(len(dense),391)
        self.assertEqual(len(ref),25)
        self.assertEqual(len({c["id"] for c in dense}),391)


if __name__=="__main__":unittest.main()

"""Small integration checks; no weights, media or production services required."""
import gzip
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import baseline_spike as b
import decision_spike as d
from association import AppearanceTracker


class FakeDetector:
    def __init__(self):
        self.calls=0
    def call(self,frame,region,size):
        self.calls+=1
        return [{"box":[20.,20.,50.,50.],"score":.8}]


class TestDecision(unittest.TestCase):
    def test_weak_support_and_expiry(self):
        tr=d.Associator("appearance",5)
        frame=np.zeros((80,120,3),dtype=np.uint8)
        strong={"box":[20.,20.,50.,50.],"score":.8,"eligible":True,"model":"a"}
        weak={**strong,"score":.1,"eligible":False}
        with patch.object(AppearanceTracker,"descriptor",return_value=None):
            self.assertEqual(tr.step([weak],frame,0),[])
            first=tr.step([strong],frame,.2)[0]
            second=tr.step([weak],frame,.4)[0]
            self.assertEqual(first["id"],second["id"])
            self.assertEqual(second["hits"],2)
            self.assertEqual(tr.step(None,frame,1.3),[])
            tr.reset()
            self.assertNotEqual(tr.step([strong],frame,1.4)[0]["id"],first["id"])

    def test_gpu_replay_cpu_actual_and_atomic(self):
        clip={"id":"audit-1","dataset":"audit","pilot":{"0":[[106.67,90,266.67,225]]}}
        c=d.CANDIDATES[0]
        source=Path("unused.mp4")
        def frames(source):
            for i in range(26):
                yield i,i/25,np.zeros((80,120,3),dtype=np.uint8)
        detector=FakeDetector()
        with tempfile.TemporaryDirectory() as td, patch.object(b,"read_frames",frames), patch.object(d.Search,"context",return_value=False), patch.object(d,"quality",return_value={"area":2000,"green":0.,"sharpness":10.}),patch.object(AppearanceTracker,"descriptor",return_value=None):
            root=Path(td)
            b.DEVICE="cpu"
            self.assertTrue(d.run_clip(root/"gpu",c,{c.model:detector},clip,source,{},time.monotonic()+10))
            self.assertEqual(detector.calls,6)
            p,stats=d.output_paths(root/"gpu",c.name,clip)
            v=json.loads(stats.read_text())
            self.assertEqual(v["methods"]["hold-5hz"]["detector_calls"],6)
            self.assertEqual(v["methods"]["appearance-2.5hz"]["detector_calls"],3)
            with gzip.open(p,"rt") as f:
                data=json.load(f)
            self.assertEqual(len(data["rows"]),26)
            self.assertTrue(data["evidence"]["appearance-5hz"])
            self.assertTrue(d.completed(root/"gpu",c.name,clip))
            self.assertTrue(d.run_clip(root/"cpu",c,{c.model:detector},clip,source,{},time.monotonic()+10,profile=("appearance",10)))
            self.assertEqual(detector.calls,9)
            self.assertFalse(d.run_clip(root/"timeout",c,{c.model:detector},clip,source,{},time.monotonic()-1))
            self.assertFalse(d.completed(root/"timeout",c.name,clip))
            s=d.summarize(root/"gpu",[clip],[c.name,"not-run"])
            self.assertEqual(s["common_clips"],["audit-1"])
            self.assertEqual(len(s["rows"]),4)

    def test_adaptive_and_cascade_are_bounded(self):
        frame=np.zeros((360,640,3),dtype=np.uint8)
        b.DEVICE="cpu"
        for c in d.CANDIDATES:
            models={name:FakeDetector() for name in c.model.split("+")}
            search=d.Search(c,models)
            boxes,raw,cost,calls=search.detect(frame,0)
            self.assertTrue(boxes)
            self.assertLessEqual(calls,6)
            self.assertEqual(calls,len(raw))
            if c.policy=="cascade":
                self.assertEqual(models["rtdetr-l"].calls,1)
                search.detect(frame,5)
                self.assertEqual(models["rtdetr-l"].calls,1)


if __name__=="__main__":
    unittest.main()

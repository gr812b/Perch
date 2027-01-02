"""Evidence contract tests; no downloaded model or real footage needed."""
import io
import json
import unittest
from unittest.mock import patch

import numpy as np
import baseline_spike as b
import decision_spike as d
import evidence_pilot as e
from association import AppearanceTracker


class Detector:
    def call(self, frame, region, size):
        return [{"box": [10., 10., 50., 50.], "score": .8},
                {"box": [70., 10., 110., 50.], "score": .7}]


class EvidenceTests(unittest.TestCase):
    def test_time_cadence_and_measured_only_samples(self):
        output = io.StringIO()
        frames = [(i, i/30, np.zeros((80, 120, 3), dtype=np.uint8)) for i in range(31)]
        b.DEVICE = "cpu"
        with patch.object(d.Search, "context", return_value=False), \
                patch.object(AppearanceTracker, "descriptor", return_value=None), \
                patch.object(d, "quality", return_value={"area": 1600, "sharpness": 12., "green": 0.}):
            result = e.track_frames(frames, Detector(), output)
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(result["frames"], 31)
        self.assertEqual(result["detector_calls"], 6)  # 30 fps video, not assumed 25
        self.assertEqual(len(result["tracks"]), 2)
        self.assertEqual(len(rows), 31)
        self.assertIsNone(rows[1]["measurements"])
        self.assertEqual(rows[1]["positions"][0]["source"], "estimated")
        for track in result["tracks"]:
            self.assertEqual(track["measured_count"], 6)
            self.assertGreater(track["estimated_count"], 0)
            for s in track["samples"]:
                self.assertEqual(s["source"], "detector")
                self.assertIsNotNone(rows[s["frame"]]["measurements"])

    def test_bad_crop_is_excluded_without_erasing_track(self):
        def row(i, t, green=0., area=1600, rank=1.):
            return {"frame": i, "seconds": t, "rank": rank,
                    "quality": {"green": green, "area": area}}
        samples = e.choose_samples([
            row(0, 0., green=1., rank=100.),
            row(1, .1, rank=10.),
            row(2, .2, rank=5.),
            row(3, .6, area=10, rank=100.),
            row(4, .8, rank=3.),
        ])
        self.assertEqual([s["frame"] for s in samples], [1, 4])

    def test_scene_discontinuity_does_not_join_existing_track(self):
        output = io.StringIO()
        frame = np.zeros((80, 120, 3), dtype=np.uint8)
        b.DEVICE = "cpu"
        with patch.object(d.Search, "context", return_value=False), \
                patch.object(AppearanceTracker, "descriptor", return_value=None), \
                patch.object(d, "quality", return_value={"area": 1600, "sharpness": 12., "green": 0.}):
            result = e.track_frames([(0, 0., frame), (1, .2, frame), (2, 1.3, frame)], Detector(), output)
        self.assertEqual(len(result["tracks"]), 4)
        self.assertTrue(json.loads(output.getvalue().splitlines()[-1])["timestamp_gap"])


if __name__ == "__main__":
    unittest.main()

"""Experimental motion/appearance assignment; deliberately separate from production."""
from __future__ import annotations

import math

from baseline_spike import fit, iou


class AppearanceTracker:
    """Two-stage global assignment, velocity extrapolation and weak HSV appearance cues.

    Not individual bird recognition: appearance is only a within-clip association cue.
    Unmatched predictions are explicitly estimated and expire.
    """
    def __init__(self):
        self.tracks = []
        self.next_id = 1

    @staticmethod
    def descriptor(frame, b):
        import cv2
        import numpy as np
        x, y, z, q = map(int, b)
        patch = frame[max(0, y):q, max(0, x):z]
        if patch.size == 0 or min(patch.shape[:2]) < 6:
            return None
        patch = cv2.resize(patch, (32, 32), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        h = cv2.calcHist([hsv], [0, 1], None, [12, 8], [0, 180, 0, 256]).ravel()
        return np.asarray(h / max(float(h.sum()), 1.0), dtype=np.float32)

    @staticmethod
    def cost(track, detection, descriptor):
        import numpy as np
        a, b = track["box"], detection["box"]
        dx = (a[0]+a[2]-b[0]-b[2])/2
        dy = (a[1]+a[3]-b[1]-b[3])/2
        dist = math.hypot(dx, dy)/max(12.0, math.hypot(a[2]-a[0], a[3]-a[1]), math.hypot(b[2]-b[0], b[3]-b[1]))
        overlap = iou(a, b)
        if overlap < .05 and dist > .85:
            return 1e4
        area_a = (a[2]-a[0])*(a[3]-a[1])
        area_b = (b[2]-b[0])*(b[3]-b[1])
        ratio = min(area_a, area_b)/max(area_a, area_b, 1)
        if ratio < .18:
            return 1e4
        appearance = .5
        if descriptor is not None and track["descriptor"] is not None:
            appearance = 1.0-float(np.minimum(descriptor, track["descriptor"]).sum())
        return .50*(1-overlap)+.30*min(dist, 1.0)+.20*appearance

    def step(self, measured, frame, t, w, h):
        from scipy.optimize import linear_sum_assignment
        import numpy as np
        self.tracks = [a for a in self.tracks if t-a["seen"] <= .75]
        for a in self.tracks:
            dx, dy = a["velocity"]
            dt = max(0, t-a["last"])
            b = a["box"]
            a["box"] = fit([b[0]+dx*dt, b[1]+dy*dt, b[2]+dx*dt, b[3]+dy*dt], w, h)
            a["last"] = t
            a["source"] = "estimated_appearance"
        self.tracks = [a for a in self.tracks if a["box"] is not None]
        if measured is not None:
            desc = [self.descriptor(frame, d["box"]) for d in measured]
            used = set()
            for high in (True, False):
                candidates = [j for j, d in enumerate(measured) if (d["score"] >= .25 if high else .05 <= d["score"] < .25)]
                available = [i for i in range(len(self.tracks)) if i not in used]
                matched = set()
                if candidates and available:
                    costs = np.array([[self.cost(self.tracks[i], measured[j], desc[j]) for j in candidates] for i in available])
                    ii, jj = linear_sum_assignment(costs)
                    for k, l in zip(ii, jj):
                        if costs[k, l] > .78:
                            continue
                        i, j = available[k], candidates[l]
                        a, d = self.tracks[i], measured[j]
                        old, b = a["measured_box"], d["box"]
                        dt = max(.04, t-a["seen"])
                        vel = ((b[0]+b[2]-old[0]-old[2])/(2*dt), (b[1]+b[3]-old[1]-old[3])/(2*dt))
                        a.update(box=b, measured_box=b, seen=t, last=t, velocity=vel, score=d["score"], source="detector")
                        if desc[j] is not None and high:
                            a["descriptor"] = desc[j] if a["descriptor"] is None else .75*a["descriptor"]+.25*desc[j]
                        matched.add(j)
                        used.add(i)
                if high:
                    for j in candidates:
                        if j in matched:
                            continue
                        d = measured[j]
                        self.tracks.append(dict(id=self.next_id, box=d["box"], measured_box=d["box"], seen=t,
                                                last=t, velocity=(0., 0.), score=d["score"], source="detector",
                                                descriptor=desc[j]))
                        used.add(len(self.tracks)-1)
                        self.next_id += 1
        return [{k: a[k] for k in ("id", "box", "score", "source")} for a in self.tracks if t-a["seen"] <= .35]

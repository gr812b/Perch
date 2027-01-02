"""Final bounded visual-evidence comparison. Private media stays on this machine."""
from __future__ import annotations

import argparse
import collections
import gc
import gzip
import json
import math
import os
import random
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import baseline_spike as b
import expanded_spike as x
from association import AppearanceTracker


@dataclass(frozen=True)
class Candidate:
    name: str
    model: str
    policy: str
    high: float
    low: float
    size: int
    cadence: int = 5


CANDIDATES = (
    Candidate("yolo-n-full", "yolo11n", "full", .10, .05, 1280),
    Candidate("ssd-tiles", "ssd", "tiles", .10, .05, 320),
    Candidate("yolo-m-tiles", "yolo11m", "tiles", .15, .05, 640),
    Candidate("detr-full", "rtdetr-l", "full", .25, .10, 640),
    Candidate("detr-tiles", "rtdetr-l", "tiles", .40, .15, 640),
    Candidate("detr-adaptive", "rtdetr-l", "adaptive", .25, .10, 640),
    Candidate("detr-small-full", "rtdetr-v2-s", "full", .25, .10, 640),
    Candidate("detr-small-tiles", "rtdetr-v2-s", "tiles", .40, .15, 640),
    Candidate("detr-small-adaptive", "rtdetr-v2-s", "adaptive", .25, .10, 640),
    Candidate("cascade", "yolo11n+rtdetr-l", "cascade", .15, .05, 960),
)
SMALL_REPO = "PekingU/rtdetr_v2_r18vd"


def choose(clips, previous, archive_count):
    audit = sorted((c for c in clips if c["dataset"] == "audit"), key=lambda c: (not bool(c.get("pilot")), c["id"]))
    archive = sorted((c for c in clips if c["dataset"] == "archive"), key=lambda c: c["id"])
    random.Random(20261231).shuffle(archive)
    refs = [c for c in archive if all(x.cache_path(previous, "reference", m, c).is_file() for m in x.REFERENCE)]
    nonrefs = [c for c in archive if c not in refs]
    # Include the old reference scenes plus other, model-confidence-independent material.
    selected = refs[:archive_count // 2]
    selected += nonrefs[:archive_count - len(selected)]
    selected += [c for c in refs if c not in selected][:max(0, archive_count-len(selected))]
    # Pilot first to preserve matched labels even in a time-limited run; then interleave.
    pilot = [c for c in audit if c.get("pilot")]
    other = [c for c in audit if not c.get("pilot")]
    order = list(pilot)
    for i, c in enumerate(selected):
        if i % 2 == 0 and other:
            order.append(other.pop(0))
        order.append(c)
    return order + other


class SmallDetector:
    """Official RT-DETRv2-S; no remote code execution or uploaded media."""
    name = "rtdetr-v2-s"

    def __init__(self, path):
        import torch
        from transformers import RTDetrImageProcessor, RTDetrV2ForObjectDetection
        self.torch = torch
        self.processor = RTDetrImageProcessor.from_pretrained(str(path), local_files_only=True)
        self.model = RTDetrV2ForObjectDetection.from_pretrained(
            str(path), local_files_only=True, use_safetensors=True, disable_custom_kernels=True
        ).eval().to(b.DEVICE)
        self.bird = next(int(i) for i, label in self.model.config.id2label.items() if label.lower() == "bird")

    def call(self, frame, region, size):
        import numpy as np
        l, t, r, q = region
        crop = np.ascontiguousarray(frame[t:q, l:r, ::-1])
        inputs = self.processor(images=crop, return_tensors="pt", size={"height": size, "width": size})
        inputs = {k: v.to(b.DEVICE) for k, v in inputs.items()}
        with self.torch.inference_mode():
            result = self.processor.post_process_object_detection(
                self.model(**inputs), threshold=.025, target_sizes=[(q-t, r-l)]
            )[0]
        mask = result["labels"] == self.bird
        h, w = frame.shape[:2]
        out = []
        for box, score in zip(result["boxes"][mask].tolist(), result["scores"][mask].tolist()):
            box = b.fit([box[0]+l, box[1]+t, box[2]+l, box[3]+t], w, h)
            if box:
                out.append({"box": box, "score": float(score)})
        return out


def merge(detections):
    # Do not compare raw confidence as calibrated probability across models.
    # Strong birds take precedence over weak support; primary full measurement
    # precedes an overlapping supplemental proposal at the same eligibility.
    kept = []
    for d in sorted(detections, key=lambda a: (not a["eligible"], a["supplemental"], -a["score"])):
        if all(b.iou(d["box"], a["box"]) < .45 for a in kept):
            kept.append(d)
    return kept


class Search:
    def __init__(self, candidate, models):
        self.c = candidate
        self.models = models
        self.previous = []
        self.recent_motion = []
        self.last_gray = None

    def context(self, frame):
        cv2, np = b.cv2, b.np
        h, w = frame.shape[:2]
        gray = cv2.cvtColor(cv2.resize(frame, (640, 360)), cv2.COLOR_BGR2GRAY)
        changed = self.last_gray is not None and float(np.mean(cv2.absdiff(gray, self.last_gray) > 25)) > .45
        if changed:
            self.previous = []
            self.recent_motion = []
            self.last_gray = None
        if self.c.policy in ("adaptive", "cascade") and self.last_gray is not None:
            motion, _ = b.motion_regions(gray, self.last_gray, np.zeros_like(gray), w, h)
            self.recent_motion = (motion+self.recent_motion)[:12]
        self.last_gray = gray
        return changed

    def detect(self, frame, i):
        c = self.c
        h, w = frame.shape[:2]
        whole = (0, 0, w, h)
        tiles = b.grid(w, h, 2 if c.model == "yolo11m" else 3, 2)
        detections, raw = [], []
        calls = 0
        elapsed = 0.

        def query(name, region, size, high, low, supplemental=False):
            nonlocal calls, elapsed
            begin = time.perf_counter()
            found = self.models[name].call(frame, region, size)
            if b.DEVICE == "cuda":
                self.models[name].torch.cuda.synchronize()
            elapsed += time.perf_counter()-begin
            calls += 1
            accepted = []
            for d in found:
                if d["score"] >= low:
                    accepted.append({**d, "eligible": d["score"] >= high, "model": name,
                                     "region": region, "supplemental": supplemental})
            detections.extend(accepted)
            raw.append({"model": name, "region": region, "size": size, "boxes": accepted})
            return accepted

        if c.policy == "tiles":
            for region in tiles:
                query(c.model, region, c.size, c.high, c.low)
        elif c.policy == "cascade":
            base = query("yolo11n", whole, c.size, c.high, c.low)
            strong = [d["box"] for d in base if d["eligible"]]
            missing = any(not any(b.iou(p, q) >= .15 for q in strong) for p in self.previous)
            def motion_covered(region):
                return any(b.iou(region, b.around(q, w, h)) >= .35 for q in strong)
            unexplained = any(not motion_covered(r) for r in self.recent_motion)
            # Periodic stronger search catches stationary/novel birds even with no motion.
            if i % 25 == 0 or missing or unexplained or any(not d["eligible"] for d in base):
                query("rtdetr-l", whole, 640, .25, .10, True)
        else:
            base = query(c.model, whole, c.size, c.high, c.low)
            if c.policy == "adaptive":
                strong = [d["box"] for d in base if d["eligible"]]
                missing = [b.around(p, w, h) for p in self.previous
                           if not any(b.iou(p, q) >= .15 for q in strong)]
                weak = [b.around(d["box"], w, h) for d in base if not d["eligible"]]
                rois = missing + weak[:2] + self.recent_motion
                rois = [r for r in rois if not any(b.iou(r,b.around(q,w,h)) >= .45 for q in strong)]
                # One rotating tile every second, plus at most two uncertainty-driven ROIs.
                selected = [tiles[(i//25) % len(tiles)]] if i % 25 == 0 else []
                for r in rois:
                    if len(selected) >= 3:
                        break
                    if all(b.iou(r, p) < .65 for p in selected):
                        selected.append(r)
                for r in selected:
                    query(c.model, r, c.size, .40, .15, True)
        merged = merge(detections)
        self.previous = [d["box"] for d in merged if d["eligible"]][:12]
        self.recent_motion = []
        return merged, raw, elapsed, calls


class Associator:
    """Two-stage assignment: low-confidence measurements may extend, not start tracks."""
    def __init__(self, kind, stride):
        self.kind, self.stride = kind, stride
        self.tracks = []
        self.next_id = 1
        self.generation = 0

    def reset(self):
        self.tracks = []
        self.generation += 1

    def step(self, measured, frame, t):
        import numpy as np
        from scipy.optimize import linear_sum_assignment
        h, w = frame.shape[:2]
        self.tracks = [a for a in self.tracks if t-a["seen"] <= .8]
        for a in self.tracks:
            dx, dy = a["velocity"] if self.kind == "appearance" else (0., 0.)
            dt = max(0., t-a["last"])
            old = a["box"]
            a["box"] = b.fit([old[0]+dx*dt, old[1]+dy*dt, old[2]+dx*dt, old[3]+dy*dt], w, h)
            a.update(last=t, source="estimated")
        self.tracks = [a for a in self.tracks if a["box"] is not None]
        if measured is not None:
            desc = [AppearanceTracker.descriptor(frame,d["box"]) if self.kind == "appearance" else None for d in measured]
            matched_tracks = set()
            for high in (True, False):
                js = [j for j,d in enumerate(measured) if d["eligible"] == high]
                ii = [i for i in range(len(self.tracks)) if i not in matched_tracks]
                matched_dets = set()
                if ii and js:
                    costs = np.array([[AppearanceTracker.cost(self.tracks[i], measured[j], desc[j])
                                       if self.kind == "appearance" else (1-b.iou(self.tracks[i]["box"], measured[j]["box"]))
                                       for j in js] for i in ii])
                    aa, zz = linear_sum_assignment(costs)
                    for k, l in zip(aa, zz):
                        if costs[k,l] > (.78 if self.kind == "appearance" else .82):
                            continue
                        i,j = ii[k],js[l]
                        a,d = self.tracks[i],measured[j]
                        old,new = a["measured_box"],d["box"]
                        dt = max(.04,t-a["seen"])
                        velocity = ((new[0]+new[2]-old[0]-old[2])/(2*dt), (new[1]+new[3]-old[1]-old[3])/(2*dt))
                        if desc[j] is not None and high:
                            a["descriptor"] = desc[j] if a["descriptor"] is None else .75*a["descriptor"]+.25*desc[j]
                        a.update(box=new, measured_box=new, seen=t,last=t, velocity=velocity, source="detector",
                                 score=d["score"], model=d["model"], hits=a["hits"]+1)
                        matched_tracks.add(i)
                        matched_dets.add(j)
                if high:
                    for j in js:
                        if j in matched_dets:
                            continue
                        d = measured[j]
                        self.tracks.append(dict(id=f"{self.generation}:{self.next_id}",box=d["box"],
                                                measured_box=d["box"],seen=t,last=t,velocity=(0.,0.),score=d["score"],
                                                source="detector",model=d["model"],hits=1,descriptor=desc[j]))
                        matched_tracks.add(len(self.tracks)-1)
                        self.next_id += 1
        max_emit = .35 if self.stride == 5 else .55
        return [{k:a[k] for k in ("id","box","score","model","source","hits")}
                for a in self.tracks if t-a["seen"] <= max_emit]


def quality(frame, box):
    cv2, np = b.cv2, b.np
    l,t,r,q = map(int,box)
    crop = frame[t:q,l:r]
    if not crop.size:
        return {"area":0,"sharpness":0.,"green":1.}
    small = cv2.resize(crop,(96,96),interpolation=cv2.INTER_AREA).astype(np.float32)
    green = float(np.mean((small[:,:,1]>small[:,:,0]+55)&(small[:,:,1]>small[:,:,2]+55)))
    gray = cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
    return {"area":int(crop.shape[0]*crop.shape[1]),"sharpness":float(cv2.Laplacian(gray,cv2.CV_32F).var()),"green":green}


def output_paths(root, candidate, clip):
    dest = root/candidate/clip["id"]
    return dest.with_suffix(".json.gz"),dest.with_suffix(".summary.json")


def completed(root, candidate, clip):
    return all(p.is_file() for p in output_paths(root,candidate,clip))


def run_clip(root, candidate, models, clip, source, proxy, deadline, profile=None):
    """Actual detection at 5 Hz; static policies additionally replay alternate 2.5 Hz samples.
    Adaptive/cascade policies are not replayed as if they ran at an independent cadence.
    CPU profile performs exactly the selected cadence and a single tracker.
    """
    search = Search(candidate,models)
    specs = [(kind, stride) for kind in ("hold","appearance") for stride in
             ((5,10) if candidate.policy in ("full","tiles") else (5,))]
    if profile:
        specs = [profile]
    trackers = {s:Associator(*s) for s in specs}
    counter = {s:collections.Counter() for s in specs}
    all_tracks = {s:collections.Counter() for s in specs}
    measurements = {s:collections.Counter() for s in specs}
    evidence = {s:collections.defaultdict(list) for s in specs}
    trajectories = []
    seen = 0
    timestamps = []
    begin = time.perf_counter()
    last_log = begin
    stat_stride = 5 if not profile else profile[1]
    detector_total = 0.
    for i,t,frame in b.read_frames(source):
        if time.monotonic() >= deadline:
            return False
        seen += 1
        timestamps.append(t)
        if time.perf_counter()-last_log >= 30:
            print(f"  {candidate.name} {clip['id']} frame {i}, source {t:.1f}s",flush=True)
            last_log = time.perf_counter()
        h,w = frame.shape[:2]
        changed = search.context(frame)
        if changed:
            for tr in trackers.values():
                tr.reset()
        measured, raw, cost, calls = None, [], 0., 0
        if i%stat_stride == 0:
            start = time.perf_counter()
            measured,raw,cost,calls = search.detect(frame,i)
            detector_total += time.perf_counter()-start
        row = {"frame":i,"seconds":t,"scene_change":changed,"measurements":measured,"proposals":raw,"tracks":{}}
        for s,tr in trackers.items():
            c = counter[s]
            chosen = measured if i%s[1] == 0 else None
            if chosen is not None:
                c["detector_seconds"] += cost
                c["detector_calls"] += calls
            start = time.perf_counter()
            tracks = tr.step(chosen,frame,t)
            c["tracking_seconds"] += time.perf_counter()-start
            # Keep tentative tracks visible in research, separately score the confirmed-only view.
            truth = x.truth_for(clip,i,w,h)
            b.score(c,tracks,truth)
            x.proxy_score(c,tracks,proxy.get(i))
            confirmed = [d for d in tracks if d["hits"] >= 2]
            if truth is not None:
                pairs = b.matches(truth,[d["box"] for d in confirmed])
                c["confirmed_tp"] += len(pairs)
                c["confirmed_fp"] += len(confirmed)-len(pairs)
                c["confirmed_fn"] += len(truth)-len(pairs)
            for d in tracks:
                ident = d["id"]
                all_tracks[s][ident] += 1
                if d["source"] != "detector":
                    c["estimated_boxes"] += 1
                    continue
                c["measured_boxes"] += 1
                measurements[s][ident] += 1
                q = quality(frame,d["box"])
                c["green_flagged"] += q["green"] > .90
                c["usable_measurements_proxy"] += q["green"] <= .90 and q["area"] >= 32*32
                # Retain per-track quality and time, not a species ground truth claim.
                ranking = math.log1p(q["area"])+math.log1p(q["sharpness"])-20*q["green"]
                evidence[s][ident].append({"frame":i,"seconds":t,"box":d["box"],"score":d["score"],"quality":q,"rank":ranking})
            row["tracks"][method_name(s)] = tracks
        trajectories.append(row)
    if not seen:
        raise RuntimeError("No readable frames")
    duration = timestamps[-1]+(max(.001,(timestamps[-1]-timestamps[0])/(seen-1)) if seen>1 else .04)
    results, samples = {}, {}
    for s,c in counter.items():
        c["tracks"] = len(all_tracks[s])
        c["tracks_with_3_measurements"] = sum(v>=3 for v in measurements[s].values())
        c["singleton_measurement_tracks"] = sum(v==1 for v in measurements[s].values())
        c["source_seconds"] = duration
        results[method_name(s)] = dict(c)
        samples[method_name(s)] = {}
        for ident,rows in evidence[s].items():
            chosen = []
            for r in sorted(rows,key=lambda a:-a["rank"]):
                if r["quality"]["green"]>.90 or r["quality"]["area"]<32*32:
                    continue
                if all(abs(r["seconds"]-p["seconds"])>=.25 for p in chosen):
                    chosen.append(r)
                if len(chosen)==4:
                    break
            samples[method_name(s)][ident] = chosen
    dest,summary = output_paths(root,candidate.name,clip)
    dest.parent.mkdir(parents=True,exist_ok=True)
    tmp = dest.with_suffix(".partial")
    with gzip.open(tmp,"wt",encoding="utf-8",compresslevel=3) as f:
        json.dump({"clip":clip["id"],"rows":trajectories,"evidence":samples},f,separators=(",",":"))
    tmp.replace(dest)
    x.emit(summary,{"clip":clip["id"],"decoded_frames":seen,"duration":duration,"wall_seconds":time.perf_counter()-begin,
                    "detector_wall_seconds":detector_total,"methods":results})
    return True


def method_name(spec):
    return f"{spec[0]}-{25/spec[1]:g}hz"


def summarize(root, clips, names):
    complete = {name:[c["id"] for c in clips if completed(root,name,c)] for name in names}
    successful = [n for n,a in complete.items() if a]
    common = sorted(set.intersection(*(set(complete[n]) for n in successful))) if successful else []
    # A clip decoded to different lengths is not a matched comparison.
    by_id={c["id"]:c for c in clips}
    excluded=[]
    for clip_id in common:
        sizes=[json.loads(output_paths(root,n,by_id[clip_id])[1].read_text(encoding="utf-8"))["decoded_frames"] for n in successful]
        if len(set(sizes))!=1:
            excluded.append(clip_id)
    common=[i for i in common if i not in excluded]
    rows = []
    for n in successful:
        totals = collections.defaultdict(collections.Counter)
        for clip in clips:
            if clip["id"] not in common:
                continue
            d = json.loads(output_paths(root,n,clip)[1].read_text(encoding="utf-8"))
            for method,v in d["methods"].items():
                totals[method].update(v)
        for method,c in totals.items():
            tp,fp,fn=c["pilot_tp"],c["pilot_fp"],c["pilot_fn"]
            ref=c["reference_agreed_boxes"]
            rows.append({"candidate":n,"method":method,"f1":round(2*tp/max(1,2*tp+fp+fn),4),
                         "coverage":round(c["reference_matches"]/ref,4) if ref else None,
                         "unmatched_per_reference_frame":round(c["boxes_unmatched_to_reference"]/max(1,c["reference_frames"]),4),
                         "detector_rtf":round(c["detector_seconds"]/max(.001,c["source_seconds"]),4),
                         **x.render_stats(c)})
    return {"completed":complete,"common_clips":common,"decode_length_mismatch":excluded,"rows":rows}


def shortlist(result):
    """Only select among the shared set; a proposal, not evidence of field accuracy."""
    rows = [r for r in result["rows"] if r.get("pilot_truth",0)==30 and r.get("pilot_frames",0)==40 and r["coverage"] is not None]
    if not rows:
        return []
    # Pick highest coverage/F1 with unmatched penalty, then choose a speed competitor.
    # Scores are exploratory, fixed before running; proxy is not independent ground truth.
    def merit(r):
        return .65*r["f1"] + .35*r["coverage"] - .08*min(3.,r["unmatched_per_reference_frame"])
    winners=[]
    for names in (("detr-full",),("detr-tiles","detr-adaptive"),("detr-small-full","detr-small-tiles","detr-small-adaptive"),
                  ("cascade",),("ssd-tiles","yolo-m-tiles"),("yolo-n-full",)):
        v=[r for r in rows if r["candidate"] in names]
        if v:
            best=max(merit(r) for r in v)
            winners.append(min((r for r in v if merit(r)>=best-.025),key=lambda r:r["detector_rtf"]))
    return winners


def read_result(root, name, clip):
    with gzip.open(output_paths(root,name,clip)[0],"rt",encoding="utf-8") as f:
        return json.load(f)


def review(root, base, clips, result, winners):
    """Aligned contact sheets: disagreements plus the same images for every candidate."""
    import cv2
    import numpy as np
    if not winners:
        return
    chosen = [c for c in clips if c["id"] in result["common_clips"] and
              c["id"] in ("audit-274","audit-280","audit-259","audit-192","audit-336","audit-105")]
    chosen += [c for c in clips if c["id"] in result["common_clips"] and c["dataset"]=="archive"][:4]
    dest = root/"review"
    dest.mkdir(exist_ok=True)
    for clip in chosen:
        data = [read_result(root/"gpu",r["candidate"],clip) for r in winners]
        maps = [{r["frame"]:r for r in d["rows"]} for d in data]
        common = sorted(set.intersection(*(set(m) for m in maps)))
        if not common:
            continue
        def disagree(i):
            boxes = [[d["box"] for d in m[i]["tracks"][w["method"]]] for m,w in zip(maps,winners)]
            return sum(len(a)+len(z)-2*len(b.matches(a,z)) for k,a in enumerate(boxes) for z in boxes[k+1:])
        # One disagreement and two temporal checks, fixed independently of labels.
        indices = sorted({common[len(common)//4],common[len(common)//2],max(common,key=disagree)})
        selected = {}
        # Export a few actual native-resolution measured crops per candidate,
        # alongside the downscaled aligned overlays. No predicted-box crops.
        crop_requests=collections.defaultdict(list)
        for w,d in zip(winners,data):
            tracks=d["evidence"][w["method"]]
            for ident,examples in sorted(tracks.items(),key=lambda item:-len(item[1]))[:2]:
                for e in examples[:3]:
                    crop_requests[e["frame"]].append((w["candidate"],ident,e["box"]))
        last=max(indices+list(crop_requests))
        for i,t,frame in b.read_frames(x.source_path(base,clip)):
            if i in indices:
                selected[i]=frame.copy()
            for candidate,ident,box in crop_requests.get(i,[]):
                h,w=frame.shape[:2]
                l,t,r,q=box
                px,py=(r-l)*.1,(q-t)*.1
                crop=frame[max(0,int(t-py)):min(h,math.ceil(q+py)),max(0,int(l-px)):min(w,math.ceil(r+px))]
                if crop.size:
                    folder=dest/clip["id"]/candidate
                    folder.mkdir(parents=True,exist_ok=True)
                    cv2.imwrite(str(folder/f"track-{ident.replace(':','-')}-frame-{i:04d}.jpg"),crop,[cv2.IMWRITE_JPEG_QUALITY,95])
            if i>=last:
                break
        panels = []
        for i in indices:
            if i not in selected:
                continue
            frame=selected[i]
            height,width = frame.shape[:2]
            line=[]
            for w,m in zip(winners,maps):
                canvas=cv2.resize(frame,(640,360))
                cv2.rectangle(canvas,(0,0),(640,38),(20,20,20),-1)
                cv2.putText(canvas,f"{w['candidate']} {w['method']}",(8,16),cv2.FONT_HERSHEY_SIMPLEX,.45,(255,255,255),1)
                cv2.putText(canvas,f"frame {i}  {m[i]['seconds']:.2f}s",(8,32),cv2.FONT_HERSHEY_SIMPLEX,.4,(210,210,210),1)
                for d in m[i]["tracks"][w["method"]]:
                    l,t,r,q=map(round,[d["box"][0]*640/width,d["box"][1]*360/height,d["box"][2]*640/width,d["box"][3]*360/height])
                    color=(50,230,50) if d["source"]=="detector" else (0,190,255)
                    cv2.rectangle(canvas,(l,t),(r,q),color,2)
                    cv2.putText(canvas,f"{d['id']} {d['score']:.2f}",(l,max(45,t-4)),cv2.FONT_HERSHEY_SIMPLEX,.45,color,1)
                line.append(canvas)
            panels.append(np.concatenate(line,axis=1))
        if panels:
            cv2.imwrite(str(dest/(clip["id"]+".jpg")),np.concatenate(panels,axis=0),[cv2.IMWRITE_JPEG_QUALITY,90])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--previous",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--hours",type=float,default=6)
    parser.add_argument("--archive",type=int,default=48)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--cpu-clips",type=int,default=6)
    parser.add_argument("--models-dir",type=Path,default=x.LOCAL/"models")
    parser.add_argument("--skip-small",action="store_true")
    parser.add_argument("--plan",action="store_true")
    args=parser.parse_args()
    if not .1<=args.hours<=24 or args.archive<2 or args.cpu_clips<0 or args.threads<1:
        parser.error("Invalid workload")
    manifest=args.manifest.resolve()
    base=manifest.parent
    previous=args.previous.resolve()
    root=args.out.resolve()
    if root==previous or root==base or not root.is_relative_to(base):
        raise ValueError("Output must be a separate private data directory")
    data=json.loads(manifest.read_text(encoding="utf-8"))
    clips=choose(data["clips"],previous,args.archive)
    candidates=[c for c in CANDIDATES if not (args.skip_small and c.model=="rtdetr-v2-s")]
    print(json.dumps({"clips":len(clips),"pilot_frames":sum(len(c.get("pilot",{})) for c in clips),
                      "candidates":[c.name for c in candidates],"gpu_budget_hours":.8*args.hours,
                      "cpu_budget_hours":.2*args.hours},indent=2),flush=True)
    if args.plan:
        return
    for clip in clips:
        if x.digest(x.source_path(base,clip)) != clip["sha256"]:
            raise ValueError(f"Source hash mismatch: {clip['id']}")
    os.environ.setdefault("YOLO_CONFIG_DIR",str(x.LOCAL/"ultralytics-config"))
    os.environ.setdefault("YOLO_AUTOINSTALL","false")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY","1")
    cv2,np,torch=x.setup_runtime("cuda",args.threads,args.models_dir.resolve())
    root.mkdir(parents=True,exist_ok=True)
    # Reuse exact prior tested weights, no substitute checkpoints.
    names=("yolo11n","yolo11m","ssd","rtdetr-l")
    previous_cfg=json.loads((previous/"settings.json").read_text(encoding="utf-8"))
    if previous_cfg["manifest_sha256"] != x.digest(manifest):
        raise ValueError("Previous reference belongs to another manifest")
    weights={}
    for name in names:
        p=x.weight_path(b.MODELS,name)
        weights[name]=x.digest(p)
        if weights[name] != previous_cfg["weights"][name]:
            raise ValueError(f"Weight hash mismatch: {name}")
    errors={}
    small=None
    if not args.skip_small:
        try:
            from huggingface_hub import snapshot_download
            from importlib.metadata import version as package_version
            package_version("transformers")
            small=Path(snapshot_download(SMALL_REPO,revision="5650961749fa93567c0d46fc7f43ea4f9e914107",
                        local_dir=str(b.MODELS/"rtdetr-v2-s"),
                        allow_patterns=["config.json","preprocessor_config.json","model.safetensors"]))
            weights["rtdetr-v2-s"]={p.name:x.digest(p) for p in sorted(small.glob("*")) if p.is_file()}
            if "model.safetensors" not in weights["rtdetr-v2-s"]:
                raise RuntimeError("Missing official safetensors")
        except Exception as e:
            small=None
            errors["small_setup"]=f"{type(e).__name__}: {e}"
            print(f"Small model unavailable: {errors['small_setup']}; continuing other candidates.",flush=True)
    from importlib.metadata import version
    versions={p:version(p) for p in ("torch","torchvision","ultralytics","opencv-python")}
    if small:
        versions["transformers"]=version("transformers")
    config={"manifest":x.digest(manifest),"previous":x.digest(previous/"settings.json"),"weights":weights,
            "reference":{c["id"]:x.reference_fingerprint(previous,c) for c in clips},"clips":[c["id"] for c in clips],
            "candidates":[c.__dict__ for c in candidates],"gpu":torch.cuda.get_device_name(0),"versions":versions,
            "code":{p.name:x.digest(p) for p in (Path(__file__),Path(x.__file__),Path(b.__file__),Path(__file__).with_name("association.py"))},
            "threads":args.threads,"cpu_clips":args.cpu_clips}
    cfg=root/"settings.json"
    if cfg.exists() and json.loads(cfg.read_text(encoding="utf-8"))!=config:
        raise ValueError("Incompatible existing run settings; use a new output directory")
    x.emit(cfg,config)
    errpath=root/"errors.json"
    if errpath.exists():
        errors={**json.loads(errpath.read_text(encoding="utf-8")),**errors}
    proxies={c["id"]:x.reference_map(previous,c) for c in clips}
    start=time.monotonic()
    end=start+args.hours*3600
    gpu_end=start+.8*args.hours*3600 if args.cpu_clips else end
    def get_models(c):
        return {name:(SmallDetector(small) if name=="rtdetr-v2-s" else x.Detector(name)) for name in c.model.split("+")}
    active=[c for c in candidates if c.model!="rtdetr-v2-s" or small is not None]
    for j,c in enumerate(active):
        deadline=time.monotonic()+max(0,gpu_end-time.monotonic())/(len(active)-j)
        models={}
        try:
            if deadline<=time.monotonic():
                break
            if all(completed(root/"gpu",c.name,clip) for clip in clips):
                continue
            models=get_models(c)
            for i,clip in enumerate(clips):
                if time.monotonic()>=deadline or shutil.disk_usage(root).free<5*1024**3:
                    break
                if completed(root/"gpu",c.name,clip):
                    continue
                key=f"gpu/{c.name}/{clip['id']}"
                try:
                    print(f"GPU {c.name}: {clip['id']} ({i+1}/{len(clips)})",flush=True)
                    if not run_clip(root/"gpu",c,models,clip,x.source_path(base,clip),proxies[clip["id"]],deadline):
                        break
                    errors.pop(key,None)
                except Exception as e:
                    errors[key]=f"{type(e).__name__}: {e}"
                    print(f"FAILED {key}: {errors[key]}",flush=True)
                    if "out of memory" in str(e).lower():
                        break
        except Exception as e:
            errors[f"gpu/{c.name}/setup"]=f"{type(e).__name__}: {e}"
            print(errors[f"gpu/{c.name}/setup"],flush=True)
        finally:
            models.clear()
            gc.collect()
            torch.cuda.empty_cache()
            x.emit(errpath,errors)
    result=summarize(root/"gpu",clips,[c.name for c in candidates])
    winners=shortlist(result)
    result["shortlist"]=winners
    x.emit(root/"gpu-summary.json",result)
    print(f"Shared GPU clips: {len(result['common_clips'])}; shortlist: {[w['candidate'] for w in winners]}",flush=True)
    # Real standalone CPU timing with one tracker and actual inference cadence; desktop, not target server.
    b.DEVICE="cpu"
    torch.set_num_threads(min(2,args.threads))
    common=[c for c in clips if c["id"] in result["common_clips"]]
    pilot=[c for c in common if c.get("pilot")]
    ref=[c for c in common if c["dataset"]=="archive" and proxies[c["id"]]]
    others=[c for c in common if c not in pilot and c not in ref]
    cpu_subset=(pilot[:2]+ref[:2]+others[:max(0,args.cpu_clips-4)])[:args.cpu_clips]
    cpu_subset+=( [c for c in common if c not in cpu_subset][:max(0,args.cpu_clips-len(cpu_subset))] )
    cpu_result={}
    for j,w in enumerate(winners if args.cpu_clips else []):
        deadline=time.monotonic()+max(0,end-time.monotonic())/(len(winners)-j)
        c=next(c for c in candidates if c.name==w["candidate"])
        method=w["method"]
        kind,rate=method.rsplit("-",1)
        spec=(kind,5 if rate=="5hz" else 10)
        target=root/"cpu"/method
        models={}
        try:
            if deadline<=time.monotonic():
                break
            models=get_models(c)
            for clip in cpu_subset:
                if time.monotonic()>=deadline:
                    break
                if completed(target,c.name,clip):
                    continue
                print(f"CPU {c.name}/{method}: {clip['id']}",flush=True)
                if not run_clip(target,c,models,clip,x.source_path(base,clip),{},deadline,profile=spec):
                    break
        except Exception as e:
            errors[f"cpu/{c.name}/{method}"]=f"{type(e).__name__}: {e}"
            print(errors[f"cpu/{c.name}/{method}"],flush=True)
        finally:
            models.clear()
            gc.collect()
        cpu_result[c.name]=[json.loads(output_paths(target,c.name,clip)[1].read_text(encoding="utf-8"))
                            for clip in cpu_subset if completed(target,c.name,clip)]
    x.emit(root/"cpu-summary.json",cpu_result)
    b.DEVICE="cpu"
    try:
        review(root,base,clips,result,winners)
    except Exception as e:
        errors["review"]=f"{type(e).__name__}: {e}"
    x.emit(errpath,errors)
    lines=["Final comparison — pilot is reused, not held-out; reference is not truth.",
           f"Shared GPU clips: {len(result['common_clips'])}/{len(clips)}",
           "Completed clips: "+str({n:len(v) for n,v in result["completed"].items()}),
           "Decode-length mismatches excluded: "+str(result["decode_length_mismatch"]),
           "candidate                 method              F1 confirmedF1 proxy  unmatch/frame GPU-detector-RTF tracks>=3/total"]
    for r in sorted(result["rows"],key=lambda r:-r["f1"]):
        tp,fp,fn=(r.get(k,0) for k in ("confirmed_tp","confirmed_fp","confirmed_fn"))
        cf1=2*tp/max(1,2*tp+fp+fn)
        lines.append(f"{r['candidate']:25} {r['method']:18} {r['f1']:.3f} {cf1:.3f} {str(r['coverage']):6} {r['unmatched_per_reference_frame']:8.3f} {r['detector_rtf']:8.3f} {r.get('tracks_with_3_measurements',0)}/{r.get('tracks',0)}")
    lines.append("\nCPU shortlist (desktop, standalone decode+tracking+inference+output):")
    shared_cpu=set.intersection(*(set(r["clip"] for r in v) for v in cpu_result.values())) if cpu_result else set()
    lines.append(f"Shared CPU clips: {len(shared_cpu)}/{len(cpu_subset)}")
    for w in winners:
        rows=[d for d in cpu_result.get(w["candidate"],[]) if d["clip"] in shared_cpu]
        duration=sum(r["duration"] for r in rows)
        wall=sum(r["wall_seconds"] for r in rows)
        rate=f"{wall/duration:.3f}" if duration else "unmeasured"
        lines.append(f"{w['candidate']:25} {w['method']:18} CPU RTF={rate} ({len(rows)} matched clips)")
    if not winners:
        lines.append("No shortlist: full common pilot/reference coverage required. Resume rather than rank unequal subsets.")
    lines.append(f"Errors: {len(errors)}; review sheets: {root/'review'}")
    (root/"report.txt").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("\n".join(lines),flush=True)
    if not result["rows"]:
        raise RuntimeError("No comparable completed candidates")


if __name__=="__main__":
    main()

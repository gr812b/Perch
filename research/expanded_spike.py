"""Resumable offline detector/association research over a frozen native-video corpus.

No ground truth is inferred from Frigate or a model. A dense cross-model intersection
is used only as a reference proxy. Results and model weights remain local.
"""
from __future__ import annotations

import argparse
import collections
import gc
import gzip
import hashlib
import json
import math
import os
import random
import shutil
import time
import traceback
from pathlib import Path

import baseline_spike as b
from association import AppearanceTracker

LOCAL = Path(__file__).resolve().parent / "data"
SCREEN = ("yolo11n", "ssd", "yolo11s", "frcnn", "yolo11m", "rtdetr-l")
DENSE = ("ssd", "yolo11n", "yolo11m")
REFERENCE = ("ssd", "yolo11m")
POLICIES = ("full", "tiles", "motion", "background", "history", "cascade", "hybrid", "rotate")
CUTS = (.05, .10, .15, .25, .40)
TRACK_POLICIES = ("full", "tiles", "background", "cascade", "hybrid", "rotate")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def emit(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name+".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=True), encoding="utf-8")
    tmp.replace(path)


def records(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def cache_path(root, phase, model, clip):
    return root / phase / model / (clip["id"]+".jsonl")


def truth_for(clip, i, w, h):
    boxes = clip.get("pilot", {}).get(str(i))
    if boxes is None:
        return None
    return [[x*w/640, y*h/360, z*w/640, q*h/360] for x,y,z,q in boxes]


def source_path(base, clip):
    path = (base / clip["source"]).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise ValueError(f"Missing or unsafe source for {clip['id']}")
    return path


def choose_clips(clips, dense_count, ref_count):
    # Interleave time-spread archive material with the audit, putting pilot
    # frames first. A deterministic seeded shuffle permits comparable prefixes.
    audit = sorted((c for c in clips if c["dataset"] == "audit"), key=lambda c: (not bool(c.get("pilot")), c["id"]))
    archive = sorted((c for c in clips if c["dataset"] == "archive"), key=lambda c: c["id"])
    rng = random.Random(20261229)
    rng.shuffle(archive)
    combined = []
    ai = iter(audit)
    for i,c in enumerate(archive):
        if i % 3 == 0:
            a = next(ai, None)
            if a is not None:
                combined.append(a)
        combined.append(c)
    combined.extend(ai)
    if not archive:
        combined = audit
    dense_ids = {c["id"] for c in archive[:dense_count or len(archive)]}
    dense = [c for c in combined if c["dataset"] == "audit" or c["id"] in dense_ids]
    # Dense every-frame reference: independent from the predictions, not selected by confidence.
    ref_ids = {c["id"] for c in archive[:ref_count]}
    reference = [c for c in combined if c.get("pilot") or c["id"] in ref_ids]
    return combined, dense, reference


def setup_runtime(device, threads, models):
    import cv2
    import numpy as np
    import torch
    cv2.setNumThreads(1)
    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    if device == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA requested but unavailable")
        torch.zeros(1, device="cuda").add_(1)
        torch.cuda.synchronize()
    b.cv2, b.np, b.DEVICE, b.MODELS = cv2, np, device, models
    b.MAX_SECONDS = 120
    return cv2, np, torch


def weight_path(models, name):
    return models / (name+(".pth" if name in ("ssd", "frcnn") else ".pt"))


def prepare(models, previous, names):
    """Reuse previously verified official assets; obtain newer official checkpoints."""
    from ultralytics import RTDETR, settings
    import torch
    settings.update({"sync": False})
    models.mkdir(parents=True, exist_ok=True)
    if previous:
        settings_path = previous / "settings.json"
        old = json.loads(settings_path.read_text(encoding="utf-8")).get("models", {}) if settings_path.exists() else {}
        for name in names:
            src = weight_path(previous/"models", name)
            dst = weight_path(models, name)
            if not dst.exists() and src.is_file() and old.get(name) == digest(src):
                shutil.copy2(src, dst)
    b.MODEL_SET = tuple(n for n in names if n != "rtdetr-l")
    b.MODELS = models
    b.prep()
    if "rtdetr-l" in names and not weight_path(models, "rtdetr-l").exists():
        RTDETR(str(weight_path(models, "rtdetr-l")))
    missing = [name for name in names if not weight_path(models, name).is_file()]
    if missing:
        raise RuntimeError(f"Missing official weights: {missing}")


class Detector(b.Detector):
    def __init__(self, name):
        if name != "rtdetr-l":
            super().__init__(name)
        else:
            import torch
            from ultralytics import RTDETR, settings
            settings.update({"sync":False})
            self.name, self.torch = name, torch
            self.model = RTDETR(str(weight_path(b.MODELS, name)))
            self.bird = next(i for i,v in self.model.names.items() if v == "bird")


def recipes(name,w,h):
    if name != "rtdetr-l":
        return b.configs(name,w,h)
    whole = (0,0,w,h)
    return {"full640":[(whole,640)],"tiles3":[(r,640) for r in b.grid(w,h,3,2)]}


def add_context(row, clip, events):
    if clip["dataset"] == "archive" and clip.get("clock") is not None:
        clock = clip["clock"]+row["seconds"]
        row["known_event_context"] = any(e["camera"] == clip["camera"] and e["start"] <= clock <= e["end"] for e in events)
    else:
        row["known_event_context"] = None
    return row


def propose(det, clip, source, phase, dest, deadline, events):
    """One atomic cache per model/clip. Partial jobs are discarded and retried."""
    cv2, np = b.cv2, b.np
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_suffix(".partial")
    stride = {"screen":25,"dense":5,"reference":1}[phase]
    history = {p:[] for p in POLICIES}
    bg = cv2.createBackgroundSubtractorMOG2(history=100,varThreshold=24,detectShadows=False) if phase=="dense" else None
    started = time.perf_counter()
    prev, recent = None, []
    scene_change = False
    n = 0
    with temp.open("w",encoding="utf-8") as f:
        for i,t,frame in b.read_frames(source):
            if time.monotonic() >= deadline:
                return False
            h,w = frame.shape[:2]
            if phase == "dense":
                gray = cv2.cvtColor(cv2.resize(frame,(640,360)),cv2.COLOR_BGR2GRAY)
                if prev is not None and float(np.mean(cv2.absdiff(gray,prev)>25)) > .45:
                    # Large scene change: discard history; do not build a feeder coordinate prior.
                    history = {p:[] for p in POLICIES}
                    recent = []
                    bg = cv2.createBackgroundSubtractorMOG2(history=100,varThreshold=24,detectShadows=False)
                    scene_change = True
                    prev = None
                motion, background = b.motion_regions(gray,prev,bg.apply(gray),w,h)
                prev = gray
                recent = (motion+recent)[:15]
            if i%stride:
                continue
            calls = b.FrameCalls(det, frame)
            whole = (0,0,w,h)
            tiles = b.grid(w,h,3,2)
            size = 320 if det.name in ("ssd","frcnn") else 640
            result, cost = {}, {}
            if phase == "screen":
                queries = recipes(det.name,w,h)
            elif phase == "reference":
                # Independent heavy reference for all native frames on a subset.
                size_full = 320 if det.name == "ssd" else 1280
                queries = {"dense_reference":[(whole,size_full)]+[(r,size) for r in tiles]}
            else:
                queries = {}
                cycle = i//stride
                for policy in POLICIES:
                    rois = []
                    base = [(whole, 320 if det.name in ("ssd","frcnn") else 960)]
                    if policy == "tiles":
                        queries[policy] = base+[(r,size) for r in tiles]
                        continue
                    if policy == "full":
                        queries[policy] = base
                        continue
                    history[policy] = [(box,ts) for box,ts in history[policy] if t-ts<=1.]
                    if policy in ("history","hybrid","cascade","rotate"):
                        rois += [b.around(box,w,h) for box,_ in history[policy]]
                    if policy in ("motion","hybrid","rotate"):
                        rois += recent
                    if policy in ("background","hybrid","rotate"):
                        rois += background
                    if policy == "cascade":
                        initial,_,_ = b.run_regions(calls,base)
                        rois += [b.around(d["box"],w,h) for d in initial if d["score"]>=.05]
                    kept = []
                    for r in rois:
                        if all(b.iou(r,p)<.65 for p in kept):
                            kept.append(r)
                    exploration = tiles if scene_change or cycle%10==0 else [tiles[cycle%len(tiles)]]
                    if policy == "rotate" and not scene_change:
                        exploration=[tiles[cycle%len(tiles)]]
                    # This is an actual adaptive search, not a replay of dense reference boxes.
                    queries[policy] = base+[(r,size) for r in kept[:6]+exploration]
            for name, regions in queries.items():
                boxes, secs, num = b.run_regions(calls, regions)
                result[name], cost[name] = boxes, [secs,num]
                if phase == "dense":
                    history[name] = ([(d["box"],t) for d in boxes if d["score"]>=.15][:8]+history[name])[:12]
            row = {"frame":i,"seconds":t,"width":w,"height":h,"methods":result,"costs":cost,
                   "scene_change":scene_change if phase=="dense" else False,
                   "regions":[{"region":list(region),"size":size,"boxes":value[0],"seconds":value[1]} for (region,size),value in calls.cache.items()]}
            f.write(json.dumps(add_context(row,clip,events))+"\n")
            n+=1
            if phase == "dense":
                recent=[];scene_change=False
    if not n:
        raise RuntimeError("No decoded sampled frames")
    temp.replace(dest)
    emit(dest.with_suffix(".meta.json"),{"sampled_frames":n,"source_seconds":t,"wall_seconds":time.perf_counter()-started})
    return True


def reference_map(root, clip):
    paths = [cache_path(root,"reference",m,clip) for m in REFERENCE]
    if not all(p.is_file() for p in paths):
        return {}
    maps = [{r["frame"]:r for r in records(p)} for p in paths]
    output = {}
    for i in maps[0].keys() & maps[1].keys():
        aa,bb = [[d["box"] for d in m[i]["methods"]["dense_reference"] if d["score"]>=.15] for m in maps]
        # Equal-weight box average, not confidence calibration. No matched box does
        # not imply verified absence.
        output[i] = [[(a+z)/2 for a,z in zip(aa[j],bb[k])] for j,k,_ in b.matches(aa,bb,.30)]
    return output


def proxy_score(counter, boxes, proxy):
    if proxy is None:
        return
    counter["reference_frames"]+=1
    counter["reference_agreed_boxes"]+=len(proxy)
    pairs = b.matches(proxy, [d["box"] for d in boxes], .30)
    counter["reference_matches"]+=len(pairs)
    # Not false positives: models may disagree or both miss real birds.
    counter["boxes_unmatched_to_reference"]+=len(boxes)-len(pairs)


def render_stats(counter):
    result=b.metrics(counter)
    if counter["reference_agreed_boxes"]:
        result["reference_coverage_proxy"]=round(counter["reference_matches"]/counter["reference_agreed_boxes"],3)
    return result


def reference_fingerprint(root,clip):
    paths = [cache_path(root,"reference",m,clip) for m in REFERENCE]
    return [digest(p) for p in paths] if all(p.is_file() for p in paths) else None


def replay_complete(root,clip,model):
    dest=root/"replay"/model/(clip["id"]+".json.gz")
    done=dest.with_suffix(".summary.json")
    return (dest.is_file() and done.is_file() and
            json.loads(done.read_text(encoding="utf-8")).get("reference_fingerprint") == reference_fingerprint(root,clip))


def replay(root, clip, source, model, deadline, review):
    """Replay actual cached measurements at two cadences on each original frame."""
    cv2,np=b.cv2,b.np
    dest=root/"replay"/model/(clip["id"]+".json.gz")
    done=dest.with_suffix(".summary.json")
    if replay_complete(root,clip,model):
        return True
    path=cache_path(root,"dense",model,clip)
    if not path.is_file():
        return False
    rows = {r["frame"]:r for r in records(path)}
    proxy = reference_map(root,clip)
    specs=[(policy,kind,stride) for policy in TRACK_POLICIES
           for kind in ("hold","flow","template","appearance") for stride in (5,10)]
    def tracker(kind):
        return AppearanceTracker() if kind=="appearance" else b.Tracker(kind,True)
    tracked={s:tracker(s[1]) for s in specs}
    output={s:[] for s in specs}
    stats={s:collections.Counter() for s in specs}
    prev=None; times=[]; generation=0
    dest.parent.mkdir(parents=True,exist_ok=True)
    for i,t,frame in b.read_frames(source):
        if time.monotonic()>=deadline:
            return False
        h,w=frame.shape[:2]
        scale=min(1.,1280/w)
        gray=cv2.cvtColor(cv2.resize(frame,(round(w*scale),round(h*scale)),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
        row=rows.get(i)
        if row is not None and row.get("scene_change"):
            tracked={s:tracker(s[1]) for s in specs}
            prev=None;generation+=1
        times.append(t)
        for s,tr in tracked.items():
            policy,kind,stride=s
            measured=row["methods"][policy] if row is not None and i%stride==0 else None
            c=stats[s]
            if measured is not None:
                secs,calls=row["costs"][policy]
                c["detector_seconds"]+=secs;c["detector_calls"]+=calls
            started=time.perf_counter()
            if kind=="appearance":
                boxes=tr.step(measured,frame,t,w,h)
            else:
                boxes=b.serial(tr.step(measured,prev,gray,scale,t,w,h))
            c["tracking_seconds"]+=time.perf_counter()-started
            boxes=[{**d,"id":f"{generation}:{d['id']}"} for d in boxes]
            output[s].append(boxes)
            b.score(c,boxes,truth_for(clip,i,w,h))
            proxy_score(c,boxes,proxy.get(i))
            c["measured_boxes"]+=sum(d["source"]=="detector" for d in boxes)
            c["estimated_boxes"]+=sum(d["source"]!="detector" for d in boxes)
        prev=gray
    if not times:
        raise RuntimeError("No decoded replay frames")
    methods={}
    def name(s): return f"{s[0]}-{s[1]}-{25/s[2]:g}hz"
    for s,seq in output.items():
        c=stats[s]
        counts=collections.Counter(d["id"] for row in seq for d in row)
        observations=collections.Counter(d["id"] for row in seq for d in row if d["source"]=="detector")
        c["tracks"]=len(counts);c["short_tracks"]=sum(v<=3 for v in counts.values())
        c["tracks_with_3_measurements"]=sum(v>=3 for v in observations.values())
        methods[name(s)]=dict(c)
        if s[1] in ("flow","appearance") and s[2]==5:
            copy=[[dict(d) for d in row] for row in seq]
            begin=time.perf_counter()
            filled=b.offline_bridge(copy)
            bridge_seconds=time.perf_counter()-begin
            c2=collections.Counter()
            for i,boxes in enumerate(copy):
                b.score(c2,boxes,truth_for(clip,i,w,h));proxy_score(c2,boxes,proxy.get(i))
                c2["measured_boxes"]+=sum(d["source"]=="detector" for d in boxes)
                c2["estimated_boxes"]+=sum(d["source"]!="detector" for d in boxes)
            c2.update({k:c[k] for k in ("detector_seconds","detector_calls","tracking_seconds","tracks","short_tracks","tracks_with_3_measurements")})
            c2["offline_fill"]=filled
            c2["tracking_seconds"]+=bridge_seconds
            methods[name(s)+"-offline"]=dict(c2)
    # Store all causal trajectories and their exact frame indices; offline bridging is
    # reconstructable from the saved raw tracks and is never treated as a measurement.
    tmp=dest.with_suffix(".partial")
    with gzip.open(tmp,"wt",encoding="utf-8",compresslevel=3) as f:
        json.dump({"clip":clip["id"],"model":model,"times":times,"methods":{name(s):output[s] for s in specs}},f,separators=(",",":"))
    tmp.replace(dest)
    emit(done,{"clip":clip["id"],"methods":methods,"reference_fingerprint":reference_fingerprint(root,clip)})
    if review:
        save_evidence(root,clip,source,model,output,specs,times,deadline)
    return True


def save_evidence(root,clip,source,model,output,specs,times,deadline):
    """Native-resolution crop samples for selected causal tracks, not ground truth."""
    cv2,np=b.cv2,b.np
    chosen=[s for s in specs if s in (("tiles","hold",5),("hybrid","appearance",5),("hybrid","template",5))]
    dest=root/"evidence"/model/clip["id"]
    dest.mkdir(parents=True,exist_ok=True)
    # Select a bounded temporal sample per track. Prefer measured observations.
    candidates={}
    for s in chosen:
        per=collections.defaultdict(list)
        for i,row in enumerate(output[s]):
            for d in row:
                if d["source"]=="detector":
                    per[d["id"]].append((i,d))
        for ident,entries in per.items():
            if len(entries)<2:
                continue
            ix=sorted(set(round(j*(len(entries)-1)/max(1,min(4,len(entries))-1)) for j in range(min(4,len(entries)))))
            for k in ix:
                i,d=entries[k]
                candidates.setdefault(i,[]).append((s,d))
    if not candidates:
        return
    saved=[]
    # Restrict to representative clips, but preserve native pixels in each crop.
    for i,t,frame in b.read_frames(source):
        if time.monotonic()>=deadline: break
        for s,d in candidates.get(i,[]):
            x,y,z,q=map(int,d["box"]);patch=frame[max(0,y):q,max(0,x):z]
            if patch.size==0: continue
            ident=d["id"].replace(":","-")
            fname=f"{s[0]}-{s[1]}-{ident}-{i:05d}.jpg"
            if cv2.imwrite(str(dest/fname),patch,[cv2.IMWRITE_JPEG_QUALITY,95]):
                gray=cv2.cvtColor(patch,cv2.COLOR_BGR2GRAY)
                pixels=patch.astype(np.int16)
                severe_green=float(np.mean((pixels[:,:,1]>pixels[:,:,0]+35)&(pixels[:,:,1]>pixels[:,:,2]+35)))
                saved.append({"file":fname,"frame":i,"seconds":t,"box":d["box"],"source":d["source"],"track":d["id"],"policy":s[0],"tracker":s[1],
                              "width":patch.shape[1],"height":patch.shape[0],"laplacian_variance":float(cv2.Laplacian(gray,cv2.CV_64F).var()),"green_fraction":severe_green})
    emit(dest/"samples.json",saved)


def summarize(root,clips):
    result={"note":"Pilot accuracy is provisional; agreement reference is not ground truth. Archive context is not a negative label.",
            "screen":{},"dense":{},"reference":{},"replay":{}}
    proxies={clip["id"]:reference_map(root,clip) for clip in clips}
    for phase,models in (("screen",SCREEN),("dense",DENSE),("reference",REFERENCE)):
        for model in models:
            totals=collections.defaultdict(collections.Counter);done=[]
            for clip in clips:
                path=cache_path(root,phase,model,clip)
                if not path.is_file():continue
                done.append(clip["id"])
                for row in records(path):
                    truth=truth_for(clip,row["frame"],row["width"],row["height"])
                    for method,boxes in row["methods"].items():
                        for cutoff in CUTS:
                            c=totals[f"{method}@{cutoff:.2f}"]
                            filtered=[d for d in boxes if d["score"]>=cutoff]
                            b.score(c,filtered,truth)
                            if phase!="reference":proxy_score(c,filtered,proxies[clip["id"]].get(row["frame"]))
                            sec,n=row["costs"][method];c["detector_seconds"]+=sec;c["detector_calls"]+=n
                            if row.get("known_event_context") is False:
                                c["outside_known_event_frames"]+=1;c["outside_known_event_with_boxes"]+=bool(filtered)
            if done:
                result[phase][model]={"completed":done,"methods":{k:render_stats(c) for k,c in totals.items()}}
    for model in DENSE:
        totals=collections.defaultdict(collections.Counter);done=[]
        for clip in clips:
            path=root/"replay"/model/(clip["id"]+".json.summary.json")
            if not replay_complete(root,clip,model):continue
            data=json.loads(path.read_text(encoding="utf-8"));done.append(clip["id"])
            for name,stats in data["methods"].items():totals[name].update(stats)
        if done: result["replay"][model]={"completed":done,"methods":{name:render_stats(s) for name,s in totals.items()}}
    emit(root/"summary.json",result)
    # Small report for sharing; detailed JSON retains all threshold/method outputs.
    lines=["Completed clip counts (not detection accuracy):"]
    for phase in ("screen","dense","reference","replay"):
        for name,v in result[phase].items():lines.append(f"{phase:10} {name:12} {len(v['completed']):4}")
    for phase in ("screen","dense","replay"):
        lines.append(f"\n{phase.upper()}: provisional pilot scores (do not compare unequal pilot totals)")
        for model,data in result[phase].items():
            scores=[]
            for name,m in data["methods"].items():
                tp,fp,fn=m.get("pilot_tp",0),m.get("pilot_fp",0),m.get("pilot_fn",0)
                if tp+fn>0:
                    scores.append((2*tp/max(1,2*tp+fp+fn),name,tp,fp,fn,m))
            for item in sorted(scores,key=lambda a:(a[0],a[1]),reverse=True)[:8]:
                f,name,tp,fp,fn,m=item
                proxy=f"{m.get('reference_matches',0)}/{m.get('reference_agreed_boxes',0)}"
                lines.append(f"{model:10} {name:32} F1={f:.3f} TP={tp} FP={fp} FN={fn} proxy={proxy} inference_s={m.get('detector_seconds',0):.1f}")
    lines.append("\nThe reference is NOT ground truth. Raw proposals and trajectories are local.")
    (root/"report.txt").write_text("\n".join(lines)+"\n",encoding="utf-8")
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--previous-spike",type=Path)
    parser.add_argument("--models-dir",type=Path,default=LOCAL/"models")
    parser.add_argument("--device",choices=("cpu","cuda"),default="cuda")
    parser.add_argument("--hours",type=float,default=12)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--dense-archive",type=int,default=0,help="0 = all archive clips")
    parser.add_argument("--reference-archive",type=int,default=24)
    parser.add_argument("--plan",action="store_true")
    parser.add_argument("--skip-rtdetr",action="store_true")
    parser.add_argument("--phases",nargs="+",choices=("screen","dense","reference","replay"),default=["screen","dense","reference","replay"])
    args=parser.parse_args()
    if not .1<=args.hours<=72 or args.threads<1 or args.dense_archive<0 or args.reference_archive<0 or len(set(args.phases))!=len(args.phases):
        parser.error("Invalid budget or clip counts")
    manifest=args.manifest.resolve()
    data=json.loads(manifest.read_text(encoding="utf-8"))
    base=manifest.parent
    clips=data["clips"]; events=data["events"]
    screen,dense,reference=choose_clips(clips,args.dense_archive,args.reference_archive)
    sm=[m for m in SCREEN if not (args.skip_rtdetr and m=="rtdetr-l")]
    phases={"screen":(sm,screen),"dense":(DENSE,dense),"reference":(REFERENCE,reference),"replay":(DENSE,dense)}
    print(json.dumps({p:{"clips":len(c),"models":list(m)} for p,(m,c) in phases.items()},indent=2),flush=True)
    if args.plan:return
    root=args.out.resolve()
    models=args.models_dir.resolve()
    if root == base or not root.is_relative_to(base):
        raise ValueError("Output must be a separate local data subdirectory")
    # Before computing, verify all frozen inputs. No production server access.
    for clip in clips:
        if digest(source_path(base,clip))!=clip["sha256"]:
            raise ValueError(f"Source hash mismatch for {clip['id']}")
    os.environ.setdefault("YOLO_CONFIG_DIR",str(LOCAL/"ultralytics-config"))
    os.environ.setdefault("TORCH_HOME",str(LOCAL/"torch-cache"))
    os.environ.setdefault("YOLO_AUTOINSTALL","false")
    cv2,np,torch=setup_runtime(args.device,args.threads,models)
    model_names=list(dict.fromkeys(sm+list(DENSE)+list(REFERENCE)))
    prepare(models,args.previous_spike,model_names)
    torch.set_num_threads(args.threads)
    from importlib.metadata import version
    settings={"manifest_sha256":digest(manifest),"device":args.device,"gpu":torch.cuda.get_device_name(0) if args.device=="cuda" else None,
              "versions":{"torch":torch.__version__,"opencv":cv2.__version__,"ultralytics":version("ultralytics")},
              "weights":{m:digest(weight_path(models,m)) for m in model_names},
              "runner_sha256":digest(Path(__file__)),"association_sha256":digest(Path(__file__).with_name("association.py")),
              "baseline_sha256":digest(Path(__file__).with_name("baseline_spike.py")),
              "dense_archive":args.dense_archive,"reference_archive":args.reference_archive,"threads":args.threads,"models":model_names}
    root.mkdir(parents=True,exist_ok=True)
    cfg=root/"settings.json"
    if cfg.exists() and json.loads(cfg.read_text(encoding="utf-8"))!=settings:
        raise ValueError("Existing run has incompatible settings. Use another output directory.")
    if not cfg.exists():emit(cfg,settings)
    # Reserve time for each requested phase, redistribute unused time. Re-run same
    # command to fill missing jobs without repeating completed inference.
    weights={"screen":.32,"dense":.34,"reference":.20,"replay":.14}
    start=time.monotonic();finish=start+args.hours*3600
    errors={}
    errpath=root/"errors.json"
    if errpath.exists():errors=json.loads(errpath.read_text(encoding="utf-8"))
    for j,phase in enumerate(args.phases):
        names,selected=phases[phase]
        remain=max(0,finish-time.monotonic())
        phase_deadline=time.monotonic()+remain*weights[phase]/sum(weights[p] for p in args.phases[j:])
        for k,model in enumerate(names):
            model_deadline=time.monotonic()+max(0,phase_deadline-time.monotonic())/max(1,len(names)-k)
            if model_deadline<=time.monotonic():break
            d=None
            try:
                for idx,clip in enumerate(selected):
                    if time.monotonic()>=model_deadline or shutil.disk_usage(root).free<5*1024**3:break
                    key=f"{phase}/{model}/{clip['id']}"
                    dest=cache_path(root,phase,model,clip)
                    if phase!="replay" and dest.is_file():continue
                    if phase=="replay" and replay_complete(root,clip,model):continue
                    if phase=="replay" and not cache_path(root,"dense",model,clip).is_file():continue
                    try:
                        source=source_path(base,clip)
                        if phase=="replay":
                            complete=replay(root,clip,source,model,model_deadline,clip["id"] in {c["id"] for c in reference})
                        else:
                            if d is None:d=Detector(model)
                            complete=propose(d,clip,source,phase,dest,model_deadline,events)
                        if not complete:break
                        errors.pop(key,None)
                        print(f"{phase} {model}: {clip['id']} ({idx+1}/{len(selected)})",flush=True)
                    except Exception as e:
                        errors[key]=f"{type(e).__name__}: {e}"
                        emit(errpath,errors)
                        print(f"Failed {key}: {errors[key]}",flush=True)
                        # A model runtime/VRAM failure is not a negative detection.
                        if "out of memory" in str(e).lower() or d is None:break
                emit(errpath,errors)
            finally:
                del d
                gc.collect()
                if args.device=="cuda":torch.cuda.empty_cache()
        # Snapshot progress after every phase; cache files are resumable even after interruption.
        summarize(root,clips)
    result=summarize(root,clips)
    print((root/"report.txt").read_text(encoding="utf-8"))
    print(f"Run output: {root}")
    if not any(result[p] for p in args.phases):
        raise RuntimeError("No completed cache files for requested phases")


if __name__=="__main__":main()

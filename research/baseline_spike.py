"""Portable offline Perch baseline: no production DB or services. See README.md."""
import argparse
import collections
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import time
import traceback

# Only imported in the inference process, so the geometry self-test needs no ML.
LOCAL = Path(__file__).resolve().parent / "data"
ROOT = LOCAL / "runs"
SOURCE = LOCAL / "source"
MODELS = LOCAL / "models"
PILOT = {}
USE_PILOT = False
DEVICE = "cpu"
MODEL_SET = ("yolo11n", "yolo11s", "ssd", "frcnn", "yolov8n")

def atomic(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2))
    tmp.replace(path)

def iou(a, b):
    inter = max(0, min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    aa = (a[2]-a[0])*(a[3]-a[1]); bb = (b[2]-b[0])*(b[3]-b[1])
    return inter/max(1,aa+bb-inter)

def fit(box,w,h):
    x,y,z,q=box
    b=[max(0,min(w,float(x))),max(0,min(h,float(y))),max(0,min(w,float(z))),max(0,min(h,float(q)))]
    return b if b[2]-b[0]>=4 and b[3]-b[1]>=4 else None

def nms(boxes, threshold=.45):
    out=[]
    for d in sorted(boxes,key=lambda x:-x["score"]):
        if all(iou(d["box"],a["box"])<threshold for a in out):
            out.append(d)
    return out

def grid(w,h,nx,ny,overlap=.25):
    tw=math.ceil(w/(nx-(nx-1)*overlap))
    th=math.ceil(h/(ny-(ny-1)*overlap))
    return [(round(x*(w-tw)/max(1,nx-1)),round(y*(h-th)/max(1,ny-1)),
             round(x*(w-tw)/max(1,nx-1))+tw,round(y*(h-th)/max(1,ny-1))+th)
            for y in range(ny) for x in range(nx)]

def around(box,w,h,minimum=640,scale=2.4):
    x,y,z,q=box
    side=min(max(minimum,(z-x)*scale,(q-y)*scale),max(w,h))
    rw,rh=min(w,round(side)),min(h,round(side))
    left=max(0,min(w-rw,round((x+z-rw)/2)))
    top=max(0,min(h-rh,round((y+q-rh)/2)))
    return left,top,left+rw,top+rh

def matches(a,b,threshold=.3):
    pairs=sorted(((iou(x,y),i,j) for i,x in enumerate(a) for j,y in enumerate(b)),reverse=True)
    used_a=set();used_b=set();out=[]
    for score,i,j in pairs:
        if score<threshold: break
        if i not in used_a and j not in used_b:
            out.append((i,j,score));used_a.add(i);used_b.add(j)
    return out

def label_for(clip,idx,w,h):
    if not USE_PILOT or idx not in PILOT.get(clip,{}): return None
    return [[x*w/640,y*h/360,z*w/640,q*h/360] for x,y,z,q in PILOT[clip][idx]]

def score(counter,detections,truth):
    counter["frames"]+=1
    counter["frames_with_boxes"]+=bool(detections)
    counter["boxes"]+=len(detections)
    counter["multi_box_frames"]+=len(detections)>1
    if truth is not None:
        pairs=matches(truth,[d["box"] for d in detections])
        counter["pilot_frames"]+=1;counter["pilot_truth"]+=len(truth)
        counter["pilot_tp"]+=len(pairs)
        counter["pilot_fp"]+=len(detections)-len(pairs)
        counter["pilot_fn"]+=len(truth)-len(pairs)
        counter["pilot_iou_sum"]+=sum(p[2] for p in pairs)

def metrics(c):
    d=dict(c)
    if c["pilot_frames"]:
        tp,fp,fn=c["pilot_tp"],c["pilot_fp"],c["pilot_fn"]
        d["pilot_recall"]=round(tp/max(1,tp+fn),3) if tp+fn else None
        d["pilot_precision"]=round(tp/max(1,tp+fp),3) if tp+fp else None
        d["pilot_mean_matched_iou"]=round(c["pilot_iou_sum"]/tp,3) if tp else None
    return d

def read_frames(path):
    import cv2
    cap=cv2.VideoCapture(str(path))
    if not cap.isOpened(): raise RuntimeError(f"Cannot decode {path}")
    fps=cap.get(cv2.CAP_PROP_FPS) or 25.
    try:
        n=0; first=None; prev=-1
        while True:
            ok,frame=cap.read()
            if not ok: break
            # exact index is reproducible; relative time is decoder PTS where available.
            t=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            if first is None: first=t
            t-=first
            if t<=prev: t=max(n/fps,prev+1/fps)
            prev=t
            if t>=MAX_SECONDS: break
            yield n,t,frame
            n+=1
    finally: cap.release()

def model_names():
    return list(MODEL_SET)

def tv_load(name):
    from torchvision.models.detection import (
        ssdlite320_mobilenet_v3_large, SSDLite320_MobileNet_V3_Large_Weights,
        fasterrcnn_mobilenet_v3_large_320_fpn, FasterRCNN_MobileNet_V3_Large_320_FPN_Weights)
    if name=="ssd":
        typ=SSDLite320_MobileNet_V3_Large_Weights.DEFAULT
        m=ssdlite320_mobilenet_v3_large(weights=None,weights_backbone=None,score_thresh=.025)
    else:
        typ=FasterRCNN_MobileNet_V3_Large_320_FPN_Weights.DEFAULT
        m=fasterrcnn_mobilenet_v3_large_320_fpn(weights=None,weights_backbone=None,box_score_thresh=.025)
    return m.eval(),typ

def prep():
    # Only official Ultralytics and TorchVision model names; no external checkpoints.
    from ultralytics import YOLO, settings
    settings.update({"sync": False})
    import torch
    import shutil
    torch.set_num_threads(1)
    for name in [n for n in model_names() if n not in ("ssd", "frcnn")]:
        p=MODELS/(name+".pt")
        if p.exists(): continue
        try:
            YOLO(str(p))
            if not p.exists() and Path(p.name).exists(): shutil.move(p.name,p)
            if not p.is_file(): raise RuntimeError("Checkpoint not found")
        except Exception as e: print(f"SKIP download {name}: {e}",flush=True)
    for name in [n for n in model_names() if n in ("ssd", "frcnn")]:
        p=MODELS/(name+".pth")
        if p.exists():continue
        try:
            m,typ=tv_load(name)
            state=typ.get_state_dict(progress=True,check_hash=True)
            tmp=p.with_suffix(".tmp");torch.save(state,tmp);tmp.replace(p)
        except Exception as e: print(f"SKIP download {name}: {e}",flush=True)
    missing = [n for n in model_names() if not (MODELS / (n + (".pth" if n in ("ssd", "frcnn") else ".pt"))).is_file()]
    if missing:
        raise RuntimeError(f"Missing requested model checkpoints: {missing}")

class Detector:
    def __init__(self,name):
        self.name=name
        import torch
        self.torch=torch
        if name in ("ssd","frcnn"):
            self.model,typ=tv_load(name)
            self.model.load_state_dict(torch.load(MODELS/(name+".pth"),map_location="cpu",weights_only=True))
            self.model.to(DEVICE)
            self.bird=typ.meta["categories"].index("bird")
        else:
            from ultralytics import YOLO, settings
            settings.update({"sync": False})
            self.model=YOLO(str(MODELS/(name+".pt")))
            labels=self.model.names
            if isinstance(labels,list): labels=dict(enumerate(labels))
            birds=[i for i,n in labels.items() if str(n).lower() in ("bird","birds")]
            if not birds: raise RuntimeError(f"No explicit bird class: {labels}")
            self.bird=birds[0]
    def call(self,frame,region,size):
        x,y,z,q=region; crop=frame[y:q,x:z]
        if self.name in ("ssd","frcnn"):
            tensor=self.torch.from_numpy(np.ascontiguousarray(crop[:,:,::-1]).copy()).permute(2,0,1).float().to(DEVICE)/255
            with self.torch.inference_mode(): r=self.model([tensor])[0]
            mask=r["labels"]==self.bird
            boxes=r["boxes"][mask].tolist(); scores=r["scores"][mask].tolist()
        else:
            r=self.model.predict(crop,device=DEVICE,half=False,imgsz=size,conf=.025,classes=[self.bird],verbose=False)[0]
            boxes=r.boxes.xyxy.tolist();scores=r.boxes.conf.tolist()
        out=[];h,w=frame.shape[:2]
        for b,s in zip(boxes,scores):
            b=fit([b[0]+x,b[1]+y,b[2]+x,b[3]+y],w,h)
            if b:out.append({"box":b,"score":float(s)})
        return out

class FrameCalls:
    def __init__(self,detector,frame):
        self.det=detector;self.frame=frame;self.cache={}
    def run(self,regions,size):
        out=[];seconds=0.;count=0
        for region in dict.fromkeys(regions):
            key=region,size
            if key not in self.cache:
                start=time.perf_counter()
                boxes=self.det.call(self.frame,region,size)
                if DEVICE == "cuda": self.det.torch.cuda.synchronize()
                self.cache[key]=(boxes,time.perf_counter()-start)
            boxes,dt=self.cache[key];out.extend(boxes);seconds+=dt;count+=1
        return nms(out),seconds,count

def configs(name,w,h):
    whole=(0,0,w,h)
    grids={n:grid(w,h,*n) for n in [(2,2),(3,2),(4,3)]}
    if name in ("ssd","frcnn"):
        return {"full320":([(whole,320)]),"tiles2":([(r,320) for r in grids[(2,2)]]),
                "tiles3":([(r,320) for r in grids[(3,2)]])}
    return {"full640":[(whole,640)],"full960":[(whole,960)],
            "full1280":[(whole,1280)],
            "tiles2":[(r,640) for r in grids[(2,2)]],
            "tiles3":[(r,640) for r in grids[(3,2)]],
            "tiles4":[(r,640) for r in grids[(4,3)]],
            "full+tiles3":[(whole,640)]+[(r,640) for r in grids[(3,2)]]}

def run_regions(calls,queries):
    bysize=collections.defaultdict(list)
    for r,s in queries:bysize[s].append(r)
    boxes=[];sec=0.;count=0
    for s,rs in bysize.items():
        a,b,c=calls.run(rs,s);boxes+=a;sec+=b;count+=c
    return nms(boxes),sec,count

def add_stats(c,boxes,truth,sec,count):
    c["detector_seconds"]+=sec;c["detector_calls"]+=count
    score(c,[d for d in boxes if d["score"]>=.25],truth)

def screen(detector,clips,deadline):
    name=detector.name; totals=collections.defaultdict(collections.Counter);done=[]
    path=ROOT/f"screen-{name}.jsonl"
    with path.open("w") as file:
        for clip,source in clips:
            if time.monotonic()>deadline or shutil.disk_usage(ROOT).free<5*1024**3:break
            local=collections.defaultdict(collections.Counter)
            records=[]; complete=True
            for i,t,frame in read_frames(source):
                # Use exact frame indices shared with pilot labels. ~1 second at 25 FPS.
                if i%25:continue
                if time.monotonic()>deadline:complete=False;break
                h,w=frame.shape[:2];truth=label_for(clip,i,w,h)
                calls=FrameCalls(detector,frame); result={}
                for method,queries in configs(name,w,h).items():
                    boxes,sec,count=run_regions(calls,queries)
                    result[method]=boxes
                    # Replay thresholds without more inference and without treating scores as calibrated.
                    for cutoff in (.05,.15,.25,.40):
                        k=f"{method}@{cutoff:.2f}";c=local[k]
                        c["detector_seconds"]+=sec;c["detector_calls"]+=count
                        score(c,[d for d in boxes if d["score"]>=cutoff],truth)
                records.append({"clip":clip,"frame":i,"seconds":t,"width":w,"height":h,"pilot":truth,"methods":result})
            if not complete:break # do not mix an incomplete clip into comparable totals
            if not records:continue
            for r in records:file.write(json.dumps(r)+"\n")
            file.flush()
            for k,c in local.items():totals[k].update(c)
            done.append(clip)
            atomic(ROOT/f"screen-{name}.json",{"completed":done,"methods":{k:metrics(c) for k,c in totals.items()}})
            print(f"screen {name}: clip {clip} ({len(done)}/{len(clips)})",flush=True)
    return totals,done

def motion_regions(gray,prev,bg,w,h):
    import cv2
    if prev is None:return [],[]
    def boxes(mask):
        mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
        mask=cv2.dilate(mask,np.ones((5,5),np.uint8))
        contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        out=[]
        for c in sorted(contours,key=cv2.contourArea,reverse=True):
            if cv2.contourArea(c)<18:continue
            x,y,a,b=cv2.boundingRect(c)
            if a*b>gray.size*.55:continue # global camera movement is not bird motion
            r=around([x*w/gray.shape[1],y*h/gray.shape[0],(x+a)*w/gray.shape[1],(y+b)*h/gray.shape[0]],w,h)
            if all(iou(r,p)<.55 for p in out):out.append(r)
            if len(out)>=3:break
        return out
    return boxes(cv2.threshold(cv2.absdiff(gray,prev),18,255,cv2.THRESH_BINARY)[1]),boxes(bg)

def adaptive(detector,clips,deadline):
    # Actual adaptive inference on the stream, not simulated oracle crops.
    name=detector.name;totals=collections.defaultdict(collections.Counter);done=[]
    for clip,source in clips:
        if time.monotonic()>deadline or shutil.disk_usage(ROOT).free<5*1024**3:break
        import cv2
        bg=cv2.createBackgroundSubtractorMOG2(history=100,varThreshold=24,detectShadows=False)
        last=None;recent_motion=[];hist={k:[] for k in ("motion","background","history","hybrid","cascade","rotate")}
        counters=collections.defaultdict(collections.Counter);rows=[];complete=True
        for i,t,frame in read_frames(source):
            if time.monotonic()>deadline:complete=False;break
            h,w=frame.shape[:2]
            gray=cv2.cvtColor(cv2.resize(frame,(640,360)),cv2.COLOR_BGR2GRAY)
            fg=bg.apply(gray)
            motion,background=motion_regions(gray,last,fg,w,h)
            last=gray
            recent_motion=(motion+recent_motion)[:15]
            if i%5:continue
            motion=recent_motion;recent_motion=[] # 5 Hz dense measurements, real frame indices
            whole=(0,0,w,h);tiles=grid(w,h,3,2);cycle=i//5
            base=320 if name in ("ssd","frcnn") else 640
            calls=FrameCalls(detector,frame)
            output={};costs={}
            for k in ("full","tiles","motion","background","history","hybrid","cascade","rotate"):
                queries=[(whole,base)]
                if k=="tiles":queries += [(r,base) for r in tiles]
                elif k in hist:
                    # history keeps low-confidence candidate boxes for <=1 second,
                    # but cannot create a new track or serve as ground truth.
                    hist[k]=[(b,ts) for b,ts in hist[k] if t-ts<=1.]
                    rois=[around(b,w,h) for b,_ in hist[k]] if k in ("history","hybrid","cascade") else []
                    if k in ("motion","hybrid"):rois+=motion
                    if k in ("background","hybrid"):rois+=background
                    if k=="cascade":
                        coarse,_,_=calls.run([whole],base)
                        rois += [around(d["box"],w,h) for d in coarse if d["score"]>=.05]
                    # Periodic exhaustive search or rotating exploration: no fixed feeder assumption.
                    exploration=([tiles[cycle%len(tiles)]] if k=="rotate" or cycle%10 else tiles)
                    keep=[]
                    for r in rois:
                        if all(iou(r,p)<.65 for p in keep):keep.append(r)
                    queries += [(r,base) for r in keep[:6]+exploration]
                boxes,sec,count=run_regions(calls,queries);output[k]=boxes;costs[k]=[sec,count]
                if k in hist:
                    hist[k]=([(d["box"],t) for d in boxes if d["score"]>=.15][:8]+hist[k])[:12]
                truth=label_for(clip,i,w,h)
                for threshold in (.10,.25,.40):
                    c=counters[f"{k}@{threshold:.2f}"];c["detector_calls"]+=count;c["detector_seconds"]+=sec
                    score(c,[d for d in boxes if d["score"]>=threshold],truth)
            rows.append({"clip":clip,"frame":i,"seconds":t,"width":w,"height":h,"methods":output,"costs":costs})
        if not complete:break
        if not rows:continue
        with (ROOT/f"adaptive-{name}-{clip}.jsonl").open("w") as f:
            for r in rows:f.write(json.dumps(r)+"\n")
        for k,c in counters.items():totals[k].update(c)
        done.append(clip)
        atomic(ROOT/f"adaptive-{name}.json",{"completed":done,"methods":{k:metrics(c) for k,c in totals.items()}})
        print(f"adaptive {name}: clip {clip} ({len(done)}/{len(clips)})",flush=True)
    return totals,done

def flow_box(prev,gray,b,scale,w,h):
    # Sparse Lucas-Kanade, bidirectional check, bounded displacement.
    x1,y1,x2,y2=[int(round(x*scale)) for x in b]
    x1=max(0,x1); y1=max(0,y1); x2=min(prev.shape[1],x2); y2=min(prev.shape[0],y2)
    if x2-x1<8 or y2-y1<8:return None
    p=cv2.goodFeaturesToTrack(prev[y1:y2,x1:x2],40,.015,4)
    if p is None or len(p)<6:return None
    p+=np.array([x1,y1],dtype=np.float32)
    q,status,_=cv2.calcOpticalFlowPyrLK(prev,gray,p,None,winSize=(21,21),maxLevel=3)
    if q is None or status is None:return None
    back,s2,_=cv2.calcOpticalFlowPyrLK(gray,prev,q,None,winSize=(21,21),maxLevel=3)
    if back is None or s2 is None:return None
    ok=(status.ravel()==1)&(s2.ravel()==1)&(np.linalg.norm((back-p).reshape(-1,2),axis=1)<1.5)
    delta=(q-p).reshape(-1,2)[ok]
    if len(delta)<6:return None
    med=np.median(delta,axis=0)
    good=delta[np.linalg.norm(delta-med,axis=1)<max(2.,np.linalg.norm(med)*.3)]
    if len(good)<6 or len(good)<len(p)*.3:return None
    dx,dy=np.median(good,axis=0)/scale
    if math.hypot(dx,dy)>.8*math.hypot(b[2]-b[0],b[3]-b[1]):return None
    return fit([b[0]+dx,b[1]+dy,b[2]+dx,b[3]+dy],w,h)

def template(gray,b,scale):
    x,y,z,q=[round(v*scale) for v in b]
    a=gray[max(0,y):q,max(0,x):z]
    return a.copy() if min(a.shape)>=8 and np.std(a)>4 else None

def template_box(gray,b,patch,scale,w,h):
    if patch is None:return None
    x,y,z,q=[round(v*scale) for v in b]
    ph,pw=patch.shape
    pad=max(8,round(max(pw,ph)*.65))
    x0=max(0,x-pad);y0=max(0,y-pad);x2=min(gray.shape[1],z+pad);y2=min(gray.shape[0],q+pad)
    area=gray[y0:y2,x0:x2]
    if area.shape[0]<ph or area.shape[1]<pw:return None
    r=cv2.matchTemplate(area,patch,cv2.TM_CCOEFF_NORMED)
    _,v,_,pt=cv2.minMaxLoc(r)
    if v<.55:return None
    xx,yy=x0+pt[0],y0+pt[1]
    return fit([xx/scale,yy/scale,(xx+pw)/scale,(yy+ph)/scale],w,h)

class Tracker:
    """Lightweight association experiments, not a claim to implement ByteTrack/OC-SORT."""
    def __init__(self,kind,two_stage):
        self.kind=kind;self.two_stage=two_stage;self.tracks=[];self.next_id=1
    def step(self,measured,prev,gray,scale,t,w,h):
        # Report estimates separately; an unmatched track can be re-associated
        # for 0.6s but never emitted past 0.35s.
        pending=[a for a in self.tracks if t-a["seen"]<=.6]
        for a in pending:
            a["valid"]=True
            b=a["box"]
            if self.kind=="flow" and prev is not None:
                b=flow_box(prev,gray,b,scale,w,h)
            elif self.kind=="template":
                b=template_box(gray,b,a["patch"],scale,w,h)
            elif self.kind=="velocity":
                dx,dy=a["velocity"];dt=t-a["last"]
                b=fit([b[0]+dx*dt,b[1]+dy*dt,b[2]+dx*dt,b[3]+dy*dt],w,h)
            if b is None:a["valid"]=False
            else:a["box"]=b
            a["last"]=t;a["source"]="estimated_"+self.kind
        if measured is None:
            self.tracks=pending
            return [a for a in pending if a["valid"] and t-a["seen"]<=.35]
        high=[d for d in measured if d["score"]>=.25]
        low=[d for d in measured if .05<=d["score"]<.25] if self.two_stage else []
        matched=set()
        for pool in (high,low):
            candidates=[]
            for i,a in enumerate(pending):
                if i in matched:continue
                for j,d in enumerate(pool):
                    v=iou(a["box"],d["box"])
                    if v>=.18:candidates.append((v,i,j))
            used=set()
            for _,i,j in sorted(candidates,reverse=True):
                if i in matched or j in used:continue
                a=pending[i];d=pool[j];b=d["box"];old=a["measured_box"];dt=max(.04,t-a["seen"])
                vel=((b[0]+b[2]-old[0]-old[2])/(2*dt),(b[1]+b[3]-old[1]-old[3])/(2*dt))
                a.update(box=b,measured_box=b,score=d["score"],seen=t,last=t,
                         velocity=vel,valid=True,source="detector",patch=template(gray,b,scale) if self.kind=="template" else None)
                matched.add(i);used.add(j)
            if pool is high:
                for j,d in enumerate(pool):
                    if j in used:continue
                    b=d["box"]
                    pending.append(dict(id=self.next_id,box=b,measured_box=b,score=d["score"],seen=t,last=t,
                                        velocity=(0,0),valid=True,source="detector",patch=template(gray,b,scale) if self.kind=="template" else None))
                    matched.add(len(pending)-1);self.next_id+=1
        self.tracks=pending
        return [a for a in pending if a["valid"] and t-a["seen"]<=.35]

def serial(tracks):
    return [{k:a[k] for k in ("id","box","score","source")} for a in tracks]

def offline_bridge(rows,max_gap=8):
    # Future observations can fill very short same-ID holes. Never count as measured.
    last={};filled=0
    for i,row in enumerate(rows):
        for a in row:
            if a["source"]!="detector":continue
            tid=a["id"]
            if tid in last:
                j,old=last[tid]
                if 1<i-j<=max_gap and iou(old["box"],a["box"])>=.15:
                    for k in range(j+1,i):
                        if any(b["id"]==tid for b in rows[k]):continue
                        p=(k-j)/(i-j)
                        rows[k].append({"id":tid,"box":[x+(y-x)*p for x,y in zip(old["box"],a["box"])],
                                        "score":min(old["score"],a["score"]),"source":"estimated_offline"})
                        filled+=1
            last[tid]=(i,a)
    return filled

def replay(name,clips,deadline):
    # Every method sees the exact same cached detector boxes at each keyframe.
    # 4 propagators, 2 association rules, 2 sampling cadences, across 3 search policies.
    totals=collections.defaultdict(collections.Counter);done=[]
    policies=("full","tiles","hybrid")
    for clip,source in clips:
        if time.monotonic()>deadline or shutil.disk_usage(ROOT).free<5*1024**3:break
        cache=ROOT/f"adaptive-{name}-{clip}.jsonl"
        if not cache.exists():continue
        inputs={r["frame"]:r for r in map(json.loads,cache.open())}
        trajectories={};trackers={};stats=collections.defaultdict(collections.Counter)
        for policy in policies:
            for kind in ("hold","velocity","flow","template"):
                for two in (False,True):
                    for stride in (5,10):
                        k=(policy,kind,two,stride);trackers[k]=Tracker(kind,two);trajectories[k]=[]
        prev=None;complete=True;times=[];shape=None
        for i,t,frame in read_frames(source):
            if time.monotonic()>deadline:complete=False;break
            h,w=frame.shape[:2];shape=w,h
            scale=min(1.,1280/w)
            gray=cv2.cvtColor(cv2.resize(frame,(round(w*scale),round(h*scale)),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
            times.append(t)
            for k,tr in trackers.items():
                policy,kind,two,stride=k
                m=inputs[i]["methods"][policy] if i in inputs and i%stride==0 else None
                if m is not None:
                    elapsed,calls=inputs[i]["costs"][policy]
                    stats[k]["detector_seconds"]+=elapsed;stats[k]["detector_calls"]+=calls
                start=time.perf_counter()
                r=serial(tr.step(m,prev,gray,scale,t,w,h))
                stats[k]["tracking_seconds"]+=time.perf_counter()-start
                trajectories[k].append(r)
            prev=gray
        if not complete:break
        if not times:continue
        def key(k):
            policy,kind,two,stride=k
            return f"{policy}-{kind}-{'low' if two else 'high'}-{25/stride:g}hz"
        with (ROOT/f"tracks-{name}-{clip}.jsonl").open("w") as file:
            for k,seq in trajectories.items():
                c=stats[k];lengths=collections.Counter()
                for i,row in enumerate(seq):
                    score(c,row,label_for(clip,i,*shape))
                    c["measured_boxes"]+=sum(a["source"]=="detector" for a in row)
                    c["estimated_boxes"]+=sum(a["source"]!="detector" for a in row)
                    lengths.update(a["id"] for a in row)
                c["tracks"]+=len(lengths);c["short_tracks"]+=sum(v<=3 for v in lengths.values())
                totals[key(k)].update(c)
                # Bridge on a copy; separate score, not an invented detection.
                if k[1]=="flow" and k[2]:
                    copy=[[dict(a) for a in row] for row in seq]
                    start=time.perf_counter();filled=offline_bridge(copy)
                    d=collections.Counter(offline_fill=filled,tracking_seconds=c["tracking_seconds"]+time.perf_counter()-start,detector_seconds=c["detector_seconds"],detector_calls=c["detector_calls"])
                    for i,row in enumerate(copy):
                        score(d,row,label_for(clip,i,*shape))
                        d["measured_boxes"]+=sum(a["source"]=="detector" for a in row)
                        d["estimated_boxes"]+=sum(a["source"]!="detector" for a in row)
                    totals[key(k)+"-offline"].update(d)
                    # Retain detailed timeline for post-hoc evidence selection.
                    file.write(json.dumps({"method":key(k)+"-offline","times":times,"tracks":copy})+"\n")
                file.write(json.dumps({"method":key(k),"times":times,"tracks":seq})+"\n")
        done.append(clip)
        atomic(ROOT/f"tracks-{name}.json",{"completed":done,"methods":{k:metrics(c) for k,c in totals.items()}})
        print(f"track replay {name}: clip {clip} ({len(done)}/{len(clips)})",flush=True)
    return done

def make_review(clips,deadline):
    # Exact original images, plus comparison rows of representative configurations.
    review=ROOT/"review";review.mkdir(exist_ok=True)
    for clip,source in clips:
        if time.monotonic()>deadline:break
        source_rows={}
        for p in sorted(ROOT.glob("screen-*.jsonl")):
            for r in map(json.loads,p.open()):
                if r["clip"]==clip:source_rows.setdefault(r["frame"],{}).update({f"{p.stem[7:]} {k}":v for k,v in r["methods"].items()})
        if not source_rows:continue
        d=review/str(clip);d.mkdir(exist_ok=True)
        for i,t,frame in read_frames(source):
            if i not in source_rows:continue
            h,w=frame.shape[:2]
            thumb=cv2.resize(frame,(640,360),interpolation=cv2.INTER_AREA)
            panels=[("Original (no overlay)",[])]
            for k,v in source_rows[i].items():
                if k.endswith(("full960","tiles3","full320")):
                    panels.append((k,[a for a in v if a["score"]>=.25]))
            cells=[]
            for label,boxes in panels:
                im=thumb.copy()
                for b in boxes:
                    x,y,z,q=b["box"];x,z=round(x*640/w),round(z*640/w);y,q=round(y*360/h),round(q*360/h)
                    cv2.rectangle(im,(x,y),(z,q),(30,245,30),2)
                    cv2.putText(im,f"{b['score']:.2f}",(x,max(38,y)),cv2.FONT_HERSHEY_SIMPLEX,.45,(30,245,30),1)
                cv2.rectangle(im,(0,0),(640,25),(15,15,15),-1)
                cv2.putText(im,label,(8,18),cv2.FONT_HERSHEY_SIMPLEX,.5,(245,245,245),1)
                cells.append(im)
            while len(cells)%3:cells.append(np.zeros_like(thumb))
            sheet=np.vstack([np.hstack(cells[j:j+3]) for j in range(0,len(cells),3)])
            cv2.imwrite(str(d/f"frame-{i:04d}.jpg"),sheet,[cv2.IMWRITE_JPEG_QUALITY,85])

def self_test():
    for nx,ny in [(2,2),(3,2),(4,3)]:
        xy=grid(3840,2160,nx,ny)
        assert len(xy)==nx*ny and all(0<=x<z<=3840 and 0<=y<q<=2160 for x,y,z,q in xy)
        assert xy[0][:2]==(0,0) and xy[-1][2:]==(3840,2160)
    a={"box":[0,0,20,20],"score":.9};b={"box":[1,1,21,21],"score":.8}
    assert nms([a,b])==[a]
    assert matches([a["box"]],[b["box"]])
    assert around([0,0,10,10],3840,2160)==(0,0,640,640)
    r=[[{"id":1,"source":"detector","box":[0,0,20,20],"score":.5}],[],
       [{"id":1,"source":"detector","box":[2,2,22,22],"score":.4}]]
    assert offline_bridge(r)==1 and r[1][0]["source"]=="estimated_offline"
    print("Geometry, duplicate suppression, matching, and provenance smoke tests passed.")

def ensemble():
    from itertools import combinations
    models={}
    for p in sorted(ROOT.glob("screen-*.jsonl")):
        name=p.stem[7:]
        models[name]={(r["clip"],r["frame"]):r for r in map(json.loads,p.open())}
    result={}
    for a,b in combinations(models,2):
        common=sorted(models[a].keys() & models[b].keys())
        if not common:continue
        methods=collections.defaultdict(collections.Counter)
        for key in common:
            ra,rb=models[a][key],models[b][key]
            for recipe in ("full","tiles3"):
                ka=("full320" if a in ("ssd","frcnn") else "full960") if recipe=="full" else "tiles3"
                kb=("full320" if b in ("ssd","frcnn") else "full960") if recipe=="full" else "tiles3"
                for cutoff in (.15,.25,.40):
                    aa=[d for d in ra["methods"][ka] if d["score"]>=cutoff]
                    bb=[d for d in rb["methods"][kb] if d["score"]>=cutoff]
                    pairs=matches([d["box"] for d in aa],[d["box"] for d in bb],.30)
                    # Merge by choosing tighter-supported source of a pair only;
                    # no confidence multiplication or claim of calibrated probability.
                    agree=[max((aa[i],bb[j]),key=lambda d:d["score"]) for i,j,_ in pairs]
                    union=nms(aa+bb)
                    fallback=nms(agree+[d for d in union if d["score"]>=.65])
                    for label,ds in (("union",union),("agreement",agree),("agreement_or_strong",fallback)):
                        score(methods[f"{recipe}-{label}@{cutoff:.2f}"],ds,ra["pilot"])
        result[f"{a}+{b}"]={"completed":sorted(set(k[0] for k in common)),
                            "methods":{k:metrics(c) for k,c in methods.items()}}
    atomic(ROOT/"ensemble.json",result)
    return result

def report(summary):
    lines=["PERCH RESEARCH SPIKE — provisional pilot scores, not verified accuracy",
           "Compare only identical completed clip sets. Times are independent-call estimates, not live pipeline FPS.",
           "Optional pilot labels: loose IoU 0.30, approximate human review; unlabeled frames are not negatives.",""]
    for phase in ("screen","ensemble","adaptive","tracking"):
        lines.append("=== "+phase.upper()+" ===")
        for model,data in summary.get(phase,{}).items():
            lines.append(f"{model}: {len(data['completed'])} clips")
            lines.append(f"{'configuration':44} {'frames':>6} {'TP':>4} {'FP':>4} {'FN':>4} {'recall':>7} {'prec':>7} {'det s':>8} {'track s':>8}")
            for k,v in data["methods"].items():
                # Keep all thresholds/variants in JSON; concise fixed-threshold comparison here.
                if phase!="tracking" and not k.endswith("@0.25"):continue
                if phase=="ensemble" and not k.startswith("tiles3"):continue
                if phase=="tracking" and (not k.startswith(("hybrid","tiles")) or not ("low-5hz" in k)):continue
                def fmt(n,nd=0):
                    a=v.get(n)
                    return "-" if a is None else f"{a:.{nd}f}"
                lines.append(f"{k:44} {fmt('frames'):>6} {fmt('pilot_tp'):>4} {fmt('pilot_fp'):>4} {fmt('pilot_fn'):>4} {fmt('pilot_recall',3):>7} {fmt('pilot_precision',3):>7} {fmt('detector_seconds',1):>8} {fmt('tracking_seconds',1):>8}")
            lines.append("")
    lines.append("Errors: "+json.dumps(summary["errors"]))
    lines.append("All thresholds, raw proposals, tracks and complete clip IDs are in JSON/JSONL.")
    (ROOT/"report.txt").write_text("\n".join(lines)+"\n")

def main(args):
    global cv2,np,USE_PILOT,PILOT,MAX_SECONDS,DEVICE,SOURCE,ROOT,MODELS,MODEL_SET
    import cv2
    import numpy as np
    import torch
    from datetime import datetime, timezone
    from importlib.metadata import version
    SOURCE=args.source.resolve()
    MODELS=args.models_dir.resolve()
    DEVICE=args.device
    MODEL_SET=tuple(args.models)
    MAX_SECONDS=args.max_seconds
    hours=args.hours
    if DEVICE == "cuda":
        if not torch.cuda.is_available(): raise RuntimeError("CUDA requested but unavailable; run check_device.py")
        torch.zeros(1,device="cuda").add_(1)
        torch.cuda.synchronize()
    cv2.setNumThreads(1);torch.set_num_threads(args.threads);torch.set_num_interop_threads(1)
    manifest_path=SOURCE/"manifest.json"
    manifest_bytes=manifest_path.read_bytes()
    manifest_hash=hashlib.sha256(manifest_bytes).hexdigest()
    manifest=json.loads(manifest_bytes)
    priority=[]
    if args.pilot_labels:
        labels=json.loads(args.pilot_labels.read_text())
        if labels["source_manifest_sha256"]!=manifest_hash:
            raise ValueError("Pilot labels do not match this source manifest")
        PILOT={int(clip):{int(frame):boxes for frame,boxes in frames.items()} for clip,frames in labels["boxes"].items()}
        priority=list(PILOT)
    USE_PILOT=bool(args.pilot_labels)
    start=time.monotonic();deadline=start+hours*3600
    clips=[];skipped=[]
    for r in manifest:
        if not r.get("source"):skipped.append({"id":r["id"],"reason":"no exported source"});continue
        p=(SOURCE/r["source"]).resolve()
        if not p.is_relative_to(SOURCE) or not p.is_file():skipped.append({"id":r["id"],"reason":"missing/unsafe path"});continue
        if r.get("sha256") and hashlib.sha256(p.read_bytes()).hexdigest()!=r["sha256"]:
            skipped.append({"id":r["id"],"reason":"source hash mismatch"});continue
        clips.append((int(r["id"]),p))
    if not clips:raise RuntimeError("No validated source clips")
    # Known hard examples first, then spread over the previous audit's other clips.
    clips.sort(key=lambda x:(priority.index(x[0]) if x[0] in priority else len(priority),x[0]))
    limit=args.stage2_clips
    rest=clips[len([c for c in clips if c[0] in priority]):]
    first=[c for c in clips if c[0] in priority]
    chosen=first[:limit]
    n=min(max(0,limit-len(chosen)),len(rest))
    if n:chosen += [rest[round(j*(len(rest)-1)/max(1,n-1))] for j in range(n)]
    names=[n for n in model_names() if (MODELS/(n+(".pth" if n in ("ssd","frcnn") else ".pt"))).exists()]
    if set(names)!=set(model_names()):raise RuntimeError("Missing requested model checkpoints: run --prepare first")
    ROOT=(args.out or LOCAL / "runs" / datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%S-%fZ")).resolve()
    if ROOT.is_relative_to(SOURCE) or SOURCE.is_relative_to(ROOT):
        raise ValueError("Output and source directories must be separate")
    ROOT.mkdir(parents=True,exist_ok=False)
    print(f"Output: {ROOT}",flush=True)
    settings={"source_manifest_sha256":manifest_hash,"device":DEVICE,"gpu":torch.cuda.get_device_name(0) if DEVICE=="cuda" else None,"cuda_runtime":torch.version.cuda,"ultralytics":version("ultralytics"),"threads":args.threads,"max_seconds":MAX_SECONDS,"clips":[a for a,_ in clips],
              "adaptive_clips":[a for a,_ in chosen],"skipped_sources":skipped,"pilot_enabled":USE_PILOT,
              "pilot_note":"Optional user-supplied 640x360 box labels tied to this source manifest. IoU>=0.30; not final ground truth or an unbiased holdout.",
              "hours":hours,"torch":torch.__version__,"opencv":cv2.__version__,
              "model_candidates_missing":[n for n in MODEL_SET if n not in names],
              "models":{n:hashlib.sha256((MODELS/(n+(".pth" if n in ("ssd","frcnn") else ".pt"))).read_bytes()).hexdigest() for n in names},
              "note":"Screen: exact every 25th frame, thresholds replayed. Adaptive: every fifth frame (roughly 5Hz). Timings count shared cached calls as though run independently, not full pipeline latency. Association variants are inspired by published methods, not their official implementations. Coverage not accuracy. Pilot labels only on exact original audit."}
    atomic(ROOT/"settings.json",settings)
    summary={"screen":{},"ensemble":{},"adaptive":{},"tracking":{},"errors":{}}
    def save():
        atomic(ROOT/"summary.json",summary)
        report(summary)
    # Individual caps keep a slow model from consuming the entire budget.
    screen_end=start+.40*hours*3600
    for j,name in enumerate(names):
        if time.monotonic()>screen_end:break
        end=time.monotonic()+max(0,screen_end-time.monotonic())/(len(names)-j)
        try:
            d=Detector(name);screen(d,clips,end);del d
            path=ROOT/f"screen-{name}.json"
            if path.exists():summary["screen"][name]=json.loads(path.read_text())
        except Exception as e:
            traceback.print_exc();summary["errors"]["screen-"+name]=str(e)
        save()
    try:summary["ensemble"]=ensemble();save()
    except Exception as e:summary["errors"]["ensemble"]=str(e);save()
    adaptive_names=[n for n in ("yolo11n","yolo11s","frcnn","ssd") if n in names and n in summary["screen"]]
    adaptive_end=start+.85*hours*3600
    for j,name in enumerate(adaptive_names):
        if time.monotonic()>adaptive_end:break
        end=time.monotonic()+max(0,adaptive_end-time.monotonic())/(len(adaptive_names)-j)
        try:
            d=Detector(name);adaptive(d,chosen,end);del d
            path=ROOT/f"adaptive-{name}.json"
            if path.exists():summary["adaptive"][name]=json.loads(path.read_text())
        except Exception as e:
            traceback.print_exc();summary["errors"]["adaptive-"+name]=str(e)
        save()
    track_end=start+.97*hours*3600
    active=list(summary["adaptive"])
    for j,name in enumerate(active):
        if time.monotonic()>track_end:break
        end=time.monotonic()+max(0,track_end-time.monotonic())/(len(active)-j)
        try:
            replay(name,chosen,end)
            p=ROOT/f"tracks-{name}.json"
            if p.exists():summary["tracking"][name]=json.loads(p.read_text())
        except Exception as e:
            traceback.print_exc();summary["errors"]["tracks-"+name]=str(e)
        save()
    try:make_review(chosen[:5],deadline)
    except Exception as e:summary["errors"]["review"]=str(e);traceback.print_exc()
    summary["wall_seconds"]=round(time.monotonic()-start,1)
    summary["note"]="Use pilot precision/recall only as a provisional sanity check. Compare completed clip IDs before comparing methods; no automatic winner chosen. Full-source independent labels and untriggered footage required for field validation."
    save()
    if not summary["screen"]:raise RuntimeError("No completed model screens")
    print(f"Complete. See {ROOT / 'summary.json'}",flush=True)

def cli():
    global MODELS, MODEL_SET
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare",action="store_true",help="Download only official model checkpoints; never reads footage")
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--source",type=Path,default=LOCAL/"source",help="Frozen audit manifest and relative video files")
    parser.add_argument("--out",type=Path,help="New output directory; must not already exist")
    parser.add_argument("--models-dir",type=Path,default=LOCAL/"models")
    parser.add_argument("--device",choices=("cpu","cuda"),default="cuda")
    parser.add_argument("--models",nargs="+",choices=MODEL_SET,default=list(MODEL_SET))
    parser.add_argument("--pilot-labels",type=Path,help="Optional manifest-hash-bound private labels JSON")
    parser.add_argument("--hours",type=float,default=6)
    parser.add_argument("--stage2-clips",type=int,default=36)
    parser.add_argument("--max-seconds",type=float,default=18)
    parser.add_argument("--threads",type=int,default=2)
    args=parser.parse_args()
    if args.self_test: self_test();return
    if not 0.1 <= args.hours <= 48 or args.stage2_clips < 1 or not 0 < args.max_seconds <= 300 or args.threads < 1:
        parser.error("Invalid runtime budget, clip count, max seconds, or thread count")
    MODELS=args.models_dir.resolve()
    os.environ.setdefault("YOLO_CONFIG_DIR", str(LOCAL / "ultralytics-config"))
    os.environ.setdefault("TORCH_HOME", str(LOCAL / "torch-cache"))
    os.environ.setdefault("YOLO_AUTOINSTALL", "false")
    MODEL_SET=tuple(dict.fromkeys(args.models))
    args.models=MODEL_SET
    if args.prepare:
        MODELS.mkdir(parents=True,exist_ok=True)
        prep()
    else:
        main(args)

if __name__=="__main__":cli()

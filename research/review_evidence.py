"""Create two private review contact sheets from a completed evidence pilot.

No model inference, no new detections, and no automatic human labels.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

import baseline_spike as b
import expanded_spike as x

GREEN = "#50e680"
AMBER = "#ffbd55"
BG = "#161b23"
INK = "#e7edf5"


def frame_choices(rows):
    """Five time-spread context frames, independent of detections."""
    chosen = {min(rows, key=lambda r: abs(r["seconds"] - rows[-1]["seconds"]*q))["frame"]
              for q in (.06,.26,.48,.70,.92)}
    return sorted(chosen)


def frame_panel(frame, row, size=(480, 270)):
    img = Image.fromarray(frame[:, :, ::-1])
    w, h = img.size
    if (w,h) != (row["width"],row["height"]):
        raise ValueError("Source frame dimensions differ")
    img.thumbnail(size)
    scale_x, scale_y = img.width/w, img.height/h
    draw = ImageDraw.Draw(img)
    for p in row["positions"]:
        l,t,r,z = p["box"]
        coords = (l*scale_x,t*scale_y,r*scale_x,z*scale_y)
        measured = p["source"] == "detector"
        color = GREEN if measured else AMBER
        draw.rectangle(coords, outline=color, width=2)
        label = f'{p["id"]} {p["score"]:.2f}' if measured else f'{p["id"]} est'
        draw.text((coords[0],max(0,coords[1]-13)),label,fill=color,stroke_width=1,stroke_fill="#000")
    canvas = Image.new("RGB", (size[0],size[1]+22), BG)
    canvas.paste(img, ((size[0]-img.width)//2,(size[1]-img.height)//2))
    label = f'{row["seconds"]:.2f}s | frame {row["frame"]} | {len(row["positions"])} positions'
    ImageDraw.Draw(canvas).text((6,size[1]+3), label, fill=INK)
    return canvas


def read_selected(source, rows, selected):
    by_index = {r["frame"]: r for r in rows if r["frame"] in selected}
    panels = {}
    for i,t,frame in b.read_frames(source):
        if i in by_index:
            row = by_index.pop(i)
            if abs(t-row["seconds"])>.001:
                raise ValueError("Source timestamps differ from pilot")
            panels[i] = frame_panel(frame,row)
        if not by_index:
            break
    if by_index:
        raise ValueError("Missing source frames")
    return [panels[i] for i in selected]


def crop_panel(path, sample, size=(250,180)):
    if x.digest(path) != sample["crop_sha256"]:
        raise ValueError(f"Crop digest mismatch: {path.name}")
    with Image.open(path) as original:
        img = ImageOps.contain(original.convert("RGB"), (size[0]-8,size[1]-22))
    canvas = Image.new("RGB",size,BG)
    canvas.paste(img, ((size[0]-img.width)//2,(size[1]-22-img.height)//2))
    ImageDraw.Draw(canvas).text((5,size[1]-20),f'{sample["seconds"]:.2f}s | {sample["score"]:.2f}',fill=INK)
    return canvas


def make_review(source_dir, run, out):
    config = json.loads((run/"settings.json").read_text(encoding="utf-8"))
    summaries = json.loads((run/"summary.json").read_text(encoding="utf-8"))
    b.MAX_SECONDS = config["max_seconds"]
    out.mkdir(parents=True,exist_ok=False)
    done = [s for s in summaries if s["status"]=="done"]
    if not done:
        raise ValueError("No completed clips")
    context = Image.new("RGB", (5*480, 38+len(done)*(26+292)), BG)
    draw = ImageDraw.Draw(context)
    draw.text((8,8),"PERCH | context samples (green: measured / amber: estimated; no box does not prove no bird)",fill=INK)
    crop_rows = []
    for j, summary in enumerate(done):
        ident = summary["id"]
        target = run/ident
        ns = json.loads((target/"manifest.json").read_text(encoding="utf-8"))
        source = source_dir/summary["source"]
        if x.digest(source) != ns["source_sha256"]:
            raise ValueError(f"Source digest mismatch: {ident}")
        with gzip.open(target/"positions.jsonl.gz","rt",encoding="utf-8") as f:
            rows = [json.loads(line) for line in f]
        selected = frame_choices(rows)
        top = 38+j*(26+292)
        draw.text((8,top+5),f'{ident} | {ns["track_count"]} track hypotheses | {ns["frames"]} decoded frames',fill=INK)
        for k,panel in enumerate(read_selected(source,rows,selected)):
            context.paste(panel,(480*k,top+26))
        for tr in ns["tracks"]:
            if tr["samples"]:
                crop_rows.append((ident,tr,target))
    context.save(out/"context.jpg",quality=90)
    # Keep sheets bounded. This is a contact sheet, not the full evidence archive.
    if crop_rows:
        for page in range(0,len(crop_rows),10):
            subset = crop_rows[page:page+10]
            crops = Image.new("RGB",(6*250,38+len(subset)*206),BG)
            cd = ImageDraw.Draw(crops)
            cd.text((8,8),"PERCH | detector-measured crops (not species labels)",fill=INK)
            for i,(ident,tr,target) in enumerate(subset):
                top=38+i*206
                cd.text((8,top+4),f'{ident} | track {tr["id"]} | {tr["measured_count"]} measured frames',fill=INK)
                for k,s in enumerate(tr["samples"][:6]):
                    crops.paste(crop_panel(target/s["crop"],s),(250*k,top+26))
            crops.save(out/f"crops-{page//10+1}.jpg",quality=93)
    print(f"Reviewed {len(done)} completed clips; {len(crop_rows)} sampled tracks; {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", required=True,type=Path)
    parser.add_argument("--run", required=True,type=Path)
    parser.add_argument("--out", required=True,type=Path)
    args = parser.parse_args()
    make_review(args.source_dir,args.run,args.out)


if __name__=="__main__":
    main()

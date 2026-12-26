import { useEffect, useRef, useState } from 'react';
import { ActionIcon, Group, Text } from '@mantine/core';
import { IconZoomIn, IconZoomOut, IconZoomReset } from '@tabler/icons-react';

type Point={x:number;y:number};
type View=Point&{scale:number};
const initial:View={x:0,y:0,scale:1};
const distance=(a:Point,b:Point)=>Math.hypot(a.x-b.x,a.y-b.y);
const midpoint=(a:Point,b:Point)=>({x:(a.x+b.x)/2,y:(a.y+b.y)/2});

export function GalleryZoom({src,thumbnail,alt,onNavigate}:{src:string;thumbnail:string;alt:string;onNavigate:(direction:number)=>void}){
  const host=useRef<HTMLDivElement>(null);
  const image=useRef<HTMLImageElement>(null);
  const [loaded,setLoaded]=useState(false);
  const [failed,setFailed]=useState(false);
  const [view,setView]=useState<View>(initial);
  const current=useRef<View>(initial);
  const pointers=useRef(new Map<number,Point>());
  const gesture=useRef<{start:Point;pinched:boolean;time:number}|null>(null);
  const lastTouch=useRef(0);
  const lastTap=useRef<{point:Point;time:number}|null>(null);
  function bound(next:View):View {
    const h=host.current,i=image.current;
    if(!h||!i?.naturalWidth||next.scale<=1)return initial;
    const fit=Math.min(h.clientWidth/i.naturalWidth,h.clientHeight/i.naturalHeight);
    const maxX=Math.max(0,(i.naturalWidth*fit*next.scale-h.clientWidth)/2);
    const maxY=Math.max(0,(i.naturalHeight*fit*next.scale-h.clientHeight)/2);
    return {...next,x:Math.max(-maxX,Math.min(maxX,next.x)),y:Math.max(-maxY,Math.min(maxY,next.y))};
  }
  function update(next:View){current.current=bound(next);setView(current.current);}
  function zoom(scale:number,anchor?:Point,previousAnchor=anchor){
    const h=host.current;if(!h||!image.current?.naturalWidth)return;
    const r=h.getBoundingClientRect();
    const center={x:r.left+r.width/2,y:r.top+r.height/2};
    const a=anchor??center, b=previousAnchor??center;
    const before=current.current;
    const target=Math.max(1,Math.min(8,scale)),ratio=target/before.scale;
    update({scale:target,x:a.x-center.x-(b.x-center.x-before.x)*ratio,y:a.y-center.y-(b.y-center.y-before.y)*ratio});
  }
  useEffect(()=>{
    const h=host.current;if(!h)return;
    const wheel=(e:WheelEvent)=>{if(!image.current?.naturalWidth)return;e.preventDefault();zoom(current.current.scale*Math.exp(-e.deltaY*.0025),{x:e.clientX,y:e.clientY});};
    h.addEventListener('wheel',wheel,{passive:false});
    const observer=typeof ResizeObserver!=='undefined'?new ResizeObserver(()=>update(current.current)):undefined;
    observer?.observe(h);
    return()=>{h.removeEventListener('wheel',wheel);observer?.disconnect();};
  },[]);
  const transform='translate('+view.x+'px,'+view.y+'px) scale('+view.scale+')';
  return <div ref={host} className={'gallery-lightbox-media gallery-zoom'+(view.scale>1?' is-zoomed':'')}
    tabIndex={0} aria-label="Photo zoom and pan"
    onKeyDown={e=>{
      if(e.key==='+'||e.key==='='){e.preventDefault();zoom(current.current.scale*1.5);}
      else if(e.key==='-'){e.preventDefault();zoom(current.current.scale/1.5);}
      else if(e.key==='0'){e.preventDefault();update(initial);}
      else if(view.scale>1&&['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)){
        e.preventDefault();e.stopPropagation();update({...current.current,x:view.x+(e.key==='ArrowLeft'?60:e.key==='ArrowRight'?-60:0),y:view.y+(e.key==='ArrowUp'?60:e.key==='ArrowDown'?-60:0)});
      }
    }}
    onDoubleClick={e=>{if(Date.now()-lastTouch.current>500)zoom(current.current.scale>1?1:2.5,{x:e.clientX,y:e.clientY});}}
    onPointerDown={e=>{
      if(e.button!==0&&e.pointerType==='mouse')return;
      if(e.pointerType==='touch')lastTouch.current=Date.now();
      const p={x:e.clientX,y:e.clientY};
      e.currentTarget.setPointerCapture?.(e.pointerId);pointers.current.set(e.pointerId,p);
      if(pointers.current.size===1)gesture.current={start:p,pinched:false,time:Date.now()};
      else if(gesture.current)gesture.current.pinched=true;
    }}
    onPointerMove={e=>{
      const before=pointers.current.get(e.pointerId);if(!before)return;
      const point={x:e.clientX,y:e.clientY},other=[...pointers.current].find(([id])=>id!==e.pointerId)?.[1];
      pointers.current.set(e.pointerId,point);
      if(other){const d=distance(before,other);if(d>0)zoom(current.current.scale*distance(point,other)/d,midpoint(point,other),midpoint(before,other));}
      else if(current.current.scale>1)update({...current.current,x:current.current.x+point.x-before.x,y:current.current.y+point.y-before.y});
    }}
    onPointerUp={e=>{
      pointers.current.delete(e.pointerId);
      if(pointers.current.size)return;
      const g=gesture.current;gesture.current=null;
      if(!g||g.pinched)return;
      const p={x:e.clientX,y:e.clientY};
      const dx=p.x-g.start.x,dy=p.y-g.start.y;
      if(e.pointerType==='touch'&&current.current.scale===1&&Math.abs(dx)>60&&Math.abs(dx)>Math.abs(dy)){onNavigate(dx<0?1:-1);lastTap.current=null;}
      else if(e.pointerType==='touch'&&distance(p,g.start)<12&&Date.now()-g.time<300){
        const last=lastTap.current;
        if(last&&Date.now()-last.time<350&&distance(p,last.point)<40){zoom(current.current.scale>1?1:2.5,p);lastTap.current=null;}
        else lastTap.current={point:p,time:Date.now()};
      }
    }}
    onPointerCancel={e=>{pointers.current.delete(e.pointerId);gesture.current=null;lastTap.current=null;}}>
    <img src={thumbnail} alt="" aria-hidden="true" style={{transform}} className={'gallery-lightbox-preview'+(loaded?' is-hidden':'')}/>
    <img ref={image} src={src} alt={alt} style={{transform}} draggable={false} className={'gallery-lightbox-image'+(loaded?' is-loaded':'')}
      onLoad={()=>{setLoaded(true);update(initial);}} onError={()=>setFailed(true)}/>
    {!loaded&&!failed&&<Text className="gallery-lightbox-loader" size="xs" c="dimmed">Loading full-resolution photo…</Text>}
    {failed&&<Text className="gallery-lightbox-loader" size="xs" c="dimmed">Full-size photo unavailable</Text>}
    {loaded&&<Group gap={4} className="gallery-zoom-controls" onPointerDown={e=>e.stopPropagation()} onDoubleClick={e=>e.stopPropagation()}>
      <ActionIcon variant="subtle" color="gray" aria-label="Zoom out" disabled={view.scale<=1} onClick={()=>zoom(view.scale/1.5)}><IconZoomOut size={19}/></ActionIcon>
      <Text size="xs" className="gallery-zoom-level">{Math.round(view.scale*100)}%</Text>
      <ActionIcon variant="subtle" color="gray" aria-label="Zoom in" disabled={view.scale>=8} onClick={()=>zoom(view.scale*1.5)}><IconZoomIn size={19}/></ActionIcon>
      <ActionIcon variant="subtle" color="gray" aria-label="Fit photograph" disabled={view.scale<=1} onClick={()=>update(initial)}><IconZoomReset size={19}/></ActionIcon>
    </Group>}
  </div>;
}

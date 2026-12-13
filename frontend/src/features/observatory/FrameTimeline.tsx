import { useEffect, useRef, useState } from 'react';
import type { RefObject, PointerEvent } from 'react';
import { ActionIcon, Group, Text, Tooltip } from '@mantine/core';
import { IconHeart, IconPlayerPlay, IconPlayerPause, IconPlayerSkipBack, IconPlayerSkipForward, IconVolume, IconVolumeOff } from '@tabler/icons-react';
import { api } from '../../api/client';

type SavedFrame={id:number;offset:number};
type Preview={url:string};
const THUMBS=8;
const cache=new Map<string,{previews:Preview[];interval:number}>();
const format=(t:number)=>Math.floor(Math.max(0,t)/60)+':'+String(Math.floor(Math.max(0,t)%60)).padStart(2,'0')+'.'+String(Math.floor(Math.max(0,t)%1*100)).padStart(2,'0');

export function FrameTimeline({video,base,preserved,duration,position,ready,saved,cover,onSeek,onCadence,onUnauthorized}:{
  video:RefObject<HTMLVideoElement|null>;base:string;preserved:boolean;duration:number;position:number;ready:boolean;
  saved:SavedFrame[];cover?:number;onSeek:(seconds:number)=>void;onCadence:(seconds:number)=>void;onUnauthorized:()=>void;
}){
  const key=base+':'+preserved;
  const [previews,setPreviews]=useState<Preview[]>(()=>cache.get(key)?.previews??[]);
  const [interval,setIntervalValue]=useState(()=>cache.get(key)?.interval||0);
  const [playing,setPlaying]=useState(false);
  const [muted,setMuted]=useState(false);
  const lastDragSeek=useRef(0);
  const callbacks=useRef({onCadence,onUnauthorized,onSeek});
  callbacks.current={onCadence,onUnauthorized,onSeek};
  const cadence=interval||1/30;
  const [drag,setDrag]=useState<number|null>(null);
  const displayed=drag??position;
  const dragRef=useRef<number|null>(null);
  useEffect(()=>{
    const v=video.current;if(!v)return;
    const sync=()=>{setPlaying(!v.paused&&!v.ended);setMuted(v.muted);};
    v.addEventListener('play',sync);v.addEventListener('pause',sync);v.addEventListener('ended',sync);v.addEventListener('volumechange',sync);
    sync();return()=>{v.removeEventListener('play',sync);v.removeEventListener('pause',sync);v.removeEventListener('ended',sync);v.removeEventListener('volumechange',sync);};
  },[video]);
  useEffect(()=>{
    const found=cache.get(key);
    setPreviews(found?.previews??[]);setIntervalValue(found?.interval??0);
    callbacks.current.onCadence(found?.interval??0);
    if(found)return;
    const controller=new AbortController();
    let timer:number|undefined;
    async function load(attempt=0){
      try{
        const result=await api.GET('/api/journal/{oid}/filmstrip',{params:{path:{oid:Number(base.split('/').pop())},query:{preserved}},signal:controller.signal});
        if(controller.signal.aborted)return;
        if(result.response.status===401){callbacks.current.onUnauthorized();return;}
        if(result.response.status===503&&attempt<6){timer=window.setTimeout(()=>void load(attempt+1),2000);return;}
        if(!result.data)return;
        const entry={previews:result.data.previews.map(url=>({url})),interval:result.data.cadence};
        cache.set(key,entry);while(cache.size>12)cache.delete(cache.keys().next().value!);
        setPreviews(entry.previews);setIntervalValue(entry.interval);callbacks.current.onCadence(entry.interval);
      }catch{/* thumbnails are optional */}
    }
    void load();
    return()=>{controller.abort();if(timer!==undefined)clearTimeout(timer);};
  },[key,base,preserved]);
  function step(direction:number){
    const v=video.current;if(!v||v.seeking||v.readyState<2)return;
    v.pause();
    // For constant frame rate recordings, measured cadence steps to adjacent
    // sample centers. Time-based seeking remains approximate for VFR sources.
    callbacks.current.onSeek(Math.max(0,Math.min(duration-.001,v.currentTime+direction*cadence)));
  }
  useEffect(()=>{
    const handler=(e:KeyboardEvent)=>{
      if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||e.defaultPrevented)return;
      const target=e.target as HTMLElement|null;
      if(target?.closest('input,textarea,select,button,[contenteditable],video'))return;
      if(!video.current?.paused||!ready)return;
      if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();step(e.key==='ArrowLeft'?-1:1);}
    };
    window.addEventListener('keydown',handler);return()=>window.removeEventListener('keydown',handler);
  },[ready,cadence,duration]);
  function target(e:PointerEvent<HTMLDivElement>){
    const rect=e.currentTarget.getBoundingClientRect();
    return Math.max(0,Math.min(Math.max(0,duration-.001),(e.clientX-rect.left)/Math.max(1,rect.width)*duration));
  }
  const fraction=(t:number)=>Math.max(0,Math.min(100,t/Math.max(duration,.001)*100));
  return <div className="frame-timeline">
    <div className="frame-markers">
      {saved.map(p=><button key={p.id} className="frame-marker" style={{left:fraction(p.offset)+'%'}} aria-label={'Go to saved photo at '+format(p.offset)} title={'Saved photo · '+format(p.offset)} onClick={()=>callbacks.current.onSeek(p.offset)}><IconHeart size={13} fill="currentColor"/></button>)}
      {cover!=null&&<span className="frame-cover-marker" style={{left:fraction(cover)+'%'}} title="Cover photograph"/>}
    </div>
    <div className="frame-track" role="slider" tabIndex={0} aria-label="Recording timeline" aria-valuemin={0} aria-valuemax={duration} aria-valuenow={displayed} aria-valuetext={format(displayed)}
      onPointerDown={e=>{if(duration<=0)return;video.current?.pause();e.currentTarget.setPointerCapture(e.pointerId);const at=target(e);dragRef.current=at;setDrag(at);lastDragSeek.current=performance.now();callbacks.current.onSeek(at);}}
      onPointerMove={e=>{if(dragRef.current==null)return;const at=target(e);dragRef.current=at;setDrag(at);if(!video.current?.seeking&&performance.now()-lastDragSeek.current>120){lastDragSeek.current=performance.now();callbacks.current.onSeek(at);}}}
      onPointerUp={e=>{if(dragRef.current==null)return;const at=target(e);dragRef.current=null;setDrag(null);callbacks.current.onSeek(at);}}
      onPointerCancel={()=>{dragRef.current=null;setDrag(null);}}
      onKeyDown={e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();step(e.key==='ArrowLeft'?-1:1);}else if(e.key==='Home'||e.key==='End'){e.preventDefault();callbacks.current.onSeek(e.key==='Home'?0:Math.max(0,duration-.001));}}}>
      {Array.from({length:THUMBS},(_,i)=><div key={i} className="frame-track-cell">{previews[i]&&<img src={previews[i].url} alt="" draggable={false}/>}</div>)}
      <span className="frame-playhead" style={{left:fraction(displayed)+'%'}}/>
    </div>
    <Group justify="space-between" gap="xs" mt={4}>
      <Text size="xs" c="dimmed" className="frame-clock">{format(displayed)} / {format(duration)}</Text>
      <Group gap={4} wrap="nowrap">
        <Tooltip label={interval?'Previous frame':'Previous frame (estimated cadence)'}><ActionIcon variant="subtle" color="gray" aria-label="Previous frame" disabled={!ready||position<=0} onClick={()=>step(-1)}><IconPlayerSkipBack size={19}/></ActionIcon></Tooltip>
        <Tooltip label={playing?'Pause':'Play'}><ActionIcon variant="subtle" color="gray" aria-label={playing?'Pause recording':'Play recording'} disabled={duration<=0} onClick={()=>{const v=video.current;if(v){if(v.paused)void v.play().catch(()=>{});else v.pause();}}}>{playing?<IconPlayerPause size={19}/>:<IconPlayerPlay size={19}/>}</ActionIcon></Tooltip>
        <Tooltip label={interval?'Next frame':'Next frame (estimated cadence)'}><ActionIcon variant="subtle" color="gray" aria-label="Next frame" disabled={!ready||position>=duration-.001} onClick={()=>step(1)}><IconPlayerSkipForward size={19}/></ActionIcon></Tooltip>
        <Tooltip label={muted?'Unmute':'Mute'}><ActionIcon variant="subtle" color="gray" aria-label={muted?'Unmute recording':'Mute recording'} onClick={()=>{const v=video.current;if(v){v.muted=!v.muted;setMuted(v.muted);}}}>{muted?<IconVolumeOff size={19}/>:<IconVolume size={19}/>}</ActionIcon></Tooltip>
      </Group>
    </Group>
  </div>;
}

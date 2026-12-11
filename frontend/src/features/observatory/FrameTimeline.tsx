import { useEffect, useRef, useState } from 'react';
import type { RefObject, PointerEvent } from 'react';
import { ActionIcon, Group, Text, Tooltip } from '@mantine/core';
import { IconHeart, IconPlayerPlay, IconPlayerPause, IconPlayerSkipBack, IconPlayerSkipForward, IconVolume, IconVolumeOff } from '@tabler/icons-react';
import { useRecordingSource } from './useRecordingSource';

type SavedFrame={id:number;offset:number};
type Preview={at:number;url:string};
const THUMBS=8;
const cache=new Map<string,{previews:Preview[];interval:number}>();
const format=(t:number)=>Math.floor(Math.max(0,t)/60)+':'+String(Math.floor(Math.max(0,t)%60)).padStart(2,'0')+'.'+String(Math.floor(Math.max(0,t)%1*100)).padStart(2,'0');

function seek(video:HTMLVideoElement,at:number,signal:AbortSignal):Promise<void>{
  if(signal.aborted)return Promise.reject(Error('Cancelled'));
  if(Math.abs(video.currentTime-at)<.005&&!video.seeking&&video.readyState>=2)return Promise.resolve();
  return new Promise((resolve,reject)=>{
    const cleanup=()=>{clearTimeout(timer);video.removeEventListener('seeked',done);video.removeEventListener('error',failed);signal.removeEventListener('abort',failed);};
    const done=()=>{cleanup();resolve();};
    const failed=()=>{cleanup();reject(Error('Frame unavailable'));};
    const timer=window.setTimeout(failed,12000);
    video.addEventListener('seeked',done,{once:true});video.addEventListener('error',failed,{once:true});
    signal.addEventListener('abort',failed,{once:true});
    try{video.currentTime=at;}catch{failed();}
  });
}

function sampleCadence(video:HTMLVideoElement,signal:AbortSignal):Promise<number>{
  if(!video.requestVideoFrameCallback)return Promise.resolve(0);
  return new Promise(resolve=>{
    let callback=0,last=0,lastCount=0,intervals:number[]=[];
    let finished=false;
    const finish=()=>{
      if(finished)return;finished=true;clearTimeout(timer);signal.removeEventListener('abort',finish);
      video.cancelVideoFrameCallback(callback);video.pause();
      intervals.sort((a,b)=>a-b);resolve(intervals.length>=3?intervals[Math.floor(intervals.length/2)]:0);
    };
    const timer=window.setTimeout(finish,1600);
    const frame:VideoFrameRequestCallback=(_,m)=>{
      if(lastCount&&m.presentedFrames>lastCount){
        const dt=(m.mediaTime-last)/(m.presentedFrames-lastCount);
        if(dt>.005&&dt<.5)intervals.push(dt);
      }
      last=m.mediaTime;lastCount=m.presentedFrames;
      if(intervals.length>=8)finish();else callback=video.requestVideoFrameCallback(frame);
    };
    signal.addEventListener('abort',finish,{once:true});
    callback=video.requestVideoFrameCallback(frame);
    void video.play().catch(finish);
  });
}

export function FrameTimeline({video,base,preserved,duration,position,ready,saved,cover,onSeek,onCadence,onUnauthorized}:{
  video:RefObject<HTMLVideoElement|null>;base:string;preserved:boolean;duration:number;position:number;ready:boolean;
  saved:SavedFrame[];cover?:number;onSeek:(seconds:number)=>void;onCadence:(seconds:number)=>void;onUnauthorized:()=>void;
}){
  const key=base+':'+preserved+':'+duration;
  const [sampling,setSampling]=useState(false);
  const [previews,setPreviews]=useState<Preview[]>(()=>cache.get(key)?.previews??[]);
  const [interval,setIntervalValue]=useState(()=>cache.get(key)?.interval||0);
  const [playing,setPlaying]=useState(false);
  const [muted,setMuted]=useState(false);
  const lastDragSeek=useRef(0);
  const [samplerReady,setSamplerReady]=useState(false);
  const sampler=useRef<HTMLVideoElement>(null);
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
    setSamplerReady(false);setSampling(false);
    if(found||duration<=0)return;
    // Do not compete with initial visible playback; sampling is optional.
    const timer=window.setTimeout(()=>setSampling(true),2500);
    return()=>clearTimeout(timer);
  },[key,duration]);
  useRecordingSource(sampler,base,sampling,preserved,0,()=>setSampling(false),()=>callbacks.current.onUnauthorized());
  useEffect(()=>{
    if(!sampling||!samplerReady)return;
    const v=sampler.current;if(!v)return;
    const controller=new AbortController();
    void (async()=>{
      const result:Preview[]=[];
      let measured=0;
      try{
        measured=await sampleCadence(v,controller.signal);
        if(controller.signal.aborted)return;
        setIntervalValue(measured);callbacks.current.onCadence(measured);
        const count=THUMBS;
        for(let i=0;i<count;i++){
          const at=Math.min(Math.max(0,duration-.08),duration*(i+.5)/count);
          await seek(v,at,controller.signal);
          if(controller.signal.aborted)return;
          const c=document.createElement('canvas');
          const scale=Math.min(1,192/Math.max(v.videoWidth,v.videoHeight));
          c.width=Math.max(1,Math.round(v.videoWidth*scale));c.height=Math.max(1,Math.round(v.videoHeight*scale));
          const ctx=c.getContext('2d');if(!ctx)break;
          ctx.drawImage(v,0,0,c.width,c.height);
          result.push({at,url:c.toDataURL('image/jpeg',.65)});
          setPreviews([...result]);
        }
        if(result.length===count){
          cache.set(key,{previews:result,interval:measured});
          while(cache.size>12)cache.delete(cache.keys().next().value!);
        }
      }catch{/* a missing thumbnail does not affect playback */}
      finally{if(!controller.signal.aborted)setSampling(false);}
    })();
    return()=>controller.abort();
  },[sampling,samplerReady,key,duration]);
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
    {sampling&&<video ref={sampler} className="filmstrip-sampler" muted playsInline preload="auto" aria-hidden="true" tabIndex={-1} onLoadedData={()=>setSamplerReady(true)}/>}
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

import { useEffect, useRef, useState } from 'react';
import type { ReactNode, RefObject } from 'react';
import { ActionIcon, Menu, Text, Tooltip } from '@mantine/core';
import { IconCheck, IconMaximize, IconPlayerPause, IconPlayerPlay, IconPlayerSkipBack, IconPlayerSkipForward, IconSettings, IconVolume, IconVolumeOff } from '@tabler/icons-react';

export type QualityOption = {value:string;label:string};
export const LIVE_DELAY = 3.5;

export function liveWindow(video:HTMLVideoElement){
  // Native HLS can seek within its advertised sliding playlist. MSE's
  // seekable range can include evicted media; use actual buffered ranges.
  const ranges=video.getAttribute('src')?.startsWith('/api/live-hls/')&&video.seekable.length
    ?video.seekable:video.buffered;
  if(!ranges.length)return null;
  const i=ranges.length-1;
  const start=ranges.start(i),end=ranges.end(i);
  if(!Number.isFinite(start)||!Number.isFinite(end)||end<=start)return null;
  return {start,end,edge:Math.max(start,end-LIVE_DELAY)};
}

function formatDelay(seconds:number){
  const t=Math.max(0,Math.floor(seconds));
  return '-'+Math.floor(t/60)+':'+String(t%60).padStart(2,'0');
}

export function PlayerControls({video,quality,qualities,onQuality,onFullscreen,onStep,ready=true,position=0,duration=0,live=false,onLiveSeek,onToggle,audioAllowed=true,hidden=false,extras,onMenuChange}:{
  video:RefObject<HTMLVideoElement|null>;quality:string;qualities:QualityOption[];
  onQuality:(value:string)=>void;onFullscreen:()=>void;onStep?:(direction:number)=>void;
  hidden?:boolean;extras?:ReactNode;onMenuChange?:(open:boolean)=>void;audioAllowed?:boolean;ready?:boolean;position?:number;duration?:number;live?:boolean;
  onLiveSeek?:(at:number,follow:boolean)=>void;onToggle?:(video:HTMLVideoElement)=>void;
}){
  const [playing,setPlaying]=useState(false);
  const [muted,setMuted]=useState(live);
  const [rewind,setRewind]=useState<{start:number;end:number;edge:number;position:number}|null>(null);
  const toggleRef=useRef(onToggle);toggleRef.current=onToggle;
  const readyRef=useRef(ready);readyRef.current=ready;
  function toggle(v:HTMLVideoElement){
    // A running video can still be paused during a stall; never start an unready recording.
    if(!live&&!readyRef.current&&(v.paused||v.ended))return;
    toggleRef.current?.(v);
    if(v.paused||v.ended)void v.play().catch(()=>{});else v.pause();
  }
  useEffect(()=>{
    const v=video.current;if(!v)return;
    const sync=()=>{setPlaying(!v.paused&&!v.ended);setMuted(v.muted||v.volume===0);};
    const events=['play','playing','pause','ended','volumechange','loadedmetadata','emptied'];
    const click=()=>toggle(v);
    const key=(e:KeyboardEvent)=>{
      if(e.code!=='Space'&&e.key!==' ')return;
      if(e.defaultPrevented||e.repeat||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
      const target=e.target instanceof Element?e.target:null;
      if(target?.closest('input,textarea,select,button,a,[contenteditable],[role="button"],[role="menuitem"],[role="slider"]'))return;
      // A modal may temporarily cover the live view before it unmounts.
      const dialog=document.querySelector('[role="dialog"][aria-modal="true"]');
      if(dialog&&!dialog.contains(v))return;
      e.preventDefault();toggle(v);
    };
    const update=()=>{
      if(!live)return;
      const range=liveWindow(v);
      setRewind(range?{...range,position:v.currentTime}:null);
    };
    events.forEach(event=>v.addEventListener(event,sync));sync();
    v.addEventListener('click',click);
    window.addEventListener('keydown',key);
    const timer=live?window.setInterval(update,250):undefined;
    update();
    return()=>{
      events.forEach(event=>v.removeEventListener(event,sync));
      v.removeEventListener('click',click);window.removeEventListener('keydown',key);
      if(timer!==undefined)clearInterval(timer);
    };
  },[video,live]);
  const label=qualities.find(option=>option.value===quality)?.label??'Original';
  const behind=rewind?Math.max(0,rewind.edge-rewind.position):0;
  return <div className={'player-controls'+(live?' has-rewind':'')+(hidden?' player-controls-hidden':'')} role="group" aria-label={live?'Live video controls':'Recording controls'}>
    {live&&<div className="live-rewind-track"><input type="range" aria-label="Live rewind timeline" aria-valuetext={rewind?behind>1?formatDelay(behind)+' behind live':'Live':'Rewind unavailable'} min={rewind?.start??0} max={rewind?.edge??0} step="any" disabled={!rewind||rewind.edge<=rewind.start} value={rewind?Math.max(rewind.start,Math.min(rewind.edge,rewind.position)):0} onChange={e=>{const at=Number(e.currentTarget.value);onLiveSeek?.(at,false);setRewind(old=>old?{...old,position:at}:old);}}/></div>}
    <Tooltip label={playing?'Pause':ready||live?'Play':'Loading recording'}><ActionIcon variant="transparent" disabled={!live&&!ready&&!playing} aria-label={playing?(live?'Pause live video':'Pause recording'):(live?'Play live video':'Play recording')} onClick={()=>{const v=video.current;if(v)toggle(v);}}>{playing?<IconPlayerPause size={19}/>:<IconPlayerPlay size={19}/>}</ActionIcon></Tooltip>
    {onStep&&<><Tooltip label="Previous frame"><ActionIcon variant="transparent" aria-label="Previous frame" disabled={!ready||position<=0} onClick={()=>onStep(-1)}><IconPlayerSkipBack size={18}/></ActionIcon></Tooltip>
      <Tooltip label="Next frame"><ActionIcon variant="transparent" aria-label="Next frame" disabled={!ready||position>=duration-.001} onClick={()=>onStep(1)}><IconPlayerSkipForward size={18}/></ActionIcon></Tooltip></>}
    {audioAllowed&&<Tooltip label={muted?'Unmute':'Mute'}><ActionIcon variant="transparent" aria-label={muted?(live?'Unmute live video':'Unmute recording'):(live?'Mute live video':'Mute recording')} onClick={()=>{const v=video.current;if(v){if(v.volume===0)v.volume=1;v.muted=!muted;setMuted(v.muted);}}}>{muted?<IconVolumeOff size={19}/>:<IconVolume size={19}/>}</ActionIcon></Tooltip>}
    {live&&<><button type="button" className={'live-edge-button'+(rewind&&behind<=1&&playing?' is-current':'')} disabled={!rewind} aria-label="Return to live" title="Return to live" onClick={()=>{if(rewind)onLiveSeek?.(rewind.edge,true);}}><span className="live-edge-dot"/>LIVE</button>{rewind&&behind>1&&<span className="live-rewind-delay" aria-label="Time behind live">{formatDelay(behind)}</span>}</>}
    <span className="player-control-spacer"/>
    {extras}
    <Menu position="top-end" withinPortal={false} shadow="md" onChange={onMenuChange}>
      <Menu.Target><button className="player-quality-button" type="button" aria-label={live?'Live quality':'Recording quality'} title={'Quality: '+label}><IconSettings size={19}/><span>{quality==='original'?'Original':quality.toUpperCase()}</span></button></Menu.Target>
      <Menu.Dropdown className="player-quality-menu"><Menu.Label>Quality</Menu.Label>{qualities.map(option=><Menu.Item key={option.value} onClick={()=>onQuality(option.value)} rightSection={option.value===quality?<IconCheck size={16}/>:undefined}>{option.label}</Menu.Item>)}
        {qualities.length===1&&<Text size="xs" c="dimmed" px="sm" py={4}>Only original is available</Text>}
      </Menu.Dropdown>
    </Menu>
    <Tooltip label="Fullscreen"><ActionIcon variant="transparent" aria-label={live?'Fullscreen live video':'Fullscreen recording'} onClick={onFullscreen}><IconMaximize size={19}/></ActionIcon></Tooltip>
  </div>;
}

import { useEffect, useState } from 'react';
import type { RefObject } from 'react';
import { ActionIcon, Menu, Text, Tooltip } from '@mantine/core';
import { IconCheck, IconMaximize, IconPlayerPause, IconPlayerPlay, IconPlayerSkipBack, IconPlayerSkipForward, IconSettings, IconVolume, IconVolumeOff } from '@tabler/icons-react';

export type QualityOption = {value:string;label:string};

export function PlayerControls({video,quality,qualities,onQuality,onFullscreen,onStep,ready=true,position=0,duration=0,live=false}:{
  video:RefObject<HTMLVideoElement|null>;quality:string;qualities:QualityOption[];
  onQuality:(value:string)=>void;onFullscreen:()=>void;onStep?:(direction:number)=>void;
  ready?:boolean;position?:number;duration?:number;live?:boolean;
}){
  const [playing,setPlaying]=useState(false);
  const [muted,setMuted]=useState(live);
  useEffect(()=>{
    const v=video.current;if(!v)return;
    const sync=()=>{setPlaying(!v.paused&&!v.ended);setMuted(v.muted||v.volume===0);};
    const events=['play','playing','pause','ended','volumechange','loadedmetadata','emptied'];
    events.forEach(event=>v.addEventListener(event,sync));sync();
    return()=>events.forEach(event=>v.removeEventListener(event,sync));
  },[video]);
  const label=qualities.find(option=>option.value===quality)?.label??'Original';
  return <div className="player-controls" role="group" aria-label={live?'Live video controls':'Recording controls'}>
    <Tooltip label={playing?'Pause':'Play'}><ActionIcon variant="transparent" aria-label={playing?(live?'Pause live video':'Pause recording'):(live?'Play live video':'Play recording')} onClick={()=>{const v=video.current;if(v){if(v.paused||v.ended)void v.play().catch(()=>{});else v.pause();}}}>{playing?<IconPlayerPause size={19}/>:<IconPlayerPlay size={19}/>}</ActionIcon></Tooltip>
    {onStep&&<><Tooltip label="Previous frame"><ActionIcon variant="transparent" aria-label="Previous frame" disabled={!ready||position<=0} onClick={()=>onStep(-1)}><IconPlayerSkipBack size={18}/></ActionIcon></Tooltip>
      <Tooltip label="Next frame"><ActionIcon variant="transparent" aria-label="Next frame" disabled={!ready||position>=duration-.001} onClick={()=>onStep(1)}><IconPlayerSkipForward size={18}/></ActionIcon></Tooltip></>}
    <Tooltip label={muted?'Unmute':'Mute'}><ActionIcon variant="transparent" aria-label={muted?(live?'Unmute live video':'Unmute recording'):(live?'Mute live video':'Mute recording')} onClick={()=>{const v=video.current;if(v){if(v.volume===0)v.volume=1;v.muted=!muted;setMuted(v.muted);}}}>{muted?<IconVolumeOff size={19}/>:<IconVolume size={19}/>}</ActionIcon></Tooltip>
    <span className="player-control-spacer"/>
    <Menu position="top-end" withinPortal={false} shadow="md">
      <Menu.Target><button className="player-quality-button" type="button" aria-label={live?'Live quality':'Recording quality'} title={'Quality: '+label}><IconSettings size={19}/><span>{quality==='original'?'Original':quality.toUpperCase()}</span></button></Menu.Target>
      <Menu.Dropdown className="player-quality-menu"><Menu.Label>Quality</Menu.Label>{qualities.map(option=><Menu.Item key={option.value} onClick={()=>onQuality(option.value)} rightSection={option.value===quality?<IconCheck size={16}/>:undefined}>{option.label}</Menu.Item>)}
        {qualities.length===1&&<Text size="xs" c="dimmed" px="sm" py={4}>Only original is available</Text>}
      </Menu.Dropdown>
    </Menu>
    <Tooltip label="Fullscreen"><ActionIcon variant="transparent" aria-label={live?'Fullscreen live video':'Fullscreen recording'} onClick={onFullscreen}><IconMaximize size={19}/></ActionIcon></Tooltip>
  </div>;
}

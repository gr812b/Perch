import { useEffect, useRef, useState } from 'react';
import { ActionIcon, Alert, Button, Checkbox, Collapse, Group, Modal, SegmentedControl, Stack, Text, Textarea, TextInput, Title, Tooltip } from '@mantine/core';
import { IconCheck, IconPencil, IconPhoto, IconStar, IconX } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
import { durationLabel, observationDate, observationTitle, type Observation } from './ObservationMedia';

type Edit = components['schemas']['Edit'];
type Candidate = {offset:number; jpeg:string; thumbnail:string};
const mutation={'X-Perch-Request':'1'};
const formatOffset=(s:number)=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
function jpeg(video: HTMLVideoElement,maxWidth:number,maxLength:number) {
  if(!video.videoWidth||!video.videoHeight||video.readyState<2)throw new Error('Video frame unavailable');
  const canvas=document.createElement('canvas');
  const scale=Math.min(1,maxWidth/video.videoWidth, maxWidth/video.videoHeight);
  canvas.width=Math.max(1,Math.round(video.videoWidth*scale));
  canvas.height=Math.max(1,Math.round(video.videoHeight*scale));
  const ctx=canvas.getContext('2d');
  if(!ctx)throw new Error('Canvas unavailable');
  ctx.drawImage(video,0,0,canvas.width,canvas.height);
  for(const quality of [.86,.72,.55,.4]){
    const encoded=canvas.toDataURL('image/jpeg',quality).split(',')[1];
    if(encoded&&encoded.length<=maxLength)return encoded;
  }
  throw new Error('Image too large');
}
function capture(video:HTMLVideoElement):Candidate {
  return {offset:video.currentTime,jpeg:jpeg(video,1600,800000),thumbnail:jpeg(video,320,90000)};
}
function seek(video:HTMLVideoElement,at:number,signal:AbortSignal):Promise<void>{
  if(signal.aborted)return Promise.reject(new Error('Cancelled'));
  if(!video.seeking&&Math.abs(video.currentTime-at)<.015&&video.readyState>=2)return Promise.resolve();
  return new Promise((resolve,reject)=>{
    const finish=(error?:Error)=>{
      clearTimeout(timer);
      video.removeEventListener('seeked',done);
      video.removeEventListener('error',failed);
      signal.removeEventListener('abort',cancel);
      error?reject(error):resolve();
    };
    const done=()=>finish();
    const failed=()=>finish(new Error('Frame unavailable'));
    const cancel=()=>finish(new Error('Cancelled'));
    const timer=window.setTimeout(failed,10000);
    video.addEventListener('seeked',done,{once:true});
    video.addEventListener('error',failed,{once:true});
    signal.addEventListener('abort',cancel,{once:true});
    try{video.currentTime=at;}catch{failed();}
  });
}

function ObservationContent({item,onChanged,onClose,onUnauthorized}:{
  item:Observation;onChanged:(item:Observation)=>void;onClose:()=>void;onUnauthorized:()=>void;
}){
  const [mode,setMode]=useState<'photo'|'video'>('photo');
  const [title,setTitle]=useState(item.title??'');
  const [editing,setEditing]=useState(false);
  const [note,setNote]=useState(item.note);
  const [species,setSpecies]=useState(item.species??'');
  const [advanced,setAdvanced]=useState(false);
  const [box,setBox]=useState(!item.photo_version);
  const [photoError,setPhotoError]=useState(false);
  const [clipError,setClipError]=useState(false);
  const [ready,setReady]=useState(false);
  const [generating,setGenerating]=useState(false);
  const [candidates,setCandidates]=useState<Candidate[]>([]);
  const [candidate,setCandidate]=useState<Candidate>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const video=useRef<HTMLVideoElement>(null);
  const generation=useRef<AbortController|null>(null);
  const mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;generation.current?.abort();};},[]);
  const base='/api/journal/'+item.id;
  const hasClip=item.has_clip||item.preserved_clip;
  const photoSrc=candidate?'data:image/jpeg;base64,'+candidate.jpeg
    :box?base+'/snapshot?height=1080&bbox=true'
    :item.photo_version?base+'/photo?v='+item.photo_version
    :item.preserved_frame?base+'/frame':base+'/snapshot?height=1080&bbox=false';

  useEffect(()=>{setPhotoError(false);},[photoSrc]);

  async function action(kind:'edit'|'frame'|'clip'|'photo',changes?:Partial<Edit>,frame?:Candidate){
    if(busy)return false;
    setBusy(true);setError('');
    try{
      const path={oid:item.id};
      const result=kind==='edit'?await api.PATCH('/api/journal/{oid}',{params:{path},headers:mutation,body:{reset_species:false,...changes}})
        :kind==='photo'&&frame?await api.POST('/api/journal/{oid}/photo',{params:{path},headers:mutation,body:{clip_offset:frame.offset,jpeg:frame.jpeg,thumbnail:frame.thumbnail}})
        :kind==='frame'?await api.POST('/api/journal/{oid}/preserve-frame',{params:{path},headers:mutation})
        :await api.POST('/api/journal/{oid}/preserve-clip',{params:{path},headers:mutation});
      if(result.response.status===401){onUnauthorized();return false;}
      if(!result.data)throw new Error();
      onChanged(result.data);
      return true;
    }catch{if(mounted.current)setError('Could not save. The recording may be unavailable or storage full.');return false;}
    finally{if(mounted.current)setBusy(false);}
  }
  async function generate(){
    const v=video.current;
    if(!v||!ready||!Number.isFinite(v.duration)||v.duration<=0||generating)return;
    generation.current?.abort();
    const controller=new AbortController();generation.current=controller;
    const original=v.currentTime;v.pause();setGenerating(true);setCandidates([]);setError('');
    try{
      for(const fraction of [.08,.28,.5,.72,.92]){
        await seek(v,Math.min(Math.max(0,v.duration-.05),v.duration*fraction),controller.signal);
        if(controller.signal.aborted)return;
        const frame=capture(v);
        setCandidates(old=>[...old,frame]);
      }
    }catch{if(!controller.signal.aborted&&mounted.current)setError('Some clip frames could not be loaded. You can select a frame in the video instead.');}
    finally{
      if(!controller.signal.aborted&&mounted.current){try{v.currentTime=original;}catch{/* unavailable */}setGenerating(false);}
      if(generation.current===controller)generation.current=null;
    }
  }
  function switchMode(value:string){
    generation.current?.abort();setGenerating(false);
    if(value==='photo')video.current?.pause();
    setMode(value as 'photo'|'video');
  }
  function fromVideo(){
    try{
      if(!video.current)throw new Error();
      video.current.pause();setCandidate(capture(video.current));setBox(false);switchMode('photo');setError('');
    }catch{setError('No decoded frame available yet.');}
  }
  async function savePhoto(){
    if(candidate&&await action('photo',undefined,candidate)){
      setCandidate(undefined);setBox(false);
    }
  }
  return <Stack gap="md">
    <Group align="center" wrap="nowrap" gap="sm">
      <Tooltip label={item.favorite?'Remove favorite':'Favorite'}><ActionIcon size="xl" variant="subtle" color={item.favorite?'yellow':'gray'} disabled={busy} aria-label={item.favorite?'Remove favorite':'Favorite'} onClick={()=>void action('edit',{favorite:!item.favorite})}><IconStar size={25} fill={item.favorite?'currentColor':'none'} stroke={1.7}/></ActionIcon></Tooltip>
      <div className="dialog-heading">
        {editing?<form onSubmit={async e=>{e.preventDefault();if(await action('edit',{title:title.trim()||null}))setEditing(false);}}><Group gap={5} wrap="nowrap"><TextInput aria-label="Observation title" value={title} placeholder={item.species??'Unknown bird'} maxLength={160} onChange={e=>setTitle(e.currentTarget.value)} autoFocus style={{flex:1}}/><ActionIcon type="submit" disabled={busy} aria-label="Save title" variant="light"><IconCheck size={18}/></ActionIcon><ActionIcon variant="subtle" color="gray" aria-label="Cancel title edit" onClick={()=>{setTitle(item.title??'');setEditing(false);}}><IconX size={17}/></ActionIcon></Group></form>
        :<Group gap={6} wrap="nowrap"><Title order={2} size="h3" style={{overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap",minWidth:0}}>{observationTitle(item)}</Title><Tooltip label="Edit title"><ActionIcon variant="subtle" color="gray" aria-label="Edit title" onClick={()=>setEditing(true)}><IconPencil size={17}/></ActionIcon></Tooltip></Group>}
        <Text size="xs" c="dimmed">{observationDate(item.observed_at)}{durationLabel(item)!=='—'?' · '+durationLabel(item):''}{item.title?' · '+(item.species??'Unknown bird'):''}</Text>
      </div>
      <ActionIcon variant="subtle" color="gray" size="lg" aria-label="Close observation" onClick={onClose}><IconX size={21}/></ActionIcon>
    </Group>
    {error&&<Alert color="red">{error}</Alert>}
    <div className="observation-media-stage">
      {mode==='photo'&&(photoError?<div className="dialog-photo-unavailable"><IconPhoto size={30}/><Text size="sm" c="dimmed">Photo unavailable</Text>{box&&<Button size="xs" variant="default" onClick={()=>setBox(false)}>Show unmarked photo</Button>}{item.preserved_frame&&<a href={base+'/frame'}>Original frame</a>}</div>
        :<img className="dialog-photo" src={photoSrc} alt={box?'Tracked bird with detection box':observationTitle(item)} onError={()=>setPhotoError(true)}/>)}
      {hasClip&&<video className="dialog-video" ref={video} controls playsInline preload="auto" src={base+'/clip'} style={mode==='photo'?{position:'absolute',width:1,height:1,opacity:0,pointerEvents:'none'}:undefined} tabIndex={mode==='photo'?-1:0} aria-hidden={mode==='photo'} onLoadedData={()=>setReady(true)} onError={()=>{setClipError(true);setReady(false);}}/>}
      {mode==='video'&&clipError&&<Text p="md" c="dimmed" size="sm">Clip unavailable.</Text>}
    </div>
    <Group justify="space-between" align="center">
      <SegmentedControl size="sm" value={mode} onChange={switchMode} data={[{value:'photo',label:'Photo'},{value:'video',label:'Video',disabled:!hasClip}]}/>
      {mode==='photo'&&!candidate&&<Checkbox size="sm" label="Detection box" checked={box} disabled={!item.event_id} onChange={e=>setBox(e.currentTarget.checked)}/>}
      {mode==='video'&&<Button variant="light" size="xs" disabled={!ready||clipError} onClick={fromVideo}>Use current frame</Button>}
    </Group>
    {mode==='photo'&&hasClip&&<Stack gap="xs">
      <Group justify="space-between"><Text fw={500} size="sm">Choose photograph</Text><Button variant="subtle" color="gray" size="compact-sm" loading={generating} disabled={!ready||clipError} onClick={()=>void generate()}>{candidates.length?'Refresh frames':'Choose frames'}</Button></Group>
      {candidates.length>0&&<div className="candidate-strip">{candidates.map(frame=><button key={frame.offset} className={'candidate-frame '+(candidate===frame?'selected':'')} aria-label={'Select frame '+formatOffset(frame.offset)} onClick={()=>{setCandidate(frame);setBox(false);}}><img src={'data:image/jpeg;base64,'+frame.thumbnail} alt="Clip frame"/><Text size="xs" c="dimmed">{formatOffset(frame.offset)}</Text></button>)}</div>}
      {candidate&&<Group justify="end"><Button variant="default" size="xs" onClick={()=>setCandidate(undefined)}>Cancel</Button><Button size="xs" loading={busy} onClick={()=>void savePhoto()}>Set as observation photo</Button></Group>}
      {clipError&&<Text size="xs" c="dimmed">Clip unavailable for frame selection.</Text>}
    </Stack>}
    <Group gap="xs">
      <Button size="xs" variant="default" disabled={busy||item.preserved_frame} onClick={()=>void action('frame')}>{item.preserved_frame?'Original photo saved':'Keep original photo'}</Button>
      <Button size="xs" variant="default" disabled={busy||item.preserved_clip||item.end==null||!item.has_clip} onClick={()=>void action('clip')}>{item.preserved_clip?'Video saved':'Keep video'}</Button>
    </Group>
    <Textarea label="Notes" placeholder="Add a note..." value={note} maxLength={4000} onChange={e=>setNote(e.currentTarget.value)} autosize minRows={2}/>
    {note!==item.note&&<Group justify="end"><Button size="xs" loading={busy} onClick={()=>void action('edit',{note})}>Save note</Button></Group>}
    <Button size="compact-sm" variant="subtle" color="gray" onClick={()=>setAdvanced(v=>!v)} style={{alignSelf:'flex-start'}}>{advanced?'Hide detection details':'Detection details'}</Button>
    <Collapse in={advanced}><Stack gap="xs">
      <Text size="xs" c="dimmed">Provider: {item.provider_species??'Unknown'} · {item.model??'Unreported model'}</Text>
      <Text size="xs" c="dimmed">Species score: {item.species_score==null?'—':Math.round(item.species_score*100)+'%'} · Detection: {item.detection_score==null?'—':Math.round(item.detection_score*100)+'%'}</Text>
      <TextInput label="Correct species" value={species} maxLength={160} onChange={e=>setSpecies(e.currentTarget.value)}/>
      <Group><Button variant="default" size="xs" disabled={busy} onClick={()=>void action('edit',{species:species.trim()||null})}>Save correction</Button>{item.corrected&&<Button variant="subtle" size="xs" disabled={busy} onClick={async()=>{if(await action('edit',{reset_species:true}))setSpecies(item.provider_species??'');}}>Use provider result</Button>}</Group>
      <a href={base+'/frame'} target="_blank" rel="noreferrer">Original recording frame</a>
    </Stack></Collapse>
  </Stack>;
}

export function ObservationDialog({item,onClose,onChanged,onUnauthorized}:{
  item:Observation|undefined;onClose:()=>void;onChanged:(item:Observation)=>void;onUnauthorized:()=>void;
}){
  return <Modal opened={!!item} onClose={onClose} withCloseButton={false} title="Observation" classNames={{header:'observation-dialog-header',content:'observation-dialog-content'}} size="min(860px, 96vw)" radius="md" centered padding="lg" transitionProps={{duration:100}}>
    {item&&<ObservationContent key={item.id} item={item} onClose={onClose} onChanged={onChanged} onUnauthorized={onUnauthorized}/>}
  </Modal>;
}

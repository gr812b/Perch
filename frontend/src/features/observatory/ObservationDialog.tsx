import { useEffect, useRef, useState } from 'react';
import { ActionIcon, Alert, Button, Checkbox, Collapse, Group, Modal, Skeleton, Stack, Text, Textarea, TextInput, Title, Tooltip } from '@mantine/core';
import { IconCheck, IconPencil, IconPhoto, IconStar, IconX, IconDownload } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
import { MediaToolbar, expandMedia, exportPhoto, mediaFilename, readMedia } from './MediaToolbar';
import { durationLabel, observationDate, observationTitle, type Observation } from './ObservationMedia';

type Edit = components['schemas']['Edit'];
type Candidate = {offset:number; jpeg:string; thumbnail:string; full:string};
type Preview = {offset:number; thumbnail:string};
type GalleryPhoto=components['schemas']['GalleryPhoto'];
const mutation={'X-Perch-Request':'1'};
const formatOffset=(s:number)=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
const FRAME_COUNT=7;
export function filmstripOffsets(duration:number){
  return Array.from({length:FRAME_COUNT},(_,i)=>Math.max(0,duration-.05)*i/(FRAME_COUNT-1));
}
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
  return {offset:video.currentTime,jpeg:jpeg(video,1600,800000),thumbnail:jpeg(video,320,90000),full:jpeg(video,8192,5500000)};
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

function ObservationContent({item,onChanged,onClose,onUnauthorized,allowShare}:{
  item:Observation;onChanged:(item:Observation)=>void;onClose:()=>void;onUnauthorized:()=>void;allowShare:boolean;
}){
  const [clipUrl,setClipUrl]=useState('');
  const [playing,setPlaying]=useState(false);
  const [clipLoading,setClipLoading]=useState(false);
  const [retry,setRetry]=useState(0);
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
  const [candidates,setCandidates]=useState<(Preview|null)[]>(()=>Array(FRAME_COUNT).fill(null));
  const [clipDuration,setClipDuration]=useState(0);
  const [playhead,setPlayhead]=useState(0);
  const [frameError,setFrameError]=useState(false);
  const [seekingFrame,setSeekingFrame]=useState(false);
  const [decoded,setCandidate]=useState<Candidate>();
  const [showStill,setShowStill]=useState(false);
  const [busy,setBusy]=useState(false);
  const [gallery,setGallery]=useState<GalleryPhoto[]>([]);
  const [mediaBusy,setMediaBusy]=useState(false);
  const [expanded,setExpanded]=useState(false);
  const stage=useRef<HTMLDivElement>(null);
  const [error,setError]=useState('');
  const video=useRef<HTMLVideoElement>(null);
  const generation=useRef<AbortController|null>(null);
  const sampler=useRef<HTMLVideoElement>(null);
  const mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;generation.current?.abort();};},[]);
  const base='/api/journal/'+item.id;
  const hasClip=item.has_clip||item.preserved_clip;
  const useClip=hasClip&&!clipError&&!!clipUrl&&!showStill;
  const candidate=useClip?decoded:undefined;
  const source=candidate?'clip':box?'snapshot':item.photo_version?'chosen':item.preserved_frame?'original':'snapshot';
  const sourceKey=candidate?'clip:'+Math.round(candidate.offset*1000):source==='chosen'?'chosen:'+item.photo_version:source;
  const saved=gallery.find(p=>p.source_key===sourceKey);
  const photoSrc=candidate?'data:image/jpeg;base64,'+candidate.jpeg
    :box?base+'/snapshot?height=1080&bbox=true'
    :item.photo_version?base+'/photo?v='+item.photo_version
    :item.preserved_frame?base+'/frame':base+'/snapshot?height=1080&bbox=false';

  useEffect(()=>{setPhotoError(false);},[photoSrc]);
  // The recorder may return a dynamically generated, non-range-seekable MP4.
  // Fetch it once, share the object URL between the player and thumbnail sampler.
  useEffect(()=>{
    if(!hasClip)return;
    const controller=new AbortController();
    let url='';
    generation.current?.abort();generation.current=null;setGenerating(false);
    setClipLoading(true);setClipError(false);setReady(false);setClipUrl('');setCandidate(undefined);setPlaying(false);setSeekingFrame(false);setFrameError(false);
    setCandidates(Array(FRAME_COUNT).fill(null));setClipDuration(0);setPlayhead(0);
    void (async()=>{
      try{
        const response=await fetch(base+'/clip',{signal:controller.signal,credentials:'same-origin'});
        if(response.status===401){onUnauthorized();return;}
        if(!response.ok||!response.body)throw Error('Clip unavailable');
        const reader=response.body.getReader();
        const chunks:Uint8Array<ArrayBuffer>[]=[];
        let bytes=0;
        try{
          for(;;){
            const {done,value}=await reader.read();if(done)break;
            bytes+=value.byteLength;
            if(bytes>128*1024*1024)throw Error('Clip too large for local seeking');
            chunks.push(new Uint8Array(value));
          }
        }finally{await reader.cancel().catch(()=>{});}
        if(controller.signal.aborted)return;
        url=URL.createObjectURL(new Blob(chunks,{type:'video/mp4'}));
        setClipUrl(url);
      }catch{if(!controller.signal.aborted)setClipError(true);}
      finally{if(!controller.signal.aborted)setClipLoading(false);}
    })();
    return()=>{controller.abort();generation.current?.abort();generation.current=null;if(url)URL.revokeObjectURL(url);};
  },[base,hasClip,retry]);
  useEffect(()=>{
    let active=true;
    void Promise.resolve(api.GET('/api/gallery',{params:{query:{observation_id:item.id,limit:100}}})).then(r=>{if(active&&r?.data)setGallery(r.data.items);}).catch(()=>{});
    return()=>{active=false;};
  },[item.id]);
  const cleanSrc=candidate?'data:image/jpeg;base64,'+candidate.full
    :source==='chosen'?base+'/photo?v='+item.photo_version
    :source==='original'?base+'/frame':base+'/snapshot?native=true&bbox=false';
  async function toggleHeart(){
    if(mediaBusy||(useClip&&!candidate))return;
    setMediaBusy(true);setError('');
    try{
      if(saved){
        const r=await api.DELETE('/api/gallery/{pid}',{params:{path:{pid:saved.id}},headers:mutation});
        if(!r.response.ok)throw Error();
        setGallery(old=>old.filter(p=>p.id!==saved.id));
      }else{
        let thumbnail=candidate?.thumbnail;
        if(!thumbnail){
          const image=new Image();image.src=cleanSrc;await image.decode();
          const canvas=document.createElement('canvas');
          const scale=Math.min(1,320/Math.max(image.naturalWidth,image.naturalHeight));
          canvas.width=Math.max(1,Math.round(image.naturalWidth*scale));canvas.height=Math.max(1,Math.round(image.naturalHeight*scale));
          const ctx=canvas.getContext('2d');if(!ctx)throw Error();ctx.drawImage(image,0,0,canvas.width,canvas.height);
          thumbnail=canvas.toDataURL('image/jpeg',.75).split(',')[1];
        }
        const r=await api.POST('/api/journal/{oid}/gallery',{params:{path:{oid:item.id}},headers:mutation,body:{source,clip_offset:candidate?.offset,jpeg:candidate?.full,thumbnail,version:source==='chosen'?item.photo_version:undefined}});
        if(!r.data)throw Error();setGallery(old=>[r.data!,...old.filter(p=>p.id!==r.data!.id)]);
      }
    }catch{if(mounted.current)setError('Could not update gallery. The photo may be unavailable or storage full.');}
    finally{if(mounted.current)setMediaBusy(false);}
  }
  async function exportCurrent(share:boolean,asVideo=false){
    if(mediaBusy||(share&&!allowShare))return;
    setMediaBusy(true);setError('');
    try{
      if(asVideo&&!share){
        const link=document.createElement('a');link.href=clipUrl||base+'/clip';link.download=mediaFilename(observationTitle(item),item.observed_at,'mp4');document.body.appendChild(link);link.click();link.remove();
      }else{
        const blob=await readMedia(asVideo?(clipUrl||base+'/clip'):saved?'/api/gallery/'+saved.id+'/image':cleanSrc);
        await exportPhoto(blob,observationTitle(item),item.observed_at,share,candidate?'frame-'+Math.round(candidate.offset*1000):'');
      }
    }catch{if(mounted.current)setError('Media could not be exported.');}
    finally{if(mounted.current)setMediaBusy(false);}
  }
  async function fullscreen(){if(!await expandMedia(stage.current))setExpanded(v=>!v);}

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
  // Only this hidden decoder is ever moved by background thumbnail generation.
  async function generate(){
    const v=sampler.current;
    if(!v||v.readyState<2||!Number.isFinite(v.duration)||v.duration<=0||generation.current)return;
    const controller=new AbortController();generation.current=controller;
    setGenerating(true);setFrameError(false);
    try{
      const offsets=filmstripOffsets(v.duration);
      for(let i=0;i<offsets.length;i++){
        await seek(v,offsets[i],controller.signal);
        if(controller.signal.aborted)return;
        const frame={offset:v.currentTime,thumbnail:jpeg(v,320,90000)};
        setCandidates(old=>old.map((value,index)=>index===i?frame:value));
      }
    }catch{if(!controller.signal.aborted)setFrameError(true);}
    finally{if(generation.current===controller){generation.current=null;if(mounted.current)setGenerating(false);}}
  }
  function updateFrame(){
    const v=video.current;
    if(!v||v.seeking||!v.paused||v.readyState<2)return;
    try{setCandidate(capture(v));setPlayhead(v.currentTime);setSeekingFrame(false);}
    catch{setCandidate(undefined);setSeekingFrame(false);setFrameError(true);}
  }
  function selectTime(at:number){
    const v=video.current;
    if(!v||!Number.isFinite(v.duration)||v.duration<=0)return;
    setShowStill(false);v.pause();setPlaying(false);
    const target=Math.min(Math.max(0,v.duration-.05),Math.max(0,at));
    setPlayhead(target);setCandidate(undefined);setSeekingFrame(true);
    if(Math.abs(v.currentTime-target)<.015&&!v.seeking){updateFrame();return;}
    try{v.currentTime=target;}catch{setSeekingFrame(false);setFrameError(true);}
  }
  async function savePhoto(){
    if(candidate&&await action('photo',undefined,candidate)){
      setBox(false);
    }
  }
  return <Stack gap="sm">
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
    <div ref={stage} className={"observation-media-stage"+(expanded?" media-expanded":"")}>
      {expanded&&<ActionIcon className="media-expanded-close" aria-label="Exit fullscreen" onClick={()=>setExpanded(false)}><IconX size={22}/></ActionIcon>}
      {!useClip&&(photoError?<div className="dialog-photo-unavailable"><IconPhoto size={30}/><Text size="sm" c="dimmed">Photo unavailable</Text>{box&&<Button size="xs" variant="default" onClick={()=>setBox(false)}>Show unmarked photo</Button>}{item.preserved_frame&&<a href={base+'/frame'}>Original frame</a>}</div>
        :<img className="dialog-photo" src={photoSrc} alt={box?'Tracked bird with detection box':observationTitle(item)} onError={()=>setPhotoError(true)}/>)}
      {hasClip&&clipUrl&&<video className="dialog-video" ref={video} controls playsInline preload="auto" src={clipUrl} style={useClip?undefined:{display:'none'}} aria-label="Observation video"
        onLoadedMetadata={e=>{const v=e.currentTarget;if(Number.isFinite(v.duration)&&v.duration>0){setClipDuration(v.duration);}}}
        onLoadedData={()=>{setReady(true);updateFrame();}}
        onPlay={()=>{setPlaying(true);setCandidate(undefined);setSeekingFrame(false);}}
        onPause={()=>{setPlaying(false);updateFrame();}}
        onSeeking={()=>{setCandidate(undefined);setSeekingFrame(true);}}
        onSeeked={()=>{setSeekingFrame(false);updateFrame();}}
        onTimeUpdate={e=>setPlayhead(e.currentTarget.currentTime)}
        onEnded={()=>{setPlaying(false);updateFrame();}}
        onError={()=>{setClipError(true);setReady(false);}}/>}
      {clipLoading&&<div className="clip-loading"><Text size="xs">Loading recording…</Text></div>}
    </div>
    {clipUrl&&<video ref={sampler} muted playsInline preload="auto" src={clipUrl} className="filmstrip-sampler" aria-hidden="true" tabIndex={-1} onLoadedData={()=>{if(!generation.current)void generate();}} onError={()=>setFrameError(true)}/>}
    <Group justify="space-between" align="center" gap="xs">
      {hasClip&&clipError&&<Button size="xs" variant="default" onClick={()=>setRetry(x=>x+1)}>Retry video</Button>}
      {hasClip&&clipUrl&&!clipError&&<Button variant="subtle" color="gray" size="compact-sm" onClick={()=>{if(!showStill){video.current?.pause();setCandidate(undefined);}else{updateFrame();}setShowStill(v=>!v);}}>{showStill?'Back to recording':'Original photograph'}</Button>}
      {!useClip&&!candidate&&<Checkbox size="sm" label="Detection box" checked={box} disabled={!item.event_id||!!item.photo_version} onChange={e=>setBox(e.currentTarget.checked)}/>}
      {useClip&&<Tooltip label="Download video"><ActionIcon variant="subtle" color="gray" aria-label="Download video" disabled={!ready||mediaBusy} onClick={()=>void exportCurrent(false,true)}><IconDownload size={19}/></ActionIcon></Tooltip>}
      <MediaToolbar hearted={!!saved} onHeart={()=>void toggleHeart()} onDownload={()=>void exportCurrent(false)} onShare={()=>void exportCurrent(true)} onFullscreen={()=>void fullscreen()} fullscreenDisabled={useClip?!ready:photoError} busy={mediaBusy} disabled={useClip?playing||seekingFrame||!candidate:photoError} allowShare={allowShare}/>
    </Group>
    {hasClip&&<Stack gap={6} className="observation-filmstrip">
      <Group justify="space-between" gap="xs" wrap="nowrap">
        <Text fw={500} size="sm">Photographs</Text>
        {clipDuration>0&&<Text size="xs" c="dimmed" className="filmstrip-time">{formatOffset(playhead)} / {formatOffset(clipDuration)}</Text>}
      </Group>
      {!clipError?<div className="candidate-strip">
        {candidates.map((frame,i)=><button key={i} disabled={!frame||!ready} className={'candidate-frame '+(frame&&Math.abs(playhead-frame.offset)<.1?'selected':'')} aria-label={frame?'Select frame '+formatOffset(frame.offset):'Frame '+(i+1)+(generating||!ready?' loading':' unavailable')} onClick={()=>{if(frame)selectTime(frame.offset);}}>
          {frame?<img src={'data:image/jpeg;base64,'+frame.thumbnail} alt="Clip frame"/>:<Skeleton className="candidate-placeholder" animate={generating||!ready}/>}
          <Text size="xs" c="dimmed" ta="center">{clipDuration>0?formatOffset(filmstripOffsets(clipDuration)[i]):'–:––'}</Text>
        </button>)}
      </div>:<Text size="xs" c="dimmed">Recording unavailable or exceeds the 128 MiB local playback limit. Download the original video to view it.</Text>}
      {frameError&&<Group justify="space-between"><Text size="xs" c="dimmed">Some previews could not load.</Text><Button size="compact-xs" variant="subtle" onClick={()=>void generate()}>Retry previews</Button></Group>}
      {useClip&&!playing&&candidate&&<Group justify="end"><Button size="xs" variant="default" loading={busy} onClick={()=>void savePhoto()}>Set as observation photo</Button></Group>}
      {clipError&&<Button size="xs" variant="default" onClick={()=>void exportCurrent(false,true)}>Download original video</Button>}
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

export function ObservationDialog({item,onClose,onChanged,onUnauthorized,allowShare=true}:{
  item:Observation|undefined;onClose:()=>void;onChanged:(item:Observation)=>void;onUnauthorized:()=>void;allowShare?:boolean;
}){
  return <Modal opened={!!item} onClose={onClose} withCloseButton={false} title="Observation" classNames={{header:'observation-dialog-header',content:'observation-dialog-content'}} size="min(860px, 96vw)" radius="md" centered padding="lg" styles={{body:{padding:"var(--mantine-spacing-lg)"}}} transitionProps={{duration:100}}>
    {item&&<ObservationContent key={item.id} item={item} onClose={onClose} onChanged={onChanged} onUnauthorized={onUnauthorized} allowShare={allowShare}/>}
  </Modal>;
}

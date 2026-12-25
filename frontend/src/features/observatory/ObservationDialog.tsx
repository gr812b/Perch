import { useEffect, useRef, useState } from 'react';
import type { SyntheticEvent } from 'react';
import { ActionIcon, Alert, Autocomplete, Button, Checkbox, Collapse, Group, Menu, Modal, Stack, Text, Textarea, TextInput, Title, Tooltip } from '@mantine/core';
import { IconCheck, IconPencil, IconPhoto, IconStar, IconX, IconDownload, IconHeart, IconDots, IconShare2, IconVideoOff } from '@tabler/icons-react';
import { FrameTimeline } from './FrameTimeline';
import { PlayerControls } from './PlayerControls';
import { mediaFailure, useRecordingSource, type RecordingFailure } from './useRecordingSource';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
import { MediaToolbar, expandMedia, exportPhoto, mediaFilename, readMedia } from './MediaToolbar';
import { durationLabel, observationDate, observationTitle, type Observation } from './ObservationMedia';

type Edit = components['schemas']['Edit'];
type Candidate = {offset:number; jpeg:string; thumbnail:string; full:string};
type GalleryPhoto=components['schemas']['GalleryPhoto'];
const mutation={'X-Perch-Request':'1'};
const LOCAL_BIRDS=['American Crow','American Goldfinch','American Robin','American Tree Sparrow','Black-capped Chickadee','Blue Jay','Brown Creeper','Canada Goose','Cedar Waxwing','Common Grackle','Dark-eyed Junco','Downy Woodpecker','European Starling','Evening Grosbeak','Hairy Woodpecker','House Finch','House Sparrow','Mourning Dove','Northern Cardinal','Northern Flicker','Pileated Woodpecker','Pine Siskin','Purple Finch','Red-breasted Nuthatch','Red-winged Blackbird','Rock Pigeon','Sharp-shinned Hawk','Song Sparrow','White-breasted Nuthatch','White-throated Sparrow','Yellow-bellied Sapsucker'];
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
function ObservationContent({item,onChanged,onClose,onUnauthorized,allowShare,onGalleryChanged,readOnly,canChooseCover}:{
  readOnly:boolean;canChooseCover:boolean;
  item:Observation;onChanged:(item:Observation)=>void;onClose:()=>void;onUnauthorized:()=>void;allowShare:boolean;onGalleryChanged:()=>void;
}){
  const [retry,setRetry]=useState(0);
  const [quality,setQuality]=useState<'original'|'hd'|'sd'>('original');
  const [originalHeight,setOriginalHeight]=useState(0);
  const resumeAt=useRef<{time:number;playing:boolean}|null>(null);
  const [title,setTitle]=useState(item.title??'');
  const [editing,setEditing]=useState(false);
  const [note,setNote]=useState(item.note);
  const [species,setSpecies]=useState(item.species??'');
  const [knownSpecies,setKnownSpecies]=useState<string[]>([]);
  useEffect(()=>{if(readOnly)return;let active=true;void Promise.resolve(api.GET('/api/counts')).then(r=>{if(active&&r?.data)setKnownSpecies(r.data.flatMap(v=>v.species?[v.species]:[]));}).catch(()=>{});return()=>{active=false;};},[readOnly]);
  const [advanced,setAdvanced]=useState(false);
  const [box,setBox]=useState(false);
  const [photoError,setPhotoError]=useState(false);
  const [photoReady,setPhotoReady]=useState(false);
  const [clipError,setClipError]=useState<RecordingFailure|null>(null);
  const [photoRetry,setPhotoRetry]=useState(0);
  const [ready,setReady]=useState(false);
  const [buffering,setBuffering]=useState(true);
  const [playhead,setPlayhead]=useState(0);
  const [duration,setDuration]=useState(0);
  const [cadence,setCadence]=useState(0);
  const [showStill,setShowStill]=useState(false);
  const [coverEdit,setCoverEdit]=useState(false);
  const [busy,setBusy]=useState(false);
  const [gallery,setGallery]=useState<GalleryPhoto[]>([]);
  const [mediaBusy,setMediaBusy]=useState(false);
  const [feedback,setFeedback]=useState('');
  const [expanded,setExpanded]=useState(false);
  const stage=useRef<HTMLDivElement>(null);
  const [error,setError]=useState('');
  const video=useRef<HTMLVideoElement>(null);
  const mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  const base='/api/journal/'+item.id;
  const hasClip=item.has_clip||item.preserved_clip;
  const playbackPreserved=useRef(item.preserved_clip).current;
  const useClip=hasClip&&!clipError&&!showStill;
  const hasStill=Boolean(item.photo_version||item.preserved_frame||item.has_frame);
  const canShowStill=box?Boolean(item.event_id&&item.has_frame):hasStill;
  const stillSource=box?'snapshot':item.photo_version?'chosen':item.preserved_frame?'original':'snapshot';
  const stillKey=stillSource==='chosen'?'chosen:'+item.photo_version:stillSource;
  const frameSource=playbackPreserved?'clip':'vod';
  const sourceKey=useClip?frameSource+':'+Math.round(playhead*1000):stillKey;
  const savedFrames=gallery.filter(p=>p.source_key.startsWith(frameSource+':')&&p.clip_offset!=null).map(p=>({id:p.id,offset:p.clip_offset!}));
  const saved=gallery.find(p=>p.source_key===sourceKey||(useClip&&p.source_key.startsWith(frameSource+':')&&p.clip_offset!=null&&Math.abs(p.clip_offset-playhead)<(cadence||1/30)*.4));
  const photoSrc=box?base+'/snapshot?height=1080&bbox=true'
    :item.photo_version?base+'/photo?v='+item.photo_version
    :item.preserved_frame?base+'/frame':base+'/snapshot?height=1080&bbox=false';
  const poster=item.photo_version?base+'/photo?v='+item.photo_version
    :item.preserved_frame?base+'/frame':base+'/snapshot?height=1080&bbox=false';
  const cleanSrc=stillSource==='chosen'?base+'/photo?v='+item.photo_version
    :stillSource==='original'?base+'/frame':base+'/snapshot?native=true&bbox=false';
  const photoDisabled=useClip?!ready||buffering||quality!=='original':!canShowStill||photoError||!photoReady;
  useEffect(()=>{setPhotoError(false);setPhotoReady(false);},[photoSrc]);
  useEffect(()=>{
    if(useClip||!canShowStill||photoError||photoReady)return;
    const timer=window.setTimeout(()=>setPhotoError(true),30000);
    return()=>window.clearTimeout(timer);
  },[useClip,canShowStill,photoError,photoReady,photoSrc,photoRetry]);
  useEffect(()=>{
    if(readOnly)return;
    let active=true;
    void Promise.resolve(api.GET('/api/gallery',{params:{query:{observation_id:item.id,limit:100}}})).then(r=>{if(active&&r?.data)setGallery(r.data.items);}).catch(()=>{});
    return()=>{active=false;};
  },[item.id,readOnly]);
  function failRecording(failure:RecordingFailure){
    setClipError(previous=>previous??failure);setReady(false);setBuffering(false);setCoverEdit(false);setExpanded(false);
    if(document.fullscreenElement===stage.current&&stage.current)void document.exitFullscreen?.().catch(()=>{});
  }
  useRecordingSource(video,base,hasClip&&!clipError,playbackPreserved,retry,failRecording,onUnauthorized,quality);
  useEffect(()=>{
    if(!useClip||!buffering)return;
    // Browsers can stall indefinitely without an error event. Give an initial
    // quality transcode extra time; ordinary playback shouldn't spin forever.
    const timer=window.setTimeout(()=>failRecording('timeout'),quality!=='original'&&!ready?90000:30000);
    return()=>window.clearTimeout(timer);
  },[useClip,buffering,quality,ready,retry]);
  const failureMessage=clipError==='missing'?'The recording or part of it is missing or has expired.'
    :clipError==='network'?'The recording could not be retrieved. The recorder or connection may be temporarily unavailable.'
    :clipError==='decode'?'This video could not be decoded by your browser. The recording may be damaged or use an unsupported format.'
    :clipError==='unsupported'?'Your browser could not open this video. The recording may be unavailable, damaged, or use an unsupported format.'
    :clipError==='timeout'?'The recording stopped responding. Try again when the connection is stable.'
    :'The recording could not be played. Try again.';

  function changeQuality(next:string|null){
    if(next!=='original'&&next!=='hd'&&next!=='sd')return;
    if(next===quality)return;
    const v=video.current;
    if(v)resumeAt.current={time:v.currentTime,playing:!v.paused};
    setReady(false);setBuffering(true);setClipError(null);setCoverEdit(false);setShowStill(false);setBox(false);setQuality(next);
  }

  function currentFrame(){
    const v=video.current;
    if(quality!=='original'||!v||v.seeking||v.readyState<2)throw Error('Switch to original quality to capture a frame');
    v.pause();
    const frame=capture(v);
    setPlayhead(frame.offset);
    return frame;
  }
  async function toggleHeart(){
    if(mediaBusy||photoDisabled)return;
    setMediaBusy(true);setError('');setFeedback('');
    try{
      const frame=useClip?currentFrame():undefined;
      const key=frame?frameSource+':'+Math.round(frame.offset*1000):stillKey;
      const existing=gallery.find(p=>p.source_key===key||(frame&&p.source_key.startsWith(frameSource+':')&&p.clip_offset!=null&&Math.abs(p.clip_offset-frame.offset)<(cadence||1/30)*.4));
      if(existing){
        const r=await api.DELETE('/api/gallery/{pid}',{params:{path:{pid:existing.id}},headers:mutation});
        if(r.response.status===401){onUnauthorized();return;}
        if(!r.response.ok)throw Error();
        setGallery(old=>old.filter(p=>p.id!==existing.id));setFeedback('Removed from Gallery');onGalleryChanged();
      }else{
        let thumbnail=frame?.thumbnail;
        if(!thumbnail){
          const image=new Image();image.src=cleanSrc;await image.decode();
          const canvas=document.createElement('canvas');
          const scale=Math.min(1,320/Math.max(image.naturalWidth,image.naturalHeight));
          canvas.width=Math.max(1,Math.round(image.naturalWidth*scale));canvas.height=Math.max(1,Math.round(image.naturalHeight*scale));
          const ctx=canvas.getContext('2d');if(!ctx)throw Error();ctx.drawImage(image,0,0,canvas.width,canvas.height);
          thumbnail=canvas.toDataURL('image/jpeg',.75).split(',')[1];
        }
        const r=await api.POST('/api/journal/{oid}/gallery',{params:{path:{oid:item.id}},headers:mutation,body:{source:frame?frameSource:stillSource,clip_offset:frame?.offset,jpeg:frame?.full,thumbnail,version:!frame&&stillSource==='chosen'?item.photo_version:undefined}});
        if(r.response.status===401){onUnauthorized();return;}
        if(!r.data)throw Error();setGallery(old=>[r.data!,...old.filter(p=>p.id!==r.data!.id)]);
        setFeedback('Photo saved to Gallery');onGalleryChanged();
      }
    }catch{if(mounted.current)setError('Could not save this photo. Try again when the image has loaded.');}
    finally{if(mounted.current)setMediaBusy(false);}
  }
  async function exportCurrent(share:boolean,asVideo=false){
    if(mediaBusy||(share&&!allowShare)||(!asVideo&&photoDisabled)||(asVideo&&(!hasClip||clipError==='missing')))return;
    setMediaBusy(true);setError('');setFeedback('');
    try{
      if(asVideo&&!share){
        const link=document.createElement('a');link.href=base+'/clip';link.download=mediaFilename(observationTitle(item),item.observed_at,'mp4');document.body.appendChild(link);link.click();link.remove();
      }else{
        const frame=!asVideo&&useClip?currentFrame():undefined;
        const blob=await readMedia(asVideo?base+'/clip':frame?'data:image/jpeg;base64,'+frame.full:saved?'/api/gallery/'+saved.id+'/image':cleanSrc);
        await exportPhoto(blob,observationTitle(item),item.observed_at,share,frame?'frame-'+Math.round(frame.offset*1000):'');
      }
    }catch{if(mounted.current)setError('Media could not be exported.');}
    finally{if(mounted.current)setMediaBusy(false);}
  }
  async function fullscreen(){if(!await expandMedia(stage.current))setExpanded(v=>!v);}
  function retryVideo(){
    resumeAt.current=null;setClipError(null);setShowStill(false);setBox(false);setReady(false);setBuffering(true);setRetry(x=>x+1);
  }
  function toggleStill(){
    video.current?.pause();setCoverEdit(false);setFeedback('');setBox(false);setShowStill(v=>!v);
  }

  async function action(kind:'edit'|'frame'|'clip'|'photo',changes?:Partial<Edit>,frame?:Candidate){
    if(busy)return false;
    setBusy(true);setError('');
    try{
      const path={oid:item.id};
      const result=kind==='edit'?await api.PATCH('/api/journal/{oid}',{params:{path},headers:mutation,body:{reset_species:false,...changes}})
        :kind==='photo'&&frame?await api.POST('/api/journal/{oid}/photo',{params:{path},headers:mutation,body:{clip_offset:frame.offset,source:frameSource,jpeg:frame.jpeg,thumbnail:frame.thumbnail}})
        :kind==='frame'?await api.POST('/api/journal/{oid}/preserve-frame',{params:{path},headers:mutation})
        :await api.POST('/api/journal/{oid}/preserve-clip',{params:{path},headers:mutation});
      if(result.response.status===401){onUnauthorized();return false;}
      if(!result.data)throw new Error();
      onChanged(result.data);
      return true;
    }catch{if(mounted.current)setError('Could not save. The recording may be unavailable or storage full.');return false;}
    finally{if(mounted.current)setBusy(false);}
  }
  async function saveCover(){
    try{
      const frame=currentFrame();
      if(await action('photo',undefined,frame)){setCoverEdit(false);setBox(false);setFeedback('Cover photo updated');}
    }catch{setError('Wait for the selected frame to load.');}
  }
  function mediaReady(e:SyntheticEvent<HTMLVideoElement>){
    if(Number.isFinite(e.currentTarget.duration))setDuration(e.currentTarget.duration);
    setReady(e.currentTarget.readyState>=2&&!e.currentTarget.seeking);
    setBuffering(e.currentTarget.seeking||e.currentTarget.readyState<2);
    setPlayhead(e.currentTarget.currentTime);
  }
  function seekTo(at:number){
    const v=video.current;if(!v||!Number.isFinite(v.duration))return;
    v.pause();
    if(Math.abs(v.currentTime-at)<.001)return;
    setReady(false);setBuffering(true);setPlayhead(at);
    try{v.currentTime=Math.max(0,Math.min(v.duration-.001,at));}catch{setBuffering(false);setReady(v.readyState>=2);}
  }
  return <Stack gap="sm">
    <Group align="center" wrap="nowrap" gap="sm">
      {!readOnly&&<Tooltip label={item.favorite?'Remove favorite':'Favorite'}><ActionIcon size="xl" variant="subtle" color={item.favorite?'yellow':'gray'} disabled={busy} aria-label={item.favorite?'Remove favorite':'Favorite'} onClick={()=>void action('edit',{favorite:!item.favorite})}><IconStar size={25} fill={item.favorite?'currentColor':'none'} stroke={1.7}/></ActionIcon></Tooltip>}
      <div className="dialog-heading">
        {editing?<form onSubmit={async e=>{e.preventDefault();if(await action('edit',{title:title.trim()||null}))setEditing(false);}}><Group gap={5} wrap="nowrap"><TextInput aria-label="Observation title" value={title} placeholder={item.species??'Unknown bird'} maxLength={160} onChange={e=>setTitle(e.currentTarget.value)} autoFocus style={{flex:1}}/><ActionIcon type="submit" disabled={busy} aria-label="Save title" variant="light"><IconCheck size={18}/></ActionIcon><ActionIcon variant="subtle" color="gray" aria-label="Cancel title edit" onClick={()=>{setTitle(item.title??'');setEditing(false);}}><IconX size={17}/></ActionIcon></Group></form>
        :<Group gap={6} wrap="nowrap"><Title order={2} size="h3" style={{overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap",minWidth:0}}>{observationTitle(item)}</Title>{!readOnly&&<Tooltip label="Edit title"><ActionIcon variant="subtle" color="gray" aria-label="Edit title" onClick={()=>setEditing(true)}><IconPencil size={17}/></ActionIcon></Tooltip>}</Group>}
        <Text size="xs" c="dimmed">{observationDate(item.observed_at)}{durationLabel(item)!=='—'?' · '+durationLabel(item):''}{item.title?' · '+(item.species??'Unknown bird'):''}</Text>
      </div>
      <ActionIcon variant="subtle" color="gray" size="lg" aria-label="Close observation" onClick={onClose}><IconX size={21}/></ActionIcon>
    </Group>
    {error&&<Alert color="red">{error}</Alert>}
    {!hasClip&&<Alert color="gray" variant="light" icon={<IconVideoOff size={19}/>} title="No linked video" role="status"><Text size="sm">This observation is saved, but there is no playable event recording linked to it. {hasStill?'You can still view the photo if available.':'Its details are still available below.'}</Text></Alert>}
    {clipError&&<Alert color="yellow" variant="light" icon={<IconVideoOff size={19}/>} title={quality==='original'?'Recording unavailable':'Quality copy unavailable'} role="status">
      <Stack gap="xs"><Text size="sm">{failureMessage} {hasStill?'Any available photo can still be viewed.':'The observation is still saved.'}</Text>
      <Group gap="xs"><Button size="xs" variant="default" onClick={retryVideo}>Retry video</Button>
        {quality!=='original'?<Button size="xs" variant="light" onClick={()=>changeQuality('original')}>Switch to original quality</Button>:
          (clipError==='decode'||clipError==='unsupported')&&item.end!=null&&<Button size="xs" variant="light" onClick={()=>changeQuality('hd')}>Try HD quality</Button>}</Group></Stack>
    </Alert>}
    <div ref={stage} className={"observation-media-stage"+(expanded?" media-expanded":"")}>
      {expanded&&<ActionIcon className="media-expanded-close" aria-label="Exit fullscreen" onClick={()=>setExpanded(false)}><IconX size={22}/></ActionIcon>}
      {!useClip&&(!canShowStill||photoError?<div className="dialog-photo-unavailable" role="status"><IconPhoto size={30}/><Text size="sm" c="dimmed">{photoError?'Photo could not be loaded':'No photo available'}</Text>{photoError&&<Button size="xs" variant="default" onClick={()=>{setPhotoError(false);setPhotoReady(false);setPhotoRetry(n=>n+1);}}>Retry photo</Button>}{box&&hasStill&&<Button size="xs" variant="default" onClick={()=>{setBox(false);setShowStill(true);}}>Show unmarked photo</Button>}</div>
        :<img key={photoSrc+':'+photoRetry} className="dialog-photo" src={photoSrc+(photoRetry?'&retry='+photoRetry:'')} alt={box?'Tracked bird with detection box':observationTitle(item)} onLoad={()=>setPhotoReady(true)} onError={()=>{setPhotoReady(false);setPhotoError(true);}}/>)}
      {!useClip&&canShowStill&&!photoError&&!photoReady&&<div className="recording-buffer" role="status"><Text size="xs">Loading photo…</Text></div>}
      {hasClip&&!clipError&&<video className="dialog-video" ref={video} tabIndex={0} data-autofocus={useClip||undefined} playsInline preload="auto" poster={hasStill?poster:undefined} style={useClip?undefined:{display:'none'}} aria-label="Observation video"
        onLoadedMetadata={e=>{const v=e.currentTarget;if(Number.isFinite(v.duration))setDuration(v.duration);if(quality==='original')setOriginalHeight(v.videoHeight);const resume=resumeAt.current;resumeAt.current=null;if(resume){if(Number.isFinite(v.duration))v.currentTime=Math.min(resume.time,Math.max(0,v.duration-.05));if(resume.playing&&useClip)void v.play().catch(()=>{});}}} onDurationChange={e=>{if(Number.isFinite(e.currentTarget.duration))setDuration(e.currentTarget.duration);}} onLoadedData={mediaReady} onCanPlay={mediaReady} onPlaying={mediaReady}
        onPause={mediaReady}
        onSeeking={()=>{setReady(false);setBuffering(true);}}
        onSeeked={mediaReady}
        onWaiting={()=>setBuffering(true)}
        onTimeUpdate={e=>setPlayhead(e.currentTarget.currentTime)}
        onError={e=>failRecording(mediaFailure(e.currentTarget.error))}/>}
      {useClip&&buffering&&<div className="recording-buffer" role="status"><Text size="xs">{ready?'Buffering…':quality==='original'?'Loading recording…':'Preparing '+quality.toUpperCase()+' recording…'}</Text></div>}
      {useClip&&<PlayerControls video={video} quality={quality} qualities={[{value:'original',label:originalHeight?'Original ('+originalHeight+'p)':'Original'},...(item.end!=null&&originalHeight>720?[{value:'hd',label:'HD (720p)'}]:[]),...(item.end!=null&&originalHeight>480?[{value:'sd',label:'SD (480p)'}]:[])]}
        onQuality={changeQuality} onFullscreen={()=>void fullscreen()} position={playhead} duration={duration} ready={ready&&!buffering}
        onStep={direction=>{const v=video.current;if(v&&!v.seeking&&v.readyState>=2)seekTo(Math.max(0,Math.min(duration-.001,v.currentTime+direction*(cadence||1/30))));}}/>}
    </div>
    {useClip&&<FrameTimeline video={video} base={base} preserved={playbackPreserved} duration={duration} position={playhead} ready={ready&&!buffering} saved={savedFrames} cover={item.photo_source===frameSource?item.photo_offset??undefined:undefined} onSeek={seekTo} onCadence={setCadence} onUnauthorized={onUnauthorized}/>}
    {!readOnly&&useClip&&quality!=='original'&&<Text size="xs" c="dimmed">Use original quality to save full-resolution frames.</Text>}
    {!readOnly&&<><Group justify="space-between" align="center" gap="xs" className="observation-actions">
      <Button size="sm" variant={saved?'light':'filled'} color={saved?'pink':'teal'} leftSection={<IconHeart size={17} fill={saved?'currentColor':'none'}/>}
        disabled={photoDisabled} loading={mediaBusy} onClick={()=>void toggleHeart()} className="save-frame-button">{saved?'Saved to Gallery':useClip?'Save frame':'Save photo'}</Button>
      <MediaToolbar onDownload={()=>void exportCurrent(false)} onShare={()=>void exportCurrent(true)} onFullscreen={()=>void fullscreen()} hideFullscreen={useClip} fullscreenDisabled={!canShowStill||photoError||!photoReady} busy={mediaBusy} disabled={photoDisabled} allowShare={allowShare}/>
    </Group>
    <Group justify="space-between" gap="xs" className="photo-save-feedback">
      <Text size="xs" role="status">{feedback||'\u00a0'}</Text>
      <Text size="xs" c="dimmed">{gallery.length} saved {gallery.length===1?'photo':'photos'}</Text>
    </Group>
    {gallery.length>0&&<div className="saved-frame-strip" aria-label="Saved photographs">
      {gallery.map(p=><button type="button" key={p.id} className={'saved-frame-tile'+(saved?.id===p.id?' selected':'')} title={p.clip_offset==null?'Saved photograph':'Saved at '+p.clip_offset.toFixed(2)+'s'} onClick={()=>{if(useClip&&p.clip_offset!=null&&p.source_key.startsWith(frameSource+':'))seekTo(p.clip_offset);else window.open('/api/gallery/'+p.id+'/image','_blank','noopener,noreferrer');}}><img src={'/api/gallery/'+p.id+'/image?thumbnail=true'} alt={p.clip_offset==null?'Saved photograph':'Saved frame at '+p.clip_offset.toFixed(2)+' seconds'}/><IconHeart size={13} fill="currentColor"/></button>)}
    </div>}
    </>}
    {readOnly&&!useClip&&canShowStill&&!photoError&&photoReady&&<Button size="xs" variant="subtle" onClick={()=>void fullscreen()}>Fullscreen photo</Button>}
    <Group gap="xs" className="observation-secondary-actions">
      {!readOnly&&canChooseCover&&useClip&&<Button size="xs" variant="subtle" color="gray" disabled={coverEdit||quality!=='original'} onClick={()=>{video.current?.pause();setCoverEdit(true);setFeedback('');}}>Change cover</Button>}
      {hasClip&&!clipError&&<Button size="xs" variant="subtle" color="gray" onClick={toggleStill}>{showStill?'Back to video':'Original photo'}</Button>}
      {!readOnly&&hasClip&&clipError!=='missing'&&<Menu position="bottom-end" withinPortal={false}><Menu.Target><ActionIcon variant="subtle" color="gray" aria-label="Video options" ml="auto"><IconDots size={19}/></ActionIcon></Menu.Target><Menu.Dropdown>
        <Menu.Item leftSection={<IconDownload size={16}/>} onClick={()=>void exportCurrent(false,true)}>Download video</Menu.Item>
        {allowShare&&<Menu.Item leftSection={<IconShare2 size={16}/>} disabled={mediaBusy} onClick={()=>void exportCurrent(true,true)}>Share video</Menu.Item>}
      </Menu.Dropdown></Menu>}
      <Checkbox size="sm" label="Detection box" checked={box} disabled={!item.event_id||!item.has_frame} onChange={e=>{
        const checked=e.currentTarget.checked;video.current?.pause();setCoverEdit(false);setBox(checked);
        setShowStill(checked);
      }}/>
    </Group>
    {coverEdit&&useClip&&<Group className="cover-edit-panel" justify="space-between" gap="sm">
      <Text size="sm" fw={500}>Seek to the frame you want as the cover.</Text>
      <Group gap="xs"><Button size="xs" variant="default" onClick={()=>setCoverEdit(false)}>Cancel</Button><Button size="xs" disabled={photoDisabled} loading={busy} onClick={()=>void saveCover()}>Save cover</Button></Group>
    </Group>}
    {!readOnly&&<><Stack gap="xs" className="cover-edit-panel">
      <Group justify="space-between"><Text fw={500} size="sm">Species identification</Text><Text c="dimmed" size="xs">{item.review_status==='not_a_bird'?'Not a bird':item.review_status==='needs_review'?'Needs review':item.review_status==='confirmed'?'Confirmed':item.review_status==='corrected'?'Corrected':'Not reviewed'}</Text></Group>
      <Autocomplete label="Choose species" placeholder="Search birds or enter a name" value={species} maxLength={160}
        data={[...new Set([...(item.provider_species?[item.provider_species]:[]),...knownSpecies,...LOCAL_BIRDS])].sort()}
        limit={8} onChange={setSpecies}/>
      <Group gap="xs">
        {item.provider_species&&<Button variant="light" size="xs" disabled={busy} onClick={async()=>{if(await action('edit',{species:item.provider_species,review_status:'confirmed'}))setSpecies(item.provider_species??'');}}>Confirm {item.provider_species}</Button>}
        <Button variant="filled" size="xs" disabled={busy||!species.trim()} onClick={()=>void action('edit',{species:species.trim(),review_status:'corrected'})}>Save identification</Button>
        <Button variant="default" size="xs" disabled={busy} onClick={async()=>{if(await action('edit',{species:null,review_status:'needs_review'}))setSpecies('');}}>I don't know / needs review</Button>
        <Button variant="subtle" color="gray" size="xs" disabled={busy} onClick={async()=>{if(await action('edit',{species:null,review_status:'not_a_bird'}))setSpecies('');}}>Not a bird</Button>
        {item.corrected&&<Button variant="subtle" size="xs" disabled={busy} onClick={async()=>{if(await action('edit',{reset_species:true}))setSpecies(item.provider_species??'');}}>Use provider result</Button>}
      </Group>
      {item.review_status&&item.review_status!=='unreviewed'&&<Text size="xs" c="dimmed">{item.preserved_frame?'Original frame kept with review':'Review saved; original frame not archived'}</Text>}
    </Stack><Textarea label="Notes" placeholder="Add a note..." value={note} maxLength={4000} onChange={e=>setNote(e.currentTarget.value)} autosize minRows={2}/>
    {note!==item.note&&<Group justify="end"><Button size="xs" loading={busy} onClick={()=>void action('edit',{note})}>Save note</Button></Group>}
    <Button size="compact-sm" variant="subtle" color="gray" onClick={()=>setAdvanced(v=>!v)} style={{alignSelf:'flex-start'}}>{advanced?'Hide detection details':'Detection details'}</Button>
    <Collapse in={advanced}><Stack gap="xs">
      <Group gap="xs">
        <Button size="xs" variant="default" disabled={busy||item.preserved_frame} onClick={()=>void action('frame')}>{item.preserved_frame?'Original photo saved':item.has_frame?'Keep original photo':'Try keeping recording frame'}</Button>
        <Button size="xs" variant="default" disabled={busy||item.preserved_clip||item.end==null||!item.has_clip||clipError==='missing'} onClick={()=>void action('clip')}>{item.preserved_clip?'Video saved':'Keep video'}</Button>
      </Group>
      <Text size="xs" c="dimmed">Provider: {item.provider_species??'Unknown'} · {item.model??'Unreported model'}</Text>
      <Text size="xs" c="dimmed">Species score: {item.species_score==null?'—':Math.round(item.species_score*100)+'%'} · Detection: {item.detection_score==null?'—':Math.round(item.detection_score*100)+'%'}</Text>

      <a href={base+'/frame'} target="_blank" rel="noreferrer">{item.has_frame||item.preserved_frame?'Original recording frame':'Try original recording frame'}</a>
      {['confirmed','corrected','not_a_bird'].includes(item.review_status??'')&&<Button size="xs" variant="default" onClick={async()=>{
        try{const r=await fetch(base+'/review-export');if(!r.ok)throw Error();const url=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=url;a.download='perch-review-'+item.id+'.zip';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
        catch{setError('Matching detection snapshot was not archived; training example unavailable.');}
      }}>Export reviewed example</Button>}
    </Stack></Collapse></>}
  </Stack>;
}

export function ObservationDialog({item,onClose,onChanged,onUnauthorized,allowShare=true,onGalleryChanged=()=>{},readOnly=false,canChooseCover=true}:{
  readOnly?:boolean;canChooseCover?:boolean;
  item:Observation|undefined;onClose:()=>void;onChanged:(item:Observation)=>void;onUnauthorized:()=>void;allowShare?:boolean;onGalleryChanged?:()=>void;
}){
  return <Modal opened={!!item} onClose={onClose} withCloseButton={false} title="Observation" classNames={{header:'observation-dialog-header',content:'observation-dialog-content'}} size="min(860px, 96vw)" radius="md" centered padding="lg" styles={{body:{padding:"var(--mantine-spacing-lg)"}}} transitionProps={{duration:100}}>
    {item&&<ObservationContent readOnly={readOnly} canChooseCover={canChooseCover} key={item.id} item={item} onClose={onClose} onChanged={onChanged} onUnauthorized={onUnauthorized} allowShare={allowShare} onGalleryChanged={onGalleryChanged}/>}
  </Modal>;
}

import { useEffect, useMemo, useRef, useState } from 'react';
import { ActionIcon, Alert, Button, Checkbox, Group, Loader, Modal, Select, Stack, Text, Title } from '@mantine/core';
import { IconDownload, IconHeart, IconShare2, IconX, IconChevronLeft, IconChevronRight } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
import { MediaToolbar, downloadBlob, expandMedia, exportPhoto, readMedia } from './MediaToolbar';

type Photo=components['schemas']['GalleryPhoto'];
const mutation={'X-Perch-Request':'1'};
const title=(p:Photo)=>p.title||p.species||'Unknown bird';
const image=(p:Photo,thumb=false)=>'/api/gallery/'+p.id+'/image'+(thumb?'?thumbnail=true':'');
export function GalleryPage({onOpen,onUnauthorized,allowShare=true,revision=0}:{onOpen:(id:number)=>void;onUnauthorized:()=>void;allowShare?:boolean;revision?:number}){
  const [rows,setRows]=useState<Photo[]>([]);
  const [species,setSpecies]=useState('all');
  const [options,setOptions]=useState<string[]>([]);
  const [cursor,setCursor]=useState<number|null>(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  const [selecting,setSelecting]=useState(false);
  const [selected,setSelected]=useState<number[]>([]);
  const [view,setView]=useState<Photo>();
  const [busy,setBusy]=useState(false);
  const [expanded,setExpanded]=useState(false);
  const [loadedId,setLoadedId]=useState<number>();
  const [failedId,setFailedId]=useState<number>();
  const fullLoaded=!!view&&loadedId===view.id;
  const fullError=!!view&&failedId===view.id;
  const touchStart=useRef<number|null>(null);
  const photoRef=useRef<HTMLDivElement>(null);
  const token=useRef(0);
  async function load(before?:number){
    const t=++token.current;setLoading(true);setError('');
    try{
      const r=await api.GET('/api/gallery',{params:{query:{limit:48,before,species:species==='all'?undefined:species}}});
      if(t!==token.current)return;
      if(r.response.status===401){onUnauthorized();return;}
      if(!r.data)throw Error();
      const data=r.data;
      setRows(old=>before?[...old,...data.items.filter(p=>!old.some(x=>x.id===p.id))]:data.items);
      setCursor(data.next_before??null);
      if(species==='all')setOptions(old=>[...new Set([...old,...data.items.flatMap(p=>p.species?[p.species]:[])])].sort());
      return data.items;
    }catch{if(t===token.current)setError('Gallery could not be loaded.');return [];}
    finally{if(t===token.current)setLoading(false);}
  }
  useEffect(()=>{setRows([]);setSelected([]);setCursor(null);void load();return()=>{token.current++;};},[species,revision]);
  useEffect(()=>{
    let active=true;
    void api.GET('/api/counts').then(r=>{if(active&&r.data)setOptions(r.data.flatMap(p=>p.species?[p.species]:[]).sort());}).catch(()=>{});
    return()=>{active=false;};
  },[]);
  function toggle(id:number){setSelected(old=>old.includes(id)?old.filter(x=>x!==id):old.length<20?[...old,id]:old);}
  async function remove(p:Photo){
    if(busy)return;setBusy(true);setError('');
    try{
      const r=await api.DELETE('/api/gallery/{pid}',{params:{path:{pid:p.id}},headers:mutation});
      if(r.response.status===401){onUnauthorized();return;}if(!r.response.ok)throw Error();
      setRows(old=>old.filter(x=>x.id!==p.id));setSelected(old=>old.filter(id=>id!==p.id));setView(ordered[viewIndex+1]??ordered[viewIndex-1]);
    }catch{setError('Could not remove photograph.');}finally{setBusy(false);}
  }
  async function exportOne(p:Photo,share:boolean){
    setBusy(true);setError('');
    try{await exportPhoto(await readMedia(image(p)),title(p),p.observed_at,share,String(p.id));}
    catch{setError('Could not export photograph.');}finally{setBusy(false);}
  }
  async function exportSelection(share:boolean){
    if(!selected.length||busy||(share&&!allowShare))return;setBusy(true);setError('');
    try{
      if(share&&navigator.share&&navigator.canShare&&rows.filter(p=>selected.includes(p.id)).reduce((n,p)=>n+p.bytes,0)<=64*1024*1024){
        const files=await Promise.all(rows.filter(p=>selected.includes(p.id)).map(async p=>{
          const blob=await readMedia(image(p));return new File([blob],'Perch-'+p.id+(blob.type==='image/png'?'.png':'.jpg'),{type:blob.type});
        }));
        if(navigator.canShare({files})){
          try{await navigator.share({files});return;}catch(e){if(e instanceof DOMException&&e.name==='AbortError')return;}
        }
      }
      const response=await fetch('/api/gallery/export',{method:'POST',headers:{...mutation,'Content-Type':'application/json'},body:JSON.stringify({ids:selected})});
      if(response.status===401){onUnauthorized();return;}
      if(!response.ok)throw Error();
      downloadBlob(await response.blob(),'Perch-photos.zip');
    }catch{setError('Could not export selection. Try selecting fewer photographs.');}finally{setBusy(false);}
  }
  const groups=useMemo(()=>{
    const result=new Map<string,Photo[]>();
    for(const p of rows){
      const day=new Date(p.observed_at*1000).toLocaleDateString(undefined,{month:'long',year:'numeric'});
      if(!result.has(day))result.set(day,[]);result.get(day)!.push(p);
    }
    return result;
  },[rows]);
  const ordered=useMemo(()=>Array.from(groups.values()).flat(),[groups]);
  const viewIndex=view?ordered.findIndex(p=>p.id===view.id):-1;
  const previous=viewIndex>0;
  const next=viewIndex>=0&&(viewIndex<ordered.length-1||cursor!=null);
  useEffect(()=>{setError('');},[view?.id]);
  function closeView(){
    setView(undefined);setExpanded(false);setLoadedId(undefined);setFailedId(undefined);
  }
  async function navigate(direction:number){
    if(busy||viewIndex<0)return;
    const target=ordered[viewIndex+direction];
    if(target){setView(target);return;}
    if(direction>0&&cursor!=null&&!loading){
      const more=await load(cursor);
      const first=more?.find(p=>!rows.some(old=>old.id===p.id));
      if(first)setView(current=>current?.id===view?.id?first:current);
    }
  }
  useEffect(()=>{
    if(!view)return;
    function onKey(event:KeyboardEvent){
      if(event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return;
      if(event.key==='ArrowLeft'||event.key==='ArrowRight'){
        event.preventDefault();void navigate(event.key==='ArrowLeft'?-1:1);
      }
    }
    window.addEventListener('keydown',onKey);
    return()=>window.removeEventListener('keydown',onKey);
  },[view?.id,viewIndex,ordered,cursor,loading,busy]);
  return <div className="gallery-page">
    <Group justify="space-between" mb="lg"><Title order={1} size="h2">Gallery</Title><Group gap="xs"><Select size="sm" aria-label="Gallery species" value={species} onChange={v=>setSpecies(v??'all')} data={[{value:'all',label:'All species'},...options.map(value=>({value,label:value}))]}/><Button variant="default" onClick={()=>{setSelecting(v=>!v);setSelected([]);}}>{selecting?'Done':'Select'}</Button></Group></Group>
    {error&&<Alert color="red" mb="md">{error}</Alert>}
    {selecting&&<Group mb="lg" justify="space-between"><Text size="sm" c="dimmed">{selected.length} selected (up to 20)</Text><Group gap="xs"><Button size="xs" variant="default" disabled={!selected.length||busy} leftSection={<IconDownload size={16}/>} onClick={()=>void exportSelection(false)}>Download</Button><Button size="xs" variant="default" disabled={!selected.length||busy||!allowShare} leftSection={<IconShare2 size={16}/>} onClick={()=>void exportSelection(true)}>Share</Button></Group></Group>}
    {Array.from(groups,([month,photos])=><section key={month} className="gallery-month"><Title order={2} size="h5" mb="sm">{month}</Title><div className="gallery-grid">
      {photos.map(p=><div key={p.id} className={'gallery-tile'+(selected.includes(p.id)?' selected':'')}>
        <button className="gallery-photo-button" onClick={()=>selecting?toggle(p.id):setView(p)} aria-label={(selecting?'Select ':'Open ')+title(p)+' '+p.id}>
          <img src={image(p,true)} alt={title(p)} loading="lazy"/>
          <div className="gallery-tile-info"><Text fw={500} size="sm" truncate>{title(p)}</Text><Text size="xs" c="dimmed">{new Date(p.observed_at*1000).toLocaleDateString()}</Text></div>
        </button>
        {selecting?<Checkbox checked={selected.includes(p.id)} onChange={()=>toggle(p.id)} aria-label={'Select photograph '+p.id} className="gallery-tile-select" disabled={!selected.includes(p.id)&&selected.length>=20}/>:<span className="gallery-tile-heart"><IconHeart size={17} fill="currentColor"/></span>}
      </div>)}
    </div></section>)}
    {!loading&&!rows.length&&!error&&<Stack align="center" py={64} gap="sm"><IconHeart size={36} stroke={1.4}/><Title order={2} size="h4">Your favorite photographs</Title><Text c="dimmed" size="sm">Heart a photograph in any observation to keep it here.</Text></Stack>}
    {loading&&<Group justify="center" p="md"><Loader size="sm"/></Group>}
    {cursor!=null&&<Group justify="center"><Button loading={loading} variant="default" onClick={()=>void load(cursor)}>Load more</Button></Group>}
    <Modal opened={!!view} onClose={closeView} fullScreen withCloseButton={false} title="Gallery photograph"
      padding={0} classNames={{content:'gallery-lightbox-content',header:'gallery-lightbox-hidden-header',body:'gallery-lightbox-body'}} transitionProps={{duration:120}}>
      {view&&<div className="gallery-lightbox">
        <header className="gallery-lightbox-header">
          <div className="gallery-lightbox-caption"><Text fw={550} truncate>{title(view)}</Text>
            <Text size="xs" c="dimmed">{new Date(view.observed_at*1000).toLocaleString()}</Text></div>
          <Text size="sm" c="dimmed" className="gallery-lightbox-count">{viewIndex+1} / {ordered.length}{cursor!=null?'+':''}</Text>
          <ActionIcon variant="subtle" color="gray" size="xl" aria-label="Close photograph" onClick={closeView}><IconX size={24}/></ActionIcon>
        </header>
        {error&&<Alert color="red" mx="md">{error}</Alert>}
        <div ref={photoRef} className={'gallery-lightbox-stage'+(expanded?' media-expanded':'')}
          onTouchStart={e=>{touchStart.current=e.touches[0]?.clientX??null;}}
          onTouchEnd={e=>{const start=touchStart.current;touchStart.current=null;const end=e.changedTouches[0]?.clientX;if(start!=null&&end!=null&&Math.abs(end-start)>60)void navigate(end<start?1:-1);}}>
          <img key={view.id+':preview'} src={image(view,true)} alt="" aria-hidden="true" className={'gallery-lightbox-preview'+(fullLoaded?' is-hidden':'')}/>
          <img key={view.id} src={image(view)} alt={title(view)} className={'gallery-lightbox-image'+(fullLoaded?' is-loaded':'')}
            onLoad={()=>setLoadedId(view.id)} onError={()=>setFailedId(view.id)}/>
          {!fullLoaded&&!fullError&&<Loader className="gallery-lightbox-loader" size="sm"/>}
          {fullError&&<Text className="gallery-lightbox-loader" size="xs" c="dimmed">Full-size photo unavailable</Text>}
          <ActionIcon className="gallery-lightbox-arrow previous" variant="filled" color="dark" radius="xl" size={46} aria-label="Previous photograph" disabled={!previous||busy} onClick={()=>void navigate(-1)}><IconChevronLeft size={28}/></ActionIcon>
          <ActionIcon className="gallery-lightbox-arrow next" variant="filled" color="dark" radius="xl" size={46} aria-label="Next photograph" disabled={!next||busy||loading} onClick={()=>void navigate(1)}><IconChevronRight size={28}/></ActionIcon>
          {expanded&&<ActionIcon className="media-expanded-close" aria-label="Exit fullscreen" onClick={()=>setExpanded(false)}><IconX/></ActionIcon>}
        </div>
        <footer className="gallery-lightbox-footer">
          <Button variant="subtle" color="gray" size="sm" onClick={()=>{const id=view.observation_id;closeView();onOpen(id);}}>Open observation</Button>
          <MediaToolbar hearted onHeart={()=>void remove(view)} onDownload={()=>void exportOne(view,false)} onShare={()=>void exportOne(view,true)}
            onFullscreen={()=>void expandMedia(photoRef.current).then(ok=>{if(!ok)setExpanded(v=>!v);})} busy={busy} allowShare={allowShare}/>
        </footer>
      </div>}
    </Modal>
  </div>;
}

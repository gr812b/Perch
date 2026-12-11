import { useEffect, useRef, useState } from 'react';
import { ActionIcon, Alert, Button, Checkbox, Group, Loader, Modal, Select, Stack, Text, Title } from '@mantine/core';
import { IconDownload, IconHeart, IconShare2, IconX } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
import { MediaToolbar, downloadBlob, expandMedia, exportPhoto, readMedia } from './MediaToolbar';

type Photo=components['schemas']['GalleryPhoto'];
const mutation={'X-Perch-Request':'1'};
const title=(p:Photo)=>p.title||p.species||'Unknown bird';
const image=(p:Photo,thumb=false)=>'/api/gallery/'+p.id+'/image'+(thumb?'?thumbnail=true':'');
export function GalleryPage({onOpen,onUnauthorized,allowShare=true}:{onOpen:(id:number)=>void;onUnauthorized:()=>void;allowShare?:boolean}){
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
    }catch{if(t===token.current)setError('Gallery could not be loaded.');}
    finally{if(t===token.current)setLoading(false);}
  }
  useEffect(()=>{setRows([]);setSelected([]);setCursor(null);void load();return()=>{token.current++;};},[species]);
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
      setRows(old=>old.filter(x=>x.id!==p.id));setSelected(old=>old.filter(id=>id!==p.id));setView(undefined);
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
  const groups=new Map<string,Photo[]>();
  for(const p of rows){
    const day=new Date(p.observed_at*1000).toLocaleDateString(undefined,{month:'long',year:'numeric'});
    if(!groups.has(day))groups.set(day,[]);groups.get(day)!.push(p);
  }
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
    <Modal opened={!!view} onClose={()=>{setView(undefined);setExpanded(false);}} title={view?title(view):'Photograph'} size="min(1000px,96vw)" centered radius="md">
      {view&&<Stack gap="sm">{error&&<Alert color="red">{error}</Alert>}<div ref={photoRef} className={'gallery-viewer'+(expanded?' media-expanded':'')}>{expanded&&<ActionIcon className="media-expanded-close" aria-label="Exit fullscreen" onClick={()=>setExpanded(false)}><IconX/></ActionIcon>}<img src={image(view)} alt={title(view)}/></div>
        <Group justify="space-between"><Text size="xs" c="dimmed">{new Date(view.observed_at*1000).toLocaleString()}</Text><MediaToolbar hearted onHeart={()=>void remove(view)} onDownload={()=>void exportOne(view,false)} onShare={()=>void exportOne(view,true)} onFullscreen={()=>void expandMedia(photoRef.current).then(ok=>{if(!ok)setExpanded(v=>!v);})} busy={busy} allowShare={allowShare}/></Group>
        <Button variant="default" onClick={()=>{const id=view.observation_id;setView(undefined);setExpanded(false);onOpen(id);}}>Open observation</Button></Stack>}
    </Modal>
  </div>;
}

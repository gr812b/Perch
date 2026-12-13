import { useEffect, useRef, useState } from 'react';
import { ActionIcon, Alert, Badge, Button, Checkbox, Group, Loader, Modal, Paper, SegmentedControl, Select, Stack, Text, TextInput, Title, Tooltip } from '@mantine/core';
import { IconDownload, IconPlayerPlay, IconRefresh, IconStar, IconChevronRight } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';

type Sound = components['schemas']['Sound'];
type Page = components['schemas']['SoundPage'];
type Edit = components['schemas']['SoundEdit'];
type Order = 'time'|'species'|'confidence';
const mutation = {'X-Perch-Request':'1'};
const stamp = (s:Sound) => new Date(s.observed_at*1000);
const duration = (s:Sound) => s.start!=null&&s.end!=null?Math.max(0,s.end-s.start).toFixed(0)+' sec':'Duration unknown';
const audioUrl = (s:Sound) => '/api/sounds/'+s.id+'/audio';

function SoundPlayer({item,allowShare,onEdit,busy,readOnly}:{item:Sound;allowShare:boolean;onEdit:(edit:Edit)=>void;busy:boolean;readOnly:boolean}){
  const player=useRef<HTMLAudioElement>(null);
  const [failed,setFailed]=useState(false);
  const [imageFailed,setImageFailed]=useState(false);
  const [position,setPosition]=useState(0);
  const [length,setLength]=useState(0);
  const [retry,setRetry]=useState(0);
  const [correction,setCorrection]=useState(item.species);
  const image='/api/sounds/'+item.id+'/spectrogram?r='+retry;
  function seek(fraction:number){
    const a=player.current;
    if(a&&Number.isFinite(a.duration)&&a.duration>0)a.currentTime=Math.max(0,Math.min(a.duration,a.duration*fraction));
  }
  return <Stack gap="md">
    <Group justify="space-between" align="flex-start">
      <div><Title order={3}>{item.species}</Title><Text size="sm" c="dimmed">{stamp(item).toLocaleString()} · {duration(item)}</Text></div>
      <Badge color="gray" variant="light">{Math.round(item.confidence*100)}% confidence</Badge>
    </Group>
    <Paper withBorder p="sm">
      {!imageFailed?<div style={{position:'relative',width:'100%',background:'#151b1a'}}>
        <button type="button" aria-label="Seek through spectrogram" style={{display:'block',padding:0,border:0,width:'100%',cursor:'crosshair',background:'transparent'}} onClick={e=>{const rect=e.currentTarget.getBoundingClientRect();seek((e.clientX-rect.left)/rect.width);}}>
          <img alt="Frequency spectrogram of the recorded sound" src={image} onError={()=>setImageFailed(true)} style={{display:'block',width:'100%',maxHeight:280,objectFit:'fill'}}/>
        </button>
        {length>0&&<div aria-hidden="true" style={{position:'absolute',top:0,bottom:0,left:(position/length*100)+'%',width:2,background:'#f4d38a',pointerEvents:'none'}}/>}
      </div>:<Group justify="space-between"><Text c="dimmed" size="sm">Spectrogram unavailable.</Text><Button variant="subtle" size="xs" onClick={()=>{setImageFailed(false);setRetry(v=>v+1);}}>Retry</Button></Group>}
      <audio key={retry} ref={player} controls autoPlay preload="metadata" aria-label="Sound audio player" src={audioUrl(item)+'?r='+retry} style={{width:'100%',marginTop:12}} onError={()=>setFailed(true)} onLoadedMetadata={e=>setLength(e.currentTarget.duration)} onTimeUpdate={e=>setPosition(e.currentTarget.currentTime)}/>
      {failed&&<Alert color="orange" mt="sm">Audio may have expired or may still be processing. <Button variant="subtle" size="xs" onClick={()=>{setFailed(false);setImageFailed(false);setRetry(v=>v+1);}}>Retry</Button></Alert>}
    </Paper>
    <Group>
      {!readOnly&&<Button color={item.favorite?'yellow':undefined} variant={item.favorite?'light':'default'} loading={busy} leftSection={<IconStar size={18} fill={item.favorite?'currentColor':'none'}/>} onClick={()=>onEdit({favorite:!item.favorite,reset_species:false})}>{item.favorite?'Favorited':'Save to favorites'}</Button>}
      {allowShare&&<Button component="a" href={audioUrl(item)+'?download=true'} download variant="default" leftSection={<IconDownload size={18}/>}>Download</Button>}
      {item.preserved&&<Text size="xs" c="teal">Audio preserved</Text>}
    </Group>
    <Text size="sm" c="dimmed">Original prediction: {item.provider_species} ({item.scientific_name}) · {item.model}</Text>
    {!readOnly&&<Group align="end">
      <TextInput label="Correct identification" value={correction} onChange={e=>setCorrection(e.currentTarget.value)} maxLength={160} style={{flex:1}}/>
      <Button variant="light" disabled={busy||!correction.trim()||correction.trim()===item.species} onClick={()=>onEdit({species:correction.trim(),reset_species:false})}>Save</Button>
      {item.species!==item.provider_species&&<Button variant="subtle" disabled={busy} onClick={()=>{setCorrection(item.provider_species);onEdit({reset_species:true});}}>Reset</Button>}
    </Group>}
  </Stack>;
}

export function SoundsPage({onUnauthorized,allowShare,readOnly=false}:{onUnauthorized:()=>void;allowShare:boolean;readOnly?:boolean}){
  const [rows,setRows]=useState<Sound[]>([]);
  const [page,setPage]=useState<Page>();
  const [options,setOptions]=useState<string[]>([]);
  const [order,setOrder]=useState<Order>('time');
  const [species,setSpecies]=useState('');
  const [date,setDate]=useState('');
  const [confidence,setConfidence]=useState('0');
  const [favorite,setFavorite]=useState(false);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  const [editError,setEditError]=useState('');
  const [busy,setBusy]=useState(false);
  const [selected,setSelected]=useState<Sound>();
  const [refresh,setRefresh]=useState(0);
  const [collapsed,setCollapsed]=useState<Set<string>>(new Set());
  const token=useRef(0);
  async function load(offset=0){
    const t=++token.current;setLoading(true);setError('');
    const start=date?new Date(date+'T00:00:00'):undefined;
    const end=start?new Date(start):undefined;
    if(end)end.setDate(end.getDate()+1);
    try{
      const r=await api.GET('/api/sounds',{params:{query:{limit:40,offset,sort:order,species:species||undefined,favorite,confidence:Number(confidence),start:start?start.getTime()/1000:undefined,end:end?end.getTime()/1000:undefined}}});
      if(t!==token.current)return;
      if(r.response.status===401){onUnauthorized();return;}
      if(!r.data)throw Error();
      const data=r.data;
      setPage(data);setRows(old=>offset?[...old,...data.items.filter(p=>!old.some(x=>x.id===p.id))]:data.items);
    }catch{if(t===token.current)setError('Sounds could not be loaded.');}
    finally{if(t===token.current)setLoading(false);}
  }
  useEffect(()=>{setRows([]);setPage(undefined);setCollapsed(new Set());void load();return()=>{token.current++;};},[order,species,date,confidence,favorite,refresh]);
  useEffect(()=>{
    let active=true;
    void api.GET('/api/sounds/species').then(r=>{if(active&&r.data)setOptions(r.data);}).catch(()=>{});
    return()=>{active=false;};
  },[refresh]);
  async function edit(item:Sound,changes:Edit){
    if(busy)return;setBusy(true);setEditError('');
    try{
      const r=await api.PATCH('/api/sounds/{oid}',{params:{path:{oid:item.id}},headers:mutation,body:changes});
      if(r.response.status===401){onUnauthorized();return;}
      if(!r.data)throw Error(r.response.status===507?'Saved sound storage is full.':'Could not save sound. The audio may have expired.');
      const updated=r.data;
      setSelected(old=>old?.id===updated.id?updated:old);
      setRows(old=>old.map(x=>x.id===updated.id?updated:x).filter(x=>(!favorite||x.favorite)&&(!species||x.species===species)));
      setOptions(old=>[...new Set([...old,updated.species])].sort());
      if(changes.species||changes.reset_species)setRefresh(v=>v+1);
    }catch(e){setEditError(e instanceof Error?e.message:'Could not save sound.');}
    finally{setBusy(false);}
  }
  const groups=new Map<string,Sound[]>();
  for(const item of rows){
    const label=order==='species'?item.species:order==='confidence'?'Highest confidence':stamp(item).toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric',year:'numeric'});
    groups.set(label,[...(groups.get(label)??[]),item]);
  }
  function toggle(label:string){setCollapsed(old=>{const next=new Set(old);if(next.has(label))next.delete(label);else next.add(label);return next;});}
  return <Stack gap="lg">
    <Group justify="space-between"><div><Title order={1} size="h2">Sounds</Title><Text c="dimmed" size="sm">Listen to the backyard, one recording at a time.</Text></div><Tooltip label="Refresh sounds"><ActionIcon size="lg" variant="default" aria-label="Refresh sounds" onClick={()=>setRefresh(x=>x+1)}><IconRefresh size={18}/></ActionIcon></Tooltip></Group>
    <Group align="end" wrap="wrap">
      <SegmentedControl value={order} onChange={v=>setOrder(v as Order)} data={[{label:'Chronological',value:'time'},{label:'Species',value:'species'},{label:'Confidence',value:'confidence'}]}/>
      {!readOnly&&<Checkbox label="Favorites" checked={favorite} onChange={e=>setFavorite(e.currentTarget.checked)} mb={9}/>}
    </Group>
    <Group align="end" wrap="wrap">
      <Select label="Species" searchable clearable placeholder="All species" data={options} value={species||null} onChange={v=>setSpecies(v??'')}/>
      <TextInput type="date" label="Date" value={date} onChange={e=>setDate(e.currentTarget.value)}/>
      {date&&<Button variant="subtle" onClick={()=>setDate('')}>All dates</Button>}
      <Select label="Minimum confidence" value={confidence} onChange={v=>setConfidence(v??'0')} data={[{value:'0',label:'Any'},{value:'0.5',label:'50%'},{value:'0.75',label:'75%'},{value:'0.9',label:'90%'}]}/>
    </Group>
    {page&&!page.configured&&<Alert color="gray">BirdNET-Go is not connected. Previously saved sounds remain available.</Alert>}
    {page?.sync_error&&<Alert color="orange">{page.sync_error}</Alert>}
    {page?.configured&&<Text size="xs" c="dimmed">{page.last_sync?'Last synchronized '+new Date(page.last_sync*1000).toLocaleString():'Waiting for the first acoustic synchronization.'}</Text>}
    {error&&<Alert color="red">{error}</Alert>}
    {editError&&!selected&&<Alert color="red">{editError}</Alert>}
    {[...groups].map(([label,items])=><section key={label}>
      <button className="observation-day-heading" aria-expanded={!collapsed.has(label)} onClick={()=>toggle(label)}><IconChevronRight size={18} style={{transform:collapsed.has(label)?undefined:'rotate(90deg)'}}/><Text fw={550} size="sm" style={{flex:1}}>{label}</Text><Text c="dimmed" size="xs">{items.length} loaded</Text></button>
      {!collapsed.has(label)&&<Stack gap="xs">{items.map(item=><Paper key={item.id} withBorder p="sm" radius="md">
        <Group wrap="nowrap" gap="sm">
          {!readOnly&&<ActionIcon variant="subtle" color={item.favorite?'yellow':'gray'} size="lg" aria-label={item.favorite?'Remove favorite':'Save favorite'} disabled={busy} onClick={()=>void edit(item,{favorite:!item.favorite,reset_species:false})}><IconStar size={20} fill={item.favorite?'currentColor':'none'}/></ActionIcon>}
          <ActionIcon variant="light" size="xl" radius="xl" aria-label={'Listen to '+item.species} onClick={()=>{setEditError('');setSelected(item);}}><IconPlayerPlay size={20}/></ActionIcon>
          <div style={{flex:1,minWidth:0}}><Text fw={550} truncate>{item.species}</Text><Text size="xs" c="dimmed">{order==='time'?stamp(item).toLocaleTimeString():stamp(item).toLocaleString()} · {duration(item)}{item.preserved?' · Saved':''}</Text></div>
          <Text size="sm" c="dimmed">{Math.round(item.confidence*100)}%</Text>
        </Group>
      </Paper>)}</Stack>}
    </section>)}
    {loading&&<Group justify="center"><Loader size="sm"/></Group>}
    {!loading&&!error&&!rows.length&&<Paper withBorder p="xl"><Text c="dimmed">No matching sounds yet.</Text></Paper>}
    {page?.next_offset!=null&&<Button variant="default" loading={loading} onClick={()=>void load(page.next_offset??0)}>Load more sounds</Button>}
    <Modal opened={!!selected} onClose={()=>{setSelected(undefined);setEditError('');}} title="Sound recording" size="lg" centered>
      {editError&&<Alert color="red" mb="sm">{editError}</Alert>}
      {selected&&<SoundPlayer readOnly={readOnly} key={selected.id} item={selected} allowShare={allowShare} busy={busy} onEdit={changes=>void edit(selected,changes)}/>}
    </Modal>
  </Stack>;
}

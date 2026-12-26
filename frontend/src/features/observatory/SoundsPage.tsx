import { useEffect, useRef, useState } from 'react';
import { ActionIcon, Alert, Badge, Button, Checkbox, Group, Loader, Modal, Paper, Select, Stack, Text, TextInput, Title, Tooltip } from '@mantine/core';
import { IconDownload, IconPlayerPlay, IconRefresh, IconStar, IconChevronRight, IconChevronDown } from '@tabler/icons-react';
import { api } from '../../api/client';
import { SoundSummaryPanel } from './SoundSummaryPanel';
import type { components } from '../../api/generated/schema';

type Sound = components['schemas']['Sound'];
type Index = components['schemas']['SoundDays'];
type Day = components['schemas']['SoundDay'];
type Edit = components['schemas']['SoundEdit'];
type Order = 'time'|'species'|'confidence';
const mutation = {'X-Perch-Request':'1'};
const stamp = (s:Sound) => new Date(s.observed_at*1000);
const duration = (s:Sound) => s.start!=null&&s.end!=null?Math.max(0,s.end-s.start).toFixed(0)+' sec':'Duration unknown';
const audioUrl = (s:Sound) => '/api/sounds/'+s.id+'/audio';
const dayLabel=(day:string)=>new Date(day+'T12:00:00').toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric',year:'numeric'});
const dayBounds=(day:string)=>{const start=new Date(day+'T00:00:00');const end=new Date(start);end.setDate(end.getDate()+1);return {start:start.getTime()/1000,end:end.getTime()/1000};};
type Filters={species?:string;favorite:boolean;confidence:number};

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

function SoundDayRows({day,filters,order,onUnauthorized,onSelect,onEdit,busy,readOnly,updated}:{day:Day;filters:Filters;order:Order;onUnauthorized:()=>void;onSelect:(item:Sound)=>void;onEdit:(item:Sound,edit:Edit)=>void;busy:boolean;readOnly:boolean;updated?:Sound}){
  const [rows,setRows]=useState<Sound[]>([]);
  const [cursor,setCursor]=useState<number|null>(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState(false);
  const token=useRef(0);
  async function load(before?:number){
    const t=++token.current;setLoading(true);setError(false);
    try{
      const r=await api.GET('/api/sounds',{params:{query:{...filters,...dayBounds(day.day),limit:40,before,sort:order}}});
      if(t!==token.current)return;
      if(r.response.status===401){onUnauthorized();return;}if(!r.data)throw Error();
      const data=r.data;setRows(old=>before?[...old,...data.items.filter(p=>!old.some(x=>x.id===p.id))]:data.items);setCursor(data.next_before??null);
    }catch{if(t===token.current)setError(true);}
    finally{if(t===token.current)setLoading(false);}
  }
  useEffect(()=>{void load();return()=>{token.current++;};},[]);
  useEffect(()=>{if(updated)setRows(old=>old.map(x=>x.id===updated.id?updated:x));},[updated]);
  return <Stack gap="xs">
    {rows.map(item=><Paper key={item.id} withBorder p="sm" radius="md">
      <Group wrap="nowrap" gap="sm">
        {!readOnly&&<ActionIcon variant="subtle" color={item.favorite?'yellow':'gray'} size="lg" aria-label={item.favorite?'Remove favorite':'Save favorite'} disabled={busy} onClick={()=>onEdit(item,{favorite:!item.favorite,reset_species:false})}><IconStar size={20} fill={item.favorite?'currentColor':'none'}/></ActionIcon>}
        <ActionIcon variant="light" size="xl" radius="xl" aria-label={'Listen to '+item.species} onClick={()=>onSelect(item)}><IconPlayerPlay size={20}/></ActionIcon>
        <div style={{flex:1,minWidth:0}}><Text fw={550} truncate>{item.species}</Text><Text size="xs" c="dimmed">{stamp(item).toLocaleTimeString()} · {duration(item)}{item.preserved?' · Saved':''}</Text></div>
        <Text size="sm" c="dimmed">{Math.round(item.confidence*100)}%</Text>
      </Group>
    </Paper>)}
    {loading&&<Group justify="center" p="sm"><Loader size="sm"/></Group>}
    {error&&<Group justify="center" p="sm"><Text c="dimmed" size="sm">Could not load sounds for this day.</Text><Button size="xs" variant="subtle" onClick={()=>void load(cursor??undefined)}>Retry</Button></Group>}
    {!loading&&!error&&!rows.length&&<Text size="sm" c="dimmed" p="sm">No matching sounds.</Text>}
    {cursor!=null&&!error&&<Group justify="space-between" p="xs"><Text size="xs" c="dimmed">{rows.length.toLocaleString()} of {day.detections.toLocaleString()} loaded</Text><Button size="xs" variant="default" loading={loading} aria-label={'Load more sounds from '+dayLabel(day.day)} onClick={()=>void load(cursor)}>Load more from this day</Button></Group>}
  </Stack>;
}

export function SoundsPage({onUnauthorized,allowShare,readOnly=false}:{onUnauthorized:()=>void;allowShare:boolean;readOnly?:boolean}){
  const [index,setIndex]=useState<Index>();
  const [options,setOptions]=useState<string[]>([]);
  const [order,setOrder]=useState<Order>('time');
  const [species,setSpecies]=useState('');
  const [date,setDate]=useState('');
  const [confidence,setConfidence]=useState(()=>{
    try{const saved=localStorage.getItem('perch.sound-confidence');if(saved&&['0','0.5','0.75','0.9'].includes(saved))return saved;}catch{/* storage unavailable */}
    return '0.75';
  });
  useEffect(()=>{try{localStorage.setItem('perch.sound-confidence',confidence);}catch{/* storage unavailable */}},[confidence]);
  const [favorite,setFavorite]=useState(false);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  const [editError,setEditError]=useState('');
  const [busy,setBusy]=useState(false);
  const [selected,setSelected]=useState<Sound>();
  const [updated,setUpdated]=useState<Sound>();
  const [refresh,setRefresh]=useState(0);
  const [expanded,setExpanded]=useState<Set<string>>(new Set());
  const previousFilter=useRef('');
  const filterKey=JSON.stringify([species,date,confidence,favorite]);
  const filters:Filters={species:species||undefined,favorite,confidence:Number(confidence)};
  useEffect(()=>{
    let active=true;setLoading(true);setError('');
    const changed=previousFilter.current!==filterKey;
    if(changed){setIndex(undefined);setExpanded(new Set());}
    const timezone=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';
    void api.GET('/api/sounds/days',{params:{query:{timezone,...filters,...(date?dayBounds(date):{})}}}).then(r=>{
      if(!active)return;if(r.response.status===401){onUnauthorized();return;}if(!r.data)throw Error();
      const result=r.data;previousFilter.current=filterKey;setIndex(result);
      setExpanded(old=>changed?new Set(result.days.length?[result.days[0].day]:[]):new Set([...old].filter(d=>result.days.some(day=>day.day===d))));
    }).catch(()=>{if(active)setError('Sound dates could not be loaded.');}).finally(()=>{if(active)setLoading(false);});
    return()=>{active=false;};
  },[filterKey,refresh,onUnauthorized]);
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
      const saved=r.data;setSelected(old=>old?.id===saved.id?saved:old);setUpdated(saved);
      setOptions(old=>[...new Set([...old,saved.species])].sort());
      if(changes.species||changes.reset_species||favorite)setRefresh(v=>v+1);
    }catch(e){setEditError(e instanceof Error?e.message:'Could not save sound.');}
    finally{setBusy(false);}
  }
  function toggle(day:string){setExpanded(old=>{const next=new Set(old);if(next.has(day))next.delete(day);else next.add(day);return next;});}
  return <Stack gap="lg" className="sounds-page">
    <Group justify="space-between"><div><Title order={1} size="h2">Sounds</Title><Text c="dimmed" size="sm">Listen to the backyard, one recording at a time.</Text></div><Tooltip label="Refresh sounds"><ActionIcon size="lg" variant="default" aria-label="Refresh sounds" onClick={()=>setRefresh(x=>x+1)}><IconRefresh size={18}/></ActionIcon></Tooltip></Group>
    <SoundSummaryPanel refresh={refresh} onUnauthorized={onUnauthorized} onDay={setDate} onSpecies={setSpecies} date={date} {...filters}/>
    <Group justify="space-between"><Title order={2} size="h4">Sound journal</Title><Text size="sm" c="dimmed">{index?.days.reduce((n,d)=>n+d.detections,0).toLocaleString()??'—'} detections</Text></Group>
    <Group align="end" wrap="wrap">
      <Select label="Sort within each day" value={order} onChange={v=>setOrder((v??'time') as Order)} data={[{label:'Chronological',value:'time'},{label:'Species',value:'species'},{label:'Confidence',value:'confidence'}]} />
      <Select label="Species" searchable clearable placeholder="All species" data={[...new Set([...options,...(species?[species]:[])])]} value={species||null} onChange={v=>setSpecies(v??'')}/>
      <TextInput type="date" label="Date" value={date} onChange={e=>setDate(e.currentTarget.value)}/>
      {date&&<Button variant="subtle" onClick={()=>setDate('')}>All dates</Button>}
      <Select label="Minimum confidence" value={confidence} onChange={v=>setConfidence(v??'0.75')} data={[{value:'0',label:'Any'},{value:'0.5',label:'50%'},{value:'0.75',label:'75%'},{value:'0.9',label:'90%'}]}/>
      {!readOnly&&<Checkbox label="Favorites" checked={favorite} onChange={e=>setFavorite(e.currentTarget.checked)} mb={9}/>}
    </Group>
    {index&&!index.configured&&<Alert color="gray">BirdNET-Go is not connected. Previously saved sounds remain available.</Alert>}
    {index?.sync_error&&<Alert color="orange">{index.sync_error}</Alert>}
    {index?.configured&&<Text size="xs" c="dimmed">{index.last_sync?'Last synchronized '+new Date(index.last_sync*1000).toLocaleString():'Waiting for the first acoustic synchronization.'}</Text>}
    {error&&<Alert color="red">{error} <Button size="compact-sm" variant="subtle" onClick={()=>setRefresh(x=>x+1)}>Retry</Button></Alert>}
    {editError&&!selected&&<Alert color="red">{editError}</Alert>}
    <Group justify="space-between" gap="xs"><Text size="xs" c="dimmed">{index?.days.length??0} days</Text><Button variant="subtle" color="gray" size="compact-sm" disabled={!expanded.size} onClick={()=>setExpanded(new Set())}>Collapse all</Button></Group>
    {index?.days.map(d=><section key={d.day}>
      <button className="observation-day-heading" aria-expanded={expanded.has(d.day)} onClick={()=>toggle(d.day)}>{expanded.has(d.day)?<IconChevronDown size={18}/>:<IconChevronRight size={18}/>}<Text fw={550} size="sm" style={{flex:1}}>{dayLabel(d.day)}</Text><Text c="dimmed" size="xs">{d.detections.toLocaleString()} {d.detections===1?'detection':'detections'}</Text></button>
      {expanded.has(d.day)&&<SoundDayRows key={d.day+':'+filterKey+':'+order+':'+refresh} day={d} filters={filters} order={order} onUnauthorized={onUnauthorized} onSelect={item=>{setEditError('');setSelected(item);}} onEdit={(item,changes)=>void edit(item,changes)} busy={busy} readOnly={readOnly} updated={updated}/>}
    </section>)}
    {loading&&<Group justify="center"><Loader size="sm"/></Group>}
    {!loading&&!error&&!index?.days.length&&<Paper withBorder p="xl"><Text c="dimmed">No matching sounds yet.</Text></Paper>}
    <Modal opened={!!selected} onClose={()=>{setSelected(undefined);setEditError('');}} title="Sound recording" size="lg" centered>
      {editError&&<Alert color="red" mb="sm">{editError}</Alert>}
      {selected&&<SoundPlayer readOnly={readOnly} key={selected.id} item={selected} allowShare={allowShare} busy={busy} onEdit={changes=>void edit(selected,changes)}/>}
    </Modal>
  </Stack>;
}

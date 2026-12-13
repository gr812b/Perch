import { useEffect, useRef, useState } from 'react';
import { ActionIcon, Alert, Button, Checkbox, Group, Loader, Paper, Select, Text, TextInput, Title, Tooltip } from '@mantine/core';
import { IconChevronDown, IconChevronRight, IconRefresh, IconStar, IconVideo } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
import { durationLabel, ObservationThumbnail, observationTitle, type Observation } from './ObservationMedia';

type Count=components['schemas']['Count'];
type Day=components['schemas']['JournalDay'];
type Filters={species?:string;unknown:boolean;favorite:boolean};
const dateLabel=(day:string)=>new Date(day+'T12:00:00').toLocaleDateString(undefined,{weekday:'long',year:'numeric',month:'long',day:'numeric'});

function DayRows({day,filters,onOpen,onUnauthorized}:{day:string;filters:Filters;onOpen:(item:Observation)=>void;onUnauthorized:()=>void}){
  const [items,setItems]=useState<Observation[]>([]);
  const [cursor,setCursor]=useState<number|null>(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState(false);
  const token=useRef(0);
  async function load(before?:number){
    const current=++token.current;
    setLoading(true);setError(false);
    const start=new Date(day+'T00:00:00');const end=new Date(start);end.setDate(end.getDate()+1);
    try{
      const r=await api.GET('/api/journal',{params:{query:{...filters,start:start.getTime()/1000,end:end.getTime()/1000,limit:40,before}}});
      if(current!==token.current)return;
      if(r.response.status===401){onUnauthorized();return;}
      if(!r.data)throw Error();
      const data=r.data;
      setItems(old=>before===undefined?data.items:[...old,...data.items.filter(item=>!old.some(x=>x.id===item.id))]);
      setCursor(data.next_before??null);
    }catch{if(current===token.current)setError(true);}
    finally{if(current===token.current)setLoading(false);}
  }
  useEffect(()=>{void load();return()=>{token.current++;};},[]);
  return <Paper withBorder radius="sm" className="observation-list">
    {items.map(item=><button key={item.id} className="observation-row" onClick={()=>onOpen(item)}>
      <Text size="sm" c="dimmed" className="observation-time">{new Date(item.observed_at*1000).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'})}</Text>
      <ObservationThumbnail key={item.id+':'+item.photo_version+':'+item.preserved_frame} item={item}/>
      <div className="observation-row-name"><Text fw={500} truncate>{observationTitle(item)}</Text>{item.title&&<Text size="xs" c="dimmed" truncate>{item.species??'Unknown bird'}</Text>}</div>
      <Text size="sm" c="dimmed" className="observation-duration">{durationLabel(item)}</Text>
      <span className="observation-row-icon">{(item.has_clip||item.preserved_clip)&&<IconVideo size={16}/>}</span>
      <span className="observation-row-star">{item.favorite&&<IconStar size={17} fill="currentColor"/>}</span>
      <IconChevronRight size={16} className="observation-chevron"/>
    </button>)}
    {loading&&<Group justify="center" p="md"><Loader size="sm"/></Group>}
    {error&&<Group justify="center" p="md"><Text size="sm" c="dimmed">Could not load observations.</Text><Button size="xs" variant="subtle" onClick={()=>void load(cursor??undefined)}>Retry</Button></Group>}
    {!loading&&!error&&!items.length&&<Text p="md" c="dimmed" size="sm">No matching observations.</Text>}
    {cursor!=null&&!error&&<Group justify="center" p="sm"><Button size="xs" variant="default" loading={loading} onClick={()=>void load(cursor)}>Load more from this day</Button></Group>}
  </Paper>;
}

export function ObservationsPage({initialFavorites,onOpen,onUnauthorized,revision,readOnly=false}:{
  readOnly?:boolean;
  initialFavorites:boolean;onOpen:(item:Observation)=>void;onUnauthorized:()=>void;revision:number;
}){
  const [species,setSpecies]=useState('');
  const [day,setDay]=useState('');
  const [favorites,setFavorites]=useState(initialFavorites);
  const [counts,setCounts]=useState<Count[]>([]);
  const [days,setDays]=useState<Day[]>([]);
  const [expanded,setExpanded]=useState<Set<string>>(new Set());
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState(false);
  const [refresh,setRefresh]=useState(0);
  const filters:Filters={species:species&&species!=='__unknown__'?species:undefined,unknown:species==='__unknown__',favorite:favorites};
  useEffect(()=>{
    let active=true;setLoading(true);setError(false);setDays([]);
    const timezone=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';
    void api.GET('/api/journal-days',{params:{query:{timezone,...filters}}}).then(r=>{
      if(!active)return;if(r.response.status===401){onUnauthorized();return;}if(!r.data)throw Error();
      const result=day?r.data.filter(d=>d.day===day):r.data;
      setDays(result);setExpanded(new Set(result.length?[result[0].day]:[]));
    }).catch(()=>{if(active)setError(true);}).finally(()=>{if(active)setLoading(false);});
    return()=>{active=false;};
  },[species,favorites,day,refresh,revision,onUnauthorized]);
  useEffect(()=>{
    let active=true;
    void api.GET('/api/counts').then(r=>{if(active&&r.data)setCounts(r.data);}).catch(()=>{});
    return()=>{active=false;};
  },[revision,refresh]);
  function toggle(key:string){setExpanded(old=>{const next=new Set(old);if(next.has(key))next.delete(key);else next.add(key);return next;});}
  return <div className="observations-page">
    <Group justify="space-between" mb="lg"><Title order={1} size="h2">Observations</Title><Group gap="xs"><Text size="sm" c="dimmed">{days.reduce((n,d)=>n+d.captures,0).toLocaleString()} observations</Text><Tooltip label="Refresh"><ActionIcon variant="default" size="lg" aria-label="Refresh observations" onClick={()=>setRefresh(x=>x+1)}><IconRefresh size={18}/></ActionIcon></Tooltip></Group></Group>
    <Group align="end" mb="lg">
      <Select label="Species" value={species} onChange={v=>setSpecies(v??'')} searchable data={[{value:'',label:'All species'},{value:'__unknown__',label:'Unknown bird'},...counts.filter(c=>c.species!=null).map(c=>({value:c.species!,label:c.species+' ('+c.captures+')'}))]}/>
      <TextInput type="date" label="Date" value={day} onChange={e=>setDay(e.currentTarget.value)}/>
      {day&&<Button variant="subtle" onClick={()=>setDay('')}>All dates</Button>}
      {!readOnly&&<Checkbox label="Favorites" checked={favorites} onChange={e=>setFavorites(e.currentTarget.checked)} mb={9}/>}
    </Group>
    <Group justify="space-between" mb="sm"><Text size="xs" c="dimmed">{days.length} days</Text><Button variant="subtle" color="gray" size="compact-sm" disabled={!expanded.size} onClick={()=>setExpanded(new Set())}>Collapse all</Button></Group>
    {error&&<Alert color="red" mb="md">Observation dates could not be loaded.</Alert>}
    {days.map(d=><section key={d.day} className="observation-day">
      <button className="observation-day-heading" aria-expanded={expanded.has(d.day)} onClick={()=>toggle(d.day)}>{expanded.has(d.day)?<IconChevronDown size={18}/>:<IconChevronRight size={18}/>}<Text fw={550} size="sm" style={{flex:1}}>{dateLabel(d.day)}</Text><Text size="xs" c="dimmed">{d.captures.toLocaleString()} observations</Text></button>
      {expanded.has(d.day)&&<DayRows key={d.day+':'+revision+':'+refresh+':'+species+':'+favorites} day={d.day} filters={filters} onOpen={onOpen} onUnauthorized={onUnauthorized}/>}
    </section>)}
    {loading&&<Group justify="center" p="md"><Loader size="sm"/></Group>}
    {!loading&&!error&&!days.length&&<Paper withBorder p="xl"><Text c="dimmed">No matching observations.</Text></Paper>}
  </div>;
}

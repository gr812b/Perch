import { useCallback, useEffect, useRef, useState } from 'react';
import { ActionIcon, Alert, Button, Checkbox, Group, Loader, Paper, Select, Stack, Text, TextInput, Title, Tooltip } from '@mantine/core';
import { IconChevronRight, IconRefresh, IconStar, IconVideo } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
import { durationLabel, ObservationThumbnail, observationTitle, type Observation } from './ObservationMedia';

type Count = components['schemas']['Count'];
export function ObservationsPage({initialFavorites, onOpen, onUnauthorized, revision}: {
  initialFavorites: boolean; onOpen: (item: Observation) => void; onUnauthorized: () => void; revision: number;
}) {
  const [species, setSpecies] = useState('');
  const [day, setDay] = useState('');
  const [favorites, setFavorites] = useState(initialFavorites);
  const [counts, setCounts] = useState<Count[]>([]);
  const [items, setItems] = useState<Observation[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const requestId = useRef(0);
  const filters = useCallback(() => {
    const start = day ? new Date(day + 'T00:00:00') : undefined;
    const end = start ? new Date(start) : undefined;
    if (end) end.setDate(end.getDate()+1);
    return {species: species && species !== '__unknown__' ? species : undefined, unknown: species === '__unknown__',
      favorite: favorites, start: start ? start.getTime()/1000 : undefined, end: end ? end.getTime()/1000 : undefined};
  }, [day, species, favorites]);
  const load = useCallback(async (before?: number) => {
    const token = ++requestId.current;
    setLoading(true); setError('');
    if (before === undefined) { setItems([]); setCursor(null); }
    try {
      const result = await api.GET('/api/journal', {params:{query:{limit:40,before,...filters()}}});
      if (token !== requestId.current) return;
      if (result.response.status === 401) {onUnauthorized(); return;}
      if (!result.data) throw new Error();
      const data = result.data;
      setItems(old => before === undefined ? data.items : [...old,...data.items.filter(item=>!old.some(x=>x.id===item.id))]);
      setCursor(data.next_before ?? null);
    } catch {if (token === requestId.current) setError('Observations could not be loaded.');}
    finally {if (token === requestId.current) setLoading(false);}
  }, [filters,onUnauthorized]);
  useEffect(() => {void load();return ()=>{requestId.current++;};}, [load,refresh,revision]);
  useEffect(() => {
    let active = true;
    void api.GET('/api/counts').then(r=>{if (active && r.data) setCounts(r.data);}).catch(()=>{});
    return ()=>{active=false;};
  },[revision,refresh]);
  const groups = new Map<string, Observation[]>();
  for (const item of items) {
    const key = new Date(item.observed_at*1000).toLocaleDateString(undefined,{weekday:'long',year:'numeric',month:'long',day:'numeric'});
    if (!groups.has(key)) groups.set(key,[]);
    groups.get(key)!.push(item);
  }
  return <div className="observations-page">
    <Group justify="space-between" mb="lg"><Title order={1} size="h2">Observations</Title>
      <Group gap="xs"><Text size="sm" c="dimmed">{counts.reduce((s,x)=>s+x.captures,0).toLocaleString()} total</Text>
      <Tooltip label="Refresh"><ActionIcon variant="default" size="lg" aria-label="Refresh observations" onClick={()=>setRefresh(x=>x+1)}><IconRefresh size={18}/></ActionIcon></Tooltip></Group>
    </Group>
    <Group align="end" mb="xl">
      <Select label="Species" value={species} onChange={v=>setSpecies(v??'')} searchable data={[{value:'',label:'All species'},{value:'__unknown__',label:'Unknown bird'},...counts.filter(c=>c.species!=null).map(c=>({value:c.species!,label:c.species+' ('+c.captures+')'}))]}/>
      <TextInput type="date" label="Date" value={day} onChange={e=>setDay(e.currentTarget.value)} />
      {day && <Button variant="subtle" onClick={()=>setDay('')}>All dates</Button>}
      <Checkbox label="Favorites" checked={favorites} onChange={e=>setFavorites(e.currentTarget.checked)} mb={9}/>
    </Group>
    {error && <Alert color="red" mb="md">{error}</Alert>}
    {Array.from(groups,([label,rows])=><section key={label} className="observation-day">
      <Group justify="space-between" mb="xs"><Title order={2} size="h5">{label}</Title><Text size="xs" c="dimmed">{rows.length} loaded</Text></Group>
      <Paper withBorder radius="sm" className="observation-list">
        {rows.map(item=><button key={item.id} className="observation-row" onClick={()=>onOpen(item)}>
          <Text size="sm" c="dimmed" className="observation-time">{new Date(item.observed_at*1000).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'})}</Text>
          <ObservationThumbnail key={item.id+':'+item.photo_version+':'+item.preserved_frame} item={item}/>
          <div className="observation-row-name"><Text fw={500} truncate>{observationTitle(item)}</Text>
            {item.title && <Text size="xs" c="dimmed" truncate>{item.species??'Unknown bird'}</Text>}</div>
          <Text size="sm" c="dimmed" className="observation-duration">{durationLabel(item)}</Text>
          <span className="observation-row-icon">{(item.has_clip||item.preserved_clip)&&<IconVideo size={16}/>}</span>
          <span className="observation-row-star">{item.favorite&&<IconStar size={17} fill="currentColor"/>}</span>
          <IconChevronRight size={16} className="observation-chevron"/>
        </button>)}
      </Paper>
    </section>)}
    {loading && <Group justify="center" p="md"><Loader size="sm"/></Group>}
    {!loading && !error && !items.length && <Paper withBorder p="xl"><Text c="dimmed">No matching observations.</Text></Paper>}
    {cursor!=null && <Group justify="center" mt="lg"><Button variant="default" loading={loading} onClick={()=>void load(cursor)}>Load more</Button></Group>}
    <Stack gap={0}/>
  </div>;
}

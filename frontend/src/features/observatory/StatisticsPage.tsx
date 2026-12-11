import { useEffect, useMemo, useState } from 'react';
import { ActionIcon, Alert, Button, Group, Loader, Paper, RangeSlider, Select, Text, TextInput, Title, Tooltip } from '@mantine/core';
import { IconChevronLeft, IconChevronRight, IconRefresh } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';

type Statistics = components['schemas']['Statistics'];
type Event = components['schemas']['TimelineEvent'];
const colors = ['#70a8e3','#e17c8d','#d7b46b','#83bda7','#a996df','#e69b65','#6ec2cf'];
const name = (species: string | null) => species ?? 'Unknown bird';
const localDay = (date: Date) => [date.getFullYear(),String(date.getMonth()+1).padStart(2,'0'),String(date.getDate()).padStart(2,'0')].join('-');
const time = (stamp:number) => new Date(stamp*1000).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'});
const dateLabel = (day:string) => new Date(day+'T12:00:00').toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'});
const hourLabel = (hour:number) => String(hour).padStart(2,'0')+':00';

export function timelineLanes(events: Event[], start: number, end:number) {
  const bySpecies = new Map<string, Event[]>();
  for (const event of events) {
    const key = name(event.species);
    if (!bySpecies.has(key)) bySpecies.set(key,[]);
    bySpecies.get(key)!.push(event);
  }
  return [...bySpecies].sort(([a],[b])=>a.localeCompare(b)).map(([species,rows],index)=>{
    const lanes:number[] = [];
    const entries = rows.filter(event=>{
      const hasInterval=event.start!=null&&event.end!=null&&event.end>event.start;
      return hasInterval?event.start!<end&&event.end!>start:event.observed_at>=start&&event.observed_at<end;
    }).map(event=>{
      const hasInterval = event.start != null && event.end != null && event.end > event.start;
      const a = Math.max(start,Math.min(end,hasInterval?event.start!:event.observed_at));
      const b = Math.max(a,Math.min(end,hasInterval?event.end!:event.observed_at));
      return {event,a,b,hasInterval};
    }).sort((a,b)=>a.a-b.a).map(entry=>{
      // Minimum clickable width may overlap visually even for instantaneous points.
      const finish = Math.max(entry.b,entry.a+(end-start)*0.001);
      let lane = lanes.findIndex(x=>x<=entry.a);
      if(lane<0)lane=lanes.length;
      lanes[lane]=finish;
      return {...entry,lane};
    });
    return {species,color:species==='Unknown bird'?'#828791':colors[index%colors.length],lanes:lanes.length,entries};
  }).filter(row=>row.entries.length>0);
}

function Timeline({data,onOpen}: {data: Statistics;onOpen:(id:number)=>void}) {
  const fullMinutes=Math.round((data.end-data.start)/60);
  const [window,setWindow]=useState<[number,number]>([0,fullMinutes]);
  const start=data.start+window[0]*60;
  const end=Math.min(data.end,data.start+window[1]*60);
  const span=end-start;
  const rows=useMemo(()=>timelineLanes(data.timeline,start,end),[data.timeline,start,end]);
  const ticks=Array.from({length:7},(_,i)=>({position:i/6*100,label:time(start+span*i/6)}));
  const count=rows.reduce((sum,row)=>sum+row.entries.length,0);
  const label=(minute:number)=>minute===fullMinutes?'24:00':new Date((data.start+minute*60)*1000).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
  const overview=useMemo(()=>{
    const buckets=Array(48).fill(0) as number[];
    for(const event of data.timeline){
      const index=Math.floor((event.observed_at-data.start)/(data.end-data.start)*48);
      if(index>=0&&index<48)buckets[index]++;
    }
    return buckets;
  },[data]);
  const peak=Math.max(1,...overview);
  return <Paper withBorder radius="sm" p="lg" className="stats-panel">
    <Group justify="space-between" mb="md"><Title order={2} size="h4">Species timeline</Title><Text size="xs" c="dimmed">{count.toLocaleString()} observations</Text></Group>
    <div className="timeline-zoom">
      <Group justify="space-between" gap="xs" mb={5}>
        <Text size="sm" fw={500}>{label(window[0])} – {label(window[1])}</Text>
        <Button size="compact-xs" variant="subtle" color="gray" disabled={window[0]===0&&window[1]===fullMinutes} onClick={()=>setWindow([0,fullMinutes])}>Full day</Button>
      </Group>
      <div className="timeline-overview" aria-hidden="true">
        {overview.map((n,i)=><span key={i} style={{height:Math.max(3,n/peak*100)+'%',opacity:(i+.5)/48*fullMinutes>=window[0]&&(i+.5)/48*fullMinutes<=window[1]?1:.25}}/>)}
      </div>
      <RangeSlider min={0} max={fullMinutes} minRange={5} step={1} value={window} onChange={setWindow}
        label={label} thumbSize={15} size="sm" className="timeline-range" thumbFromLabel="Start of timeline" thumbToLabel="End of timeline"/>
      <Group justify="space-between" mt={4}><Text size="xs" c="dimmed">00:00</Text><Text size="xs" c="dimmed">24:00</Text></Group>
    </div>
    {!rows.length?<Text c="dimmed" size="sm" py="xl">No observations in this time window.</Text>:<div className="timeline-scroll">
      <div className="timeline-inner">
        {rows.map(row=><div key={row.species} className="timeline-row">
          <Text size="sm" fw={500} className="timeline-species">{row.species}</Text>
          <div className="timeline-track" style={{height:Math.max(34,row.lanes*17+12)}}>
            {ticks.map(t=><span className="timeline-gridline" key={t.position} style={{left:t.position+'%'}}/>)}
            {row.entries.map(({event,a,b,lane,hasInterval})=>{
              const left=Math.min(99.95,(a-start)/span*100);
              return <button key={event.id} className={'timeline-event '+(hasInterval?'':'point')}
                style={{left:left+'%',width:Math.min(100-left,Math.max(0.001,(b-a)/span*100))+'%',top:6+lane*17,background:row.color}}
                title={(event.title||row.species)+' · '+time(a)+(hasInterval?' – '+time(b)+' · '+Math.round(event.end!-event.start!)+'s tracked':' · Duration unavailable')}
                aria-label={'Open '+(event.title||row.species)+' at '+time(a)} onClick={()=>onOpen(event.id)}/>;
            })}
          </div>
        </div>)}
        <div className="timeline-row"><span/><div className="timeline-axis">{ticks.map(t=><span key={t.position} style={{left:t.position+'%'}}>{t.label}</span>)}</div></div>
      </div>
    </div>}
    {rows.some(row=>row.entries.some(e=>!e.hasInterval))&&<Text size="xs" c="dimmed" mt="xs">Dots indicate observations without a recorded duration.</Text>}
    {data.truncated&&<Text size="xs" c="orange" mt="sm">Timeline limited to the first 5,000 observations on this day.</Text>}
  </Paper>;
}

function Heatmap({data,onDay}: {data:Statistics;onDay:(day:string)=>void}) {
  const peak=Math.max(1,...data.days.flatMap(d=>d.counts));
  const shade=(n:number)=>n===0?'#292c32': 'rgba(103,181,162,'+(0.18+0.82*Math.sqrt(n/peak))+')';
  return <Paper withBorder radius="sm" p="lg" className="stats-panel">
    <Group justify="space-between" mb="md"><Title order={2} size="h4">Backyard activity</Title><Text size="xs" c="dimmed">Observations by hour</Text></Group>
    <div className="heatmap-scroll"><div className="heatmap-inner">
      {data.days.map(day=><div key={day.day} className="heatmap-row">
        <button className="heatmap-day" onClick={()=>onDay(day.day)}>{dateLabel(day.day)}</button>
        {day.counts.map((count,h)=><button key={h} className="heatmap-cell" style={{background:shade(count)}} title={dateLabel(day.day)+' '+hourLabel(h)+' · '+count+' observations'} aria-label={dateLabel(day.day)+' '+hourLabel(h)+', '+count+' observations'} onClick={()=>onDay(day.day)}/>)}
      </div>)}
      <div className="heatmap-row heatmap-axis"><span/>{Array.from({length:24},(_,h)=><span key={h}>{h%4===0?hourLabel(h):''}</span>)}</div>
    </div></div>
    <Group justify="space-between" mt="sm"><Text size="xs" c="dimmed">Recording coverage not included</Text><Group gap={5}><Text size="xs" c="dimmed">0</Text>{[0,0.2,0.45,0.7,1].map((v,i)=><span key={i} className="heatmap-key" style={{background:shade(v*peak)}}/>)}<Text size="xs" c="dimmed">{peak}</Text></Group></Group>
  </Paper>;
}

function Profile({data}: {data:Statistics}) {
  const [species,setSpecies]=useState('all');
  const all = Array.from({length:24},(_,h)=>data.profiles.reduce((sum,p)=>sum+p.counts[h],0));
  const options=[{value:'all',label:'All birds'},...data.profiles.map(p=>({value:p.species==null?'unknown':'species:'+p.species,label:name(p.species)}))];
  const current=options.some(o=>o.value===species)?species:'all';
  const counts=current==='all'?all:data.profiles.find(p=>(p.species==null?'unknown':'species:'+p.species)===current)?.counts??all;
  const max=Math.max(1,...counts);
  return <Paper withBorder radius="sm" p="lg" className="stats-panel">
    <Group justify="space-between" mb="lg"><Title order={2} size="h4">Time of day</Title><Select size="sm" aria-label="Activity species" value={current} onChange={v=>setSpecies(v??'all')} data={options}/></Group>
    <svg viewBox="0 0 720 190" className="profile-chart" role="img" aria-label={'Observations by hour: '+counts.join(', ')}>
      {[0,0.5,1].map(y=><g key={y}><line x1="40" x2="708" y1={153-y*130} y2={153-y*130} stroke="#34363c" strokeDasharray="3 4"/><text x="33" y={157-y*130} textAnchor="end" fill="#9699a2" fontSize="11">{Math.round(max*y)}</text></g>)}
      {counts.map((count,h)=><rect key={h} x={43+h*27.65} y={153-count/max*130} width="20" height={Math.max(1,count/max*130)} rx="2" fill={count?'#67b5a2':'#33363c'}><title>{hourLabel(h)} · {count} observations</title></rect>)}
      {[0,4,8,12,16,20,23].map(h=><text key={h} x={53+h*27.65} y="174" fontSize="11" textAnchor="middle" fill="#9699a2">{hourLabel(h)}</text>)}
    </svg>
  </Paper>;
}

export function StatisticsPage({onOpen,onUnauthorized,revision}: {onOpen:(id:number)=>void;onUnauthorized:()=>void;revision:number}) {
  const [day,setDay]=useState(localDay(new Date()));
  const [days,setDays]=useState('7');
  const [data,setData]=useState<Statistics>();
  const [error,setError]=useState(false);
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{
    let active=true;setData(undefined);setError(false);
    const timezone=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';
    void api.GET('/api/statistics',{params:{query:{day,days:Number(days),timezone}}}).then(r=>{
      if(!active)return;if(r.response.status===401){onUnauthorized();return;}if(!r.data)throw Error();setData(r.data);
    }).catch(()=>{if(active)setError(true);});
    return()=>{active=false;};
  },[day,days,refresh,revision,onUnauthorized]);
  function shift(n:number){const date=new Date(day+'T12:00:00');date.setDate(date.getDate()+n);setDay(localDay(date));}
  return <div className="statistics-page">
    <Group justify="space-between" mb="lg"><Title order={1} size="h2">Statistics</Title><Group gap="xs">
      <ActionIcon variant="default" size="lg" aria-label="Previous day" onClick={()=>shift(-1)}><IconChevronLeft size={17}/></ActionIcon>
      <TextInput type="date" aria-label="Timeline date" value={day} max={localDay(new Date())} onChange={e=>{if(e.currentTarget.value)setDay(e.currentTarget.value);}}/>
      <ActionIcon variant="default" size="lg" aria-label="Next day" disabled={day>=localDay(new Date())} onClick={()=>shift(1)}><IconChevronRight size={17}/></ActionIcon>
      <Tooltip label="Refresh statistics"><ActionIcon variant="default" size="lg" aria-label="Refresh statistics" onClick={()=>setRefresh(x=>x+1)}><IconRefresh size={17}/></ActionIcon></Tooltip>
    </Group></Group>
    {error?<Alert color="red">Statistics unavailable. <Button variant="subtle" size="compact-sm" onClick={()=>setRefresh(x=>x+1)}>Retry</Button></Alert>
      :!data?<Group justify="center" p="xl"><Loader/></Group>:<div className="statistics-grid">
        <Timeline key={data.start} data={data} onOpen={onOpen}/>
        <Group justify="space-between"><Text fw={500} size="sm" c="dimmed">Activity history</Text><Select size="sm" aria-label="Activity period" value={days} onChange={v=>setDays(v??'7')} data={[{value:'7',label:'7 days'},{value:'14',label:'14 days'},{value:'30',label:'30 days'}]}/></Group>
        <Heatmap data={data} onDay={setDay}/><Profile data={data}/>
      </div>}
  </div>;
}

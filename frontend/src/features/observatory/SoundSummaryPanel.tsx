import { useEffect, useState } from 'react';
import { Alert, Button, Group, Paper, SegmentedControl, Skeleton, Stack, Text, Title } from '@mantine/core';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';

type Summary=components['schemas']['SoundSummary'];
const hourLabel=(hour:number)=>String(hour).padStart(2,'0')+':00';
const dayLabel=(day:string)=>new Date(day+'T12:00:00').toLocaleDateString(undefined,{month:'short',day:'numeric'});
const countLabel=(n:number)=>n.toLocaleString()+' '+(n===1?'detection':'detections');

export function SoundSummaryPanel({refresh,onUnauthorized,onDay,onSpecies,date,species,favorite,confidence}:{refresh:number;onUnauthorized:()=>void;onDay:(day:string)=>void;onSpecies:(species:string)=>void;date:string;species?:string;favorite:boolean;confidence:number}){
  const [period,setPeriod]=useState('7');
  const [summary,setSummary]=useState<Summary>();
  const [failed,setFailed]=useState(false);
  const [retry,setRetry]=useState(0);
  useEffect(()=>{
    let active=true;setSummary(undefined);setFailed(false);
    const timezone=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';
    void api.GET('/api/sounds/summary',{params:{query:{timezone,days:date?1:Number(period),day:date||undefined,species,favorite,confidence}}}).then(r=>{
      if(!active)return;if(r.response.status===401){onUnauthorized();return;}if(!r.data)throw Error();setSummary(r.data);
    }).catch(()=>{if(active)setFailed(true);});
    return()=>{active=false;};
  },[period,date,species,favorite,confidence,refresh,retry,onUnauthorized]);
  const hourly=!!date||period==='1';
  const buckets=summary?(hourly?summary.hourly.map((n,i)=>({label:hourLabel(i),count:n,day:''})):summary.days.map(d=>({label:dayLabel(d.day),count:d.detections,day:d.day}))):[];
  const peak=Math.max(0,...buckets.map(b=>b.count));
  const most=summary?.top_species[0]?.detections||1;
  const busiest=summary?.detections?summary.hourly.indexOf(Math.max(...summary.hourly)):-1;
  const ticks=buckets.filter((_,i)=>i===0||i===buckets.length-1||i%Math.ceil(buckets.length/5)===0);
  return <Paper withBorder p="md" radius="sm" className="sound-summary">
    <Group justify="space-between" wrap="wrap" mb="md">
      <Title order={2} size="h4">Acoustic activity</Title>
      {date?<Group gap="xs"><Text size="sm">{dayLabel(date)}</Text><Button size="compact-xs" variant="subtle" onClick={()=>onDay('')}>Clear date</Button></Group>:<SegmentedControl size="sm" aria-label="Acoustic statistics period" value={period} onChange={setPeriod} data={[{label:'Today',value:'1'},{label:'7 days',value:'7'},{label:'30 days',value:'30'}]}/>}
    </Group>
    {failed?<Alert color="red">Acoustic statistics unavailable. <Button variant="subtle" size="compact-sm" onClick={()=>setRetry(n=>n+1)}>Retry</Button></Alert>:
      !summary?<Skeleton height={230}/>:<>
        <div className="sound-metrics">
          <Stack gap={4}><Text size="xs" c="dimmed">Sound detections</Text><Text className="home-number" fw={600}>{summary.detections.toLocaleString()}</Text></Stack>
          <Stack gap={4}><Text size="xs" c="dimmed">Species heard</Text><Text className="home-number" fw={600}>{summary.species_count.toLocaleString()}</Text></Stack>
          <Stack gap={4}><Text size="xs" c="dimmed">Busiest local hour</Text><Text className="home-number" fw={600}>{busiest<0?'—':hourLabel(busiest)}</Text><Text size="xs" c="dimmed">{busiest<0?'No detections':countLabel(summary.hourly[busiest])+' during this hour'}</Text></Stack>
        </div>
        <div className="sound-summary-grid">
          <div>
            <Group justify="space-between" mb="xs"><Text size="sm" fw={500}>{hourly?'Activity by hour':'Daily activity'}</Text><Text size="xs" c="dimmed">Peak: {peak.toLocaleString()} detections</Text></Group>
            <div className="sound-chart" role={hourly?'img':'group'} aria-label={hourly?'Hourly acoustic detections: '+summary.hourly.join(', '):'Daily acoustic activity, select a day to browse sounds'}>
              {buckets.map(b=>hourly?<div key={b.label} className="sound-chart-column" title={b.label+' · '+countLabel(b.count)}><span className={b.count?'home-bar':'home-bar empty'} style={{height:b.count?Math.max(3,b.count/Math.max(1,peak)*100)+'%':'1px'}}/></div>:
              <button key={b.day} className="sound-chart-column" title={b.label+' · '+countLabel(b.count)} aria-label={'Browse sounds on '+b.label+', '+countLabel(b.count)} onClick={()=>onDay(b.day)}><span className={b.count?'home-bar':'home-bar empty'} style={{height:b.count?Math.max(3,b.count/Math.max(1,peak)*100)+'%':'1px'}}/></button>)}
            </div>
            <Group justify="space-between" wrap="nowrap" mt={6} gap={2}>{ticks.map(b=><Text key={b.label} c="dimmed" size="xs" className="sound-axis-label">{b.label}</Text>)}</Group>
          </div>
          <div>
            <Text size="sm" fw={500} mb="xs">Most heard species</Text>
            {summary.top_species.length?<Stack gap={7}>{summary.top_species.map(s=><button type="button" key={s.species} className="sound-species-rank" aria-label={'Filter sounds by '+s.species+', '+countLabel(s.detections)} onClick={()=>onSpecies(s.species)}>
              <Group justify="space-between" gap={8} wrap="nowrap"><Text size="sm" truncate>{s.species}</Text><Text size="xs" c="dimmed">{s.detections.toLocaleString()}</Text></Group>
              <span className="sound-rank-track"><span style={{width:s.detections/most*100+'%'}}/></span>
            </button>)}</Stack>:<Text size="sm" c="dimmed" py="sm">No detections in this period.</Text>}
          </div>
        </div>
        <Text size="xs" c="dimmed" mt="md">Matching acoustic detections, not individual birds. Listening coverage is not measured here.</Text>
      </>}
  </Paper>;
}

import { useEffect, useState } from 'react';
import { Alert, Badge, Button, Checkbox, Group, Paper, SimpleGrid, Stack, Table, Text, Title } from '@mantine/core';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';

type Health=components['schemas']['CameraHealth'];
type Report=components['schemas']['DebugReport'];
const fmt=(v:number|null|undefined,unit='')=>v==null?'—':v.toFixed(1)+unit;
const date=(at:number|null|undefined)=>at==null?'Not yet available':new Date(at*1000).toLocaleString();
const pct=(s:number|null|undefined)=>s==null?'—':Math.round(s*100)+'%';

export function DiagnosticsPage({onUnauthorized,onOpen}:{onUnauthorized:()=>void;onOpen:(id:number)=>void}){
  const [bbox,setBbox]=useState(true);
  const [motion,setMotion]=useState(false);
  const [regions,setRegions]=useState(false);
  const [preview,setPreview]=useState(true);
  const [image,setImage]=useState('');
  const [health,setHealth]=useState<Health>();
  const [report,setReport]=useState<Report>();
  const [frameError,setFrameError]=useState(false);
  const [healthError,setHealthError]=useState(false);
  const [reportError,setReportError]=useState(false);
  const [updated,setUpdated]=useState<number>();
  useEffect(()=>{
    if(!preview){setImage('');setFrameError(false);return;}
    let active=true,timer:number|undefined,current='';
    const controller=new AbortController();
    async function refresh(){
      try{
        const response=await fetch('/api/camera/debug/frame?'+new URLSearchParams({bbox:String(bbox),motion:String(motion),regions:String(regions)}),{signal:controller.signal,cache:'no-store'});
        if(response.status===401){onUnauthorized();return;}
        if(!response.ok)throw Error();
        const blob=await response.blob();if(!active)return;
        const next=URL.createObjectURL(blob);setImage(next);
        if(current)URL.revokeObjectURL(current);current=next;setFrameError(false);
      }catch{if(active)setFrameError(true);}
      finally{if(active)timer=window.setTimeout(refresh,400);}
    }
    void refresh();
    return()=>{active=false;controller.abort();clearTimeout(timer);if(current)URL.revokeObjectURL(current);setImage('');};
  },[bbox,motion,regions,preview,onUnauthorized]);
  useEffect(()=>{
    let active=true,hTimer:number|undefined,rTimer:number|undefined;
    const controller=new AbortController();
    async function stats(){
      try{const r=await api.GET('/api/camera/debug/health',{signal:controller.signal});if(!active)return;if(r.response.status===401){onUnauthorized();return;}if(!r.data)throw Error();setHealth(r.data);setHealthError(false);setUpdated(Date.now()/1000);}
      catch{if(active)setHealthError(true);}
      finally{if(active)hTimer=window.setTimeout(stats,5000);}
    }
    async function details(){
      try{const r=await api.GET('/api/camera/debug/report',{signal:controller.signal});if(!active)return;if(r.response.status===401){onUnauthorized();return;}if(!r.data)throw Error();setReport(r.data);setReportError(false);}
      catch{if(active)setReportError(true);}
      finally{if(active)rTimer=window.setTimeout(details,30000);}
    }
    void stats();void details();
    return()=>{active=false;controller.abort();clearTimeout(hTimer);clearTimeout(rTimer);};
  },[onUnauthorized]);
  return <Stack gap="lg" className="diagnostics-page">
    <Group justify="space-between"><Title order={1} size="h2">Diagnostics</Title><Text size="xs" c="dimmed">{updated?'Metrics updated '+new Date(updated*1000).toLocaleTimeString():'Connecting to recorder…'}</Text></Group>
    {healthError&&<Alert color="orange">Camera metrics unavailable. {health?'Showing last successful readings.':''}</Alert>}
    <SimpleGrid cols={{base:2,sm:4}} spacing="sm">
      <Paper withBorder p="md"><Text size="xs" c="dimmed">Connection</Text><Text mt={5} fw={600} tt="capitalize" c={health?.connection_quality==='excellent'?'teal':undefined}>{health?.connection_quality??'—'}</Text><Text size="xs" c="dimmed">{health?health.reconnects+' reconnects · '+health.stalls+' stalls / hour':'Awaiting metrics'}</Text></Paper>
      <Paper withBorder p="md"><Text size="xs" c="dimmed">Capture / processed</Text><Text mt={5} fw={600} size="lg">{fmt(health?.camera_fps)} / {fmt(health?.process_fps)}</Text><Text size="xs" c="dimmed">FPS · target {fmt(health?.expected_fps)}</Text></Paper>
      <Paper withBorder p="md"><Text size="xs" c="dimmed">Detection</Text><Text mt={5} fw={600} size="lg">{fmt(health?.detection_fps,' FPS')}</Text><Text size="xs" c="dimmed">{health?.detection_enabled===false?'Disabled':health?.detection_enabled===true?'Enabled':'Status unavailable'} · {fmt(health?.skipped_fps)} skipped FPS</Text></Paper>
      <Paper withBorder p="md"><Text size="xs" c="dimmed">Recording / last hour</Text><Text mt={5} fw={600} size="lg">{report?.recorded_seconds!=null?pct(report.recorded_seconds/(report.end-report.start)):'—'}</Text><Text size="xs" c="dimmed">{report?.gaps!=null?report.gaps.length+' coverage gaps':'Coverage unavailable'}</Text></Paper>
    </SimpleGrid>
    <div className="diagnostics-grid">
      <Paper withBorder p="sm"><Stack gap="sm">
        <Group justify="space-between"><Title order={2} size="h4">Detection preview</Title><Button size="compact-sm" variant="subtle" onClick={()=>setPreview(p=>!p)}>{preview?'Pause preview':'Resume preview'}</Button></Group>
        <Group gap="md"><Checkbox size="xs" label="Boxes" checked={bbox} onChange={e=>setBbox(e.currentTarget.checked)}/><Checkbox size="xs" label="Motion" checked={motion} onChange={e=>setMotion(e.currentTarget.checked)}/><Checkbox size="xs" label="Regions" checked={regions} onChange={e=>setRegions(e.currentTarget.checked)}/></Group>
        <div className="diagnostic-frame">{image?<img src={image} alt="Frigate detection preview"/>:<Text size="sm" c="dimmed">{preview?'Waiting for detection preview…':'Preview paused'}</Text>}</div>
        {frameError&&<Text size="xs" c="orange" role="status">Debug frame unavailable; the displayed image may be stale.</Text>}
        {health&&<Text size="xs" c="dimmed">Detection resolution: {health.width} × {health.height}</Text>}
      </Stack></Paper>
      <Stack gap="sm">
        <Paper withBorder p="md"><Title order={2} size="h4" mb="sm">Processing</Title><Stack gap="xs">
          {Object.entries(health?.detector_inference_ms??{}).map(([name,ms])=><Group key={name} justify="space-between"><Text size="sm">{name} inference</Text><Text size="sm" fw={500}>{fmt(ms,' ms')}</Text></Group>)}
          {!Object.keys(health?.detector_inference_ms??{}).length&&<Text size="sm" c="dimmed">Detector latency unavailable</Text>}
          {([['FFmpeg CPU',health?.ffmpeg_cpu],['Capture CPU',health?.capture_cpu],['Detection CPU',health?.detect_cpu]] as const).map(([label,val])=><Group key={label} justify="space-between"><Text size="sm">{label}</Text><Text size="sm">{fmt(val,'%')}</Text></Group>)}
        </Stack></Paper>
        <Paper withBorder p="md"><Title order={2} size="h4" mb="sm">Synchronization</Title>
          <Group justify="space-between"><Text size="sm">Visual importer</Text><Badge color={report?.visual_error?'orange':report?.visual_state==='ok'?'teal':'gray'}>{report?.visual_state??'Unknown'}</Badge></Group><Text size="xs" c="dimmed">{date(report?.visual_finished)}</Text>
          {report?.visual_error&&<Text c="orange" size="xs">{report.visual_error}</Text>}
          <Group justify="space-between" mt="md"><Text size="sm">BirdNET-Go</Text><Badge color={report?.acoustic_error?'orange':report?.acoustic_last_sync?'teal':'gray'}>{report?.acoustic_error?'Error':report?.acoustic_configured?'Configured':'Not connected'}</Badge></Group><Text size="xs" c="dimmed">{date(report?.acoustic_last_sync)}</Text>
          {report?.acoustic_error&&<Text c="orange" size="xs">{report.acoustic_error}</Text>}
        </Paper>
      </Stack>
    </div>
    {reportError&&<Alert color="orange">Recording and importer statistics could not be refreshed. {report?'Showing last successful results.':''}</Alert>}
    <Paper withBorder p="md">
      <Group justify="space-between" mb="sm"><Title order={2} size="h4">Recent Frigate bird detections</Title><Text size="xs" c="dimmed">{report?.event_count==null?'Unavailable':report.event_count+' events in the last hour'}</Text></Group>
      {!report?.recent_events?<Text c="dimmed" size="sm">Waiting for event diagnostics.</Text>:!report.recent_events.length?<Text c="dimmed" size="sm">No bird events reported in this window.</Text>:<Table.ScrollContainer minWidth={510}><Table striped><Table.Thead><Table.Tr><Table.Th>Time</Table.Th><Table.Th>Bird score</Table.Th><Table.Th>Observation / classification</Table.Th><Table.Th>Species score</Table.Th></Table.Tr></Table.Thead><Table.Tbody>{report.recent_events.map(e=><Table.Tr key={e.event_id}><Table.Td>{new Date(e.observed_at*1000).toLocaleTimeString()}</Table.Td>{/* Scores are separate signals. */}<Table.Td>{pct(e.score)}</Table.Td><Table.Td>{e.observation_id?<Button size="compact-sm" variant="subtle" onClick={()=>onOpen(e.observation_id!)}>{e.species??'Unknown bird'} · {e.provider}</Button>:<Text size="sm" c="dimmed">Not imported</Text>}</Table.Td><Table.Td>{pct(e.species_score)}</Table.Td></Table.Tr>)}</Table.Tbody></Table></Table.ScrollContainer>}
    </Paper>
    {report?.gaps&&report.gaps.length>0&&<Paper withBorder p="md"><Title order={2} size="h4" mb="sm">Recording gaps</Title><Stack gap={4}>{report.gaps.slice(0,30).map(([start,end])=><Group key={start} justify="space-between"><Text size="sm">{date(start)}</Text><Text size="sm" c="dimmed">{fmt(end-start,' s')}</Text></Group>)}{report.gaps.length>30&&<Text size="xs" c="dimmed">Showing first 30 gaps</Text>}</Stack></Paper>}
  </Stack>;
}

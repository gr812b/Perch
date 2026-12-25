import { useEffect, useState } from 'react';
import { Alert, Button, Checkbox, Collapse, Group, Image, Paper, Slider, Stack, Text } from '@mantine/core';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';

type Health=components['schemas']['CameraHealth'];
type Lens=components['schemas']['LensState'];
type Change=components['schemas']['LensChange'];
const mutation={'X-Perch-Request':'1'};

export function CameraTools({admin}:{admin:boolean}){
  const [panel,setPanel]=useState<'debug'|'lens'|null>(null);
  const [bbox,setBbox]=useState(true);
  const [motion,setMotion]=useState(false);
  const [regions,setRegions]=useState(false);
  const [image,setImage]=useState('');
  const [health,setHealth]=useState<Health>();
  const [debugError,setDebugError]=useState(false);
  const [lens,setLens]=useState<Lens>();
  const [zoom,setZoom]=useState(0);
  const [focus,setFocus]=useState(0);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  useEffect(()=>{
    if(panel!=='debug'||!admin)return;
    let active=true,timer:number|undefined,current='';
    const controller=new AbortController();
    async function refresh(){
      try{
        const response=await fetch('/api/camera/debug/frame?'+new URLSearchParams({bbox:String(bbox),motion:String(motion),regions:String(regions)}),{signal:controller.signal,cache:'no-store'});
        if(!response.ok)throw Error();
        const blob=await response.blob();
        if(!active)return;
        const next=URL.createObjectURL(blob);setImage(next);
        if(current)URL.revokeObjectURL(current);current=next;setDebugError(false);
      }catch{if(active)setDebugError(true);}
      finally{if(active)timer=window.setTimeout(refresh,400);}
    }
    async function stats(){
      try{const r=await api.GET('/api/camera/debug/health');if(active&&r.data)setHealth(r.data);}catch{/* frame error shown separately */}
    }
    void refresh();void stats();const interval=window.setInterval(stats,5000);
    return()=>{active=false;controller.abort();clearTimeout(timer);clearInterval(interval);if(current)URL.revokeObjectURL(current);setImage('');};
  },[panel,admin,bbox,motion,regions]);
  function update(data:Lens){setLens(data);setZoom(data.zoom?.position??0);setFocus(data.focus?.position??0);}
  async function load(){
    setError('');setBusy(true);
    try{const r=await api.GET('/api/camera/lens');if(!r.data)throw Error();update(r.data);}
    catch{setError('Camera controls unavailable. Check camera connection and configuration.');}
    finally{setBusy(false);}
  }
  useEffect(()=>{if(panel==='lens')void load();},[panel]);
  async function change(body:Change){
    setBusy(true);setError('');
    try{const r=await api.POST('/api/camera/lens',{body,headers:mutation});if(!r.data)throw Error();update(r.data);}
    catch{setError('The camera did not confirm the change. Refresh before trying again.');}
    finally{setBusy(false);}
  }
  return <Stack gap="xs" mt="xs">
    <Group gap="xs">
      <Button size="compact-xs" color="gray" variant="subtle" onClick={()=>setPanel(p=>p==='lens'?null:'lens')}>Camera controls</Button>
      {admin&&<Button size="compact-xs" color="gray" variant="subtle" onClick={()=>setPanel(p=>p==='debug'?null:'debug')}>Detection debug</Button>}
    </Group>
    <Collapse in={panel==='debug'&&admin}>
      {panel==='debug'&&admin&&<Paper withBorder p="sm" radius="md"><Stack gap="xs">
        <Group gap="md"><Checkbox size="xs" label="Boxes" checked={bbox} onChange={e=>setBbox(e.currentTarget.checked)}/><Checkbox size="xs" label="Motion" checked={motion} onChange={e=>setMotion(e.currentTarget.checked)}/><Checkbox size="xs" label="Regions" checked={regions} onChange={e=>setRegions(e.currentTarget.checked)}/></Group>
        {image&&<Image src={image} alt="Frigate detection preview" radius="sm"/>}
        {debugError&&<Text size="xs" c="red">Debug frame unavailable</Text>}
        {health&&<Text size="xs" c="dimmed">{health.width} × {health.height} · {health.camera_fps.toFixed(1)} camera FPS · {health.process_fps.toFixed(1)} processed FPS · {health.connection_quality} · {health.reconnects} reconnects / {health.stalls} stalls last hour</Text>}
      </Stack></Paper>}
    </Collapse>
    <Collapse in={panel==='lens'}>
      {panel==='lens'&&<Paper withBorder p="sm" radius="md"><Stack gap="sm">
        <Group justify="space-between"><Text size="sm" fw={500}>Optical lens</Text><Button size="compact-xs" variant="subtle" loading={busy} onClick={()=>void load()}>Refresh</Button></Group>
        <Text size="xs" c="dimmed">Changes the physical camera for everyone, including recordings.</Text>
        {error&&<Alert color="red" p="xs">{error}</Alert>}
        {lens&&!lens.configured&&<Text size="xs" c="dimmed">Camera controls have not been configured on the server.</Text>}
        {lens?.zoom&&<><Text size="xs">Zoom position</Text><Slider min={lens.zoom.minimum} max={lens.zoom.maximum} value={zoom} onChange={setZoom} disabled={busy}/><Button size="xs" variant="light" disabled={busy||zoom===lens.zoom.position} onClick={()=>void change({control:'zoom',position:zoom})}>Apply zoom</Button></>}
        {lens?.autofocus!=null&&<Checkbox label="Autofocus" size="sm" checked={lens.autofocus} disabled={busy} onChange={e=>void change({control:'autofocus',enabled:e.currentTarget.checked})}/>}
        {lens?.focus&&lens.autofocus===false&&<><Text size="xs">Focus position</Text><Slider min={lens.focus.minimum} max={lens.focus.maximum} value={focus} onChange={setFocus} disabled={busy}/><Button size="xs" variant="light" disabled={busy||focus===lens.focus.position} onClick={()=>void change({control:'focus',position:focus})}>Apply focus</Button></>}
        {lens?.configured&&!lens.zoom&&<Text size="xs" c="dimmed">The camera did not report a supported zoom range.</Text>}
      </Stack></Paper>}
    </Collapse>
  </Stack>;
}

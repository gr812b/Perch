import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Group, Slider, Stack, Text } from '@mantine/core';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';

type Lens=components['schemas']['LensState'];
type Change=components['schemas']['LensChange'];
const mutation={'X-Perch-Request':'1'};
const sleep=(ms:number)=>new Promise<void>(resolve=>window.setTimeout(resolve,ms));

export function CameraTools(){
  const [lens,setLens]=useState<Lens>();
  const [zoom,setZoom]=useState(0);
  const [focus,setFocus]=useState(0);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [target,setTarget]=useState<Change>();
  const mounted=useRef(true);
  const operation=useRef(0);
  function update(data:Lens){setLens(data);setZoom(data.zoom?.position??0);setFocus(data.focus?.position??0);}
  async function load(){
    const token=++operation.current;setError('');setBusy(true);
    try{const r=await api.GET('/api/camera/lens');if(!r.data)throw Error();if(mounted.current&&operation.current===token)update(r.data);}
    catch{if(mounted.current&&operation.current===token)setError('Camera controls unavailable. Check camera connection and configuration.');}
    finally{if(mounted.current&&operation.current===token)setBusy(false);}
  }
  useEffect(()=>{mounted.current=true;void load();return()=>{mounted.current=false;operation.current++;};},[]);
  async function change(body:Change){
    if(busy)return;
    const token=++operation.current;
    const active=()=>mounted.current&&operation.current===token;
    setBusy(true);setError('');setTarget(body);
    try{
      const response=await api.POST('/api/camera/lens',{body,headers:mutation});
      if(!response.data)throw Error();
      let current=response.data;
      const matches=(data:Lens)=>body.control==='autofocus'?data.autofocus===body.enabled:data[body.control]?.position===body.position;
      // The reply to StartZoomFocus is an acknowledgement, not a settled position.
      let consecutive=0;
      const deadline=Date.now()+20000;
      while(active()){
        setLens(current);
        consecutive=matches(current)?consecutive+1:0;
        if(consecutive>=2){update(current);return;}
        if(Date.now()>=deadline){update(current);setError('Camera did not reach the requested setting. Showing its last reported position.');return;}
        await sleep(650);
        if(!active())return;
        const r=await api.GET('/api/camera/lens');
        if(!r.data)throw Error();
        current=r.data;
      }
    }catch{if(active())setError('The camera did not confirm the change. Refresh before trying again.');}
    finally{if(active()){setBusy(false);setTarget(undefined);}}
  }
  return <Stack gap="sm" className="lens-controls">
    <Group justify="space-between"><Text size="sm" fw={550}>Optical lens</Text><Button size="compact-xs" variant="subtle" loading={busy&&!target} disabled={busy} onClick={()=>void load()}>Refresh</Button></Group>
    <Text size="xs" c="dimmed">Changes the physical camera for everyone, including recordings.</Text>
    {error&&<Alert color="red" p="xs">{error}</Alert>}
    {lens&&!lens.configured&&<Text size="xs" c="dimmed">Camera controls have not been configured on the server.</Text>}
    {lens?.zoom&&<><Group justify="space-between"><Text size="xs">Zoom position</Text><Text size="xs" fw={600} className="lens-position">{zoom} / {lens.zoom.maximum}</Text></Group>
      <Slider thumbLabel="Zoom position" min={lens.zoom.minimum} max={lens.zoom.maximum} value={zoom} onChange={setZoom} disabled={busy} labelAlwaysOn={false}/>
      <Group justify="space-between"><Text size="xs" c="dimmed" role="status">{target?.control==='zoom'?'Zooming to '+target.position+' · actual '+lens.zoom.position:'Actual '+lens.zoom.position}</Text><Button size="xs" variant="light" loading={target?.control==='zoom'} disabled={busy||zoom===lens.zoom.position} onClick={()=>void change({control:'zoom',position:zoom})}>Apply zoom</Button></Group></>}
    {lens?.autofocus!=null&&<Checkbox label="Autofocus" size="sm" checked={lens.autofocus} disabled={busy} onChange={e=>void change({control:'autofocus',enabled:e.currentTarget.checked})}/>}
    {lens?.focus&&lens.autofocus===false&&<><Group justify="space-between"><Text size="xs">Focus position</Text><Text size="xs" fw={600}>{focus} / {lens.focus.maximum}</Text></Group><Slider thumbLabel="Focus position" min={lens.focus.minimum} max={lens.focus.maximum} value={focus} onChange={setFocus} disabled={busy}/>
      <Group justify="space-between"><Text size="xs" c="dimmed" role="status">{target?.control==='focus'?'Focusing to '+target.position+' · actual '+lens.focus.position:'Actual '+lens.focus.position}</Text><Button size="xs" variant="light" loading={target?.control==='focus'} disabled={busy||focus===lens.focus.position} onClick={()=>void change({control:'focus',position:focus})}>Apply focus</Button></Group></>}
    {lens?.configured&&!lens.zoom&&<Text size="xs" c="dimmed">The camera did not report a supported zoom range.</Text>}
  </Stack>;
}

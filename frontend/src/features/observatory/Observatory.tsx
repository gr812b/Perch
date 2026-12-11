import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { AppShell, Burger, Button, Group, NavLink, Radio, Stack, Text, Title } from '@mantine/core';
import { IconHome, IconPhoto, IconChartBar, IconLogout, IconFeather } from '@tabler/icons-react';
import { useLocalStorage } from '@mantine/hooks';
import { HomePage, layoutOptions, type HomeLayout } from './HomePage';
import { ObservationsPage } from './ObservationsPage';
import { StatisticsPage } from './StatisticsPage';
import { ObservationDialog } from './ObservationDialog';
import type { Observation } from './ObservationMedia';
import { api } from '../../api/client';

const mutation={'X-Perch-Request':'1'};
export function Observatory(){
  const [session,setSession]=useState<'loading'|'signed-in'|'signed-out'|'unconfigured'|'error'>('loading');
  const [password,setPassword]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [tab,setTab]=useState<'Today'|'Journal'|'Explore'>('Today');
  const [layout,setLayout]=useLocalStorage<HomeLayout>({key:'perch-home-layout',defaultValue:'split'});
  const [navOpen,setNavOpen]=useState(false);
  const [revision,setRevision]=useState(0);
  const [initialFavorites,setInitialFavorites]=useState(false);
  const [selected,setSelected]=useState<Observation>();
  const openToken=useRef(0);
  const unauthorized=useCallback(()=>{openToken.current++;setSelected(undefined);setSession('signed-out');},[]);
  const checkSession=useCallback(async()=>{
    try{
      const r=await api.GET('/api/session');
      if(!r.data)throw new Error();
      setSession(!r.data.configured?'unconfigured':r.data.authenticated?'signed-in':'signed-out');
    }catch{setSession('error');}
  },[]);
  useEffect(()=>{void checkSession();},[checkSession]);
  async function login(event:FormEvent){
    event.preventDefault();setBusy(true);setError('');
    try{
      const r=await api.POST('/api/session',{body:{password},headers:mutation});
      if(!r.data?.authenticated)throw new Error();
      setPassword('');setSession('signed-in');
    }catch{setError('Could not sign in. Check your password.');}
    finally{setBusy(false);}
  }
  async function logout(){
    try{
      const r=await api.DELETE('/api/session',{headers:mutation});
      if(!r.data)throw new Error();
      unauthorized();
    }catch{setError('Sign-out failed. Try again.');}
  }
  function open(item:Observation){openToken.current++;setError('');setSelected(item);}
  function close(){openToken.current++;setSelected(undefined);}
  async function openId(id:number){
    const token=++openToken.current;setError('');
    try{
      const r=await api.GET('/api/journal/{oid}',{params:{path:{oid:id}}});
      if(token!==openToken.current)return;
      if(r.response.status===401){unauthorized();return;}
      if(!r.data)throw new Error();
      setSelected(r.data);
    }catch{if(token===openToken.current)setError('Observation could not be loaded.');}
  }
  function changed(item:Observation){
    setSelected(old=>old?.id===item.id?item:old);
    setRevision(v=>v+1);
  }
  if(session!=='signed-in')return <main className="perch-shell login-shell">
    <span className="eyebrow">Your backyard observatory</span><h1>Perch</h1>
    {session==='loading'?<p>Checking connection…</p>:session==='unconfigured'?<p>The owner has not configured access yet.</p>:session==='error'?<><p>Unable to connect.</p><button onClick={()=>void checkSession()}>Retry</button></>:<form onSubmit={login}><label>Owner password<input type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} required/></label><button disabled={busy}>Sign in</button></form>}
    {error&&<p role="alert" className="error">{error}</p>}
  </main>;
  const navItems=[{tab:'Today',label:'Home',icon:IconHome},{tab:'Journal',label:'Observations',icon:IconPhoto},{tab:'Explore',label:'Statistics',icon:IconChartBar}] as const;
  return <AppShell navbar={{width:224,breakpoint:'sm',collapsed:{mobile:!navOpen}}} header={{height:{base:52,sm:0}}} padding={{base:'md',md:'xl'}} className="observatory-app">
    <AppShell.Header hiddenFrom="sm"><Group h="100%" px="md"><Burger opened={navOpen} onClick={()=>setNavOpen(v=>!v)} size="sm" aria-label="Toggle navigation"/><Text fw={650}>Perch</Text></Group></AppShell.Header>
    <AppShell.Navbar p="md" className="perch-sidebar">
      <Group gap="xs" mb="xl"><IconFeather size={25} stroke={1.7}/><Title order={2} size="h3">Perch</Title></Group>
      <AppShell.Section grow><Stack gap={3}>{navItems.map(item=><NavLink key={item.tab} label={item.label} active={tab===item.tab} leftSection={<item.icon size={19} stroke={1.7}/>} onClick={()=>{if(item.tab!=='Journal')setInitialFavorites(false);setTab(item.tab);close();setNavOpen(false);setError('');}}/>)}</Stack>
        <Radio.Group name="home-layout" label="Home layout" value={layout} onChange={v=>{setLayout(v as HomeLayout);setTab('Today');close();setNavOpen(false);}} mt="xl" className="perch-layout-selector"><Stack gap="sm" mt="sm">{layoutOptions.map(option=><Radio key={option.value} value={option.value} label={option.label} size="sm"/>)}</Stack></Radio.Group>
      </AppShell.Section>
      <AppShell.Section><Button fullWidth variant="subtle" color="gray" leftSection={<IconLogout size={18}/>} onClick={()=>void logout()}>Sign out</Button></AppShell.Section>
    </AppShell.Navbar>
    <AppShell.Main>
      {error&&<Text role="alert" c="red" mb="md">{error}</Text>}
      {tab==='Today'&&<HomePage layout={layout} onOpen={open} onBrowse={favorite=>{setInitialFavorites(favorite);setTab('Journal');close();}} onUnauthorized={unauthorized} revision={revision}/>}
      {tab==='Journal'&&<ObservationsPage initialFavorites={initialFavorites} onOpen={open} onUnauthorized={unauthorized} revision={revision}/>}
      {tab==='Explore'&&<StatisticsPage onOpen={id=>void openId(id)} onUnauthorized={unauthorized} revision={revision}/>}
      <ObservationDialog item={selected} onClose={close} onChanged={changed} onUnauthorized={unauthorized}/>
    </AppShell.Main>
  </AppShell>;
}

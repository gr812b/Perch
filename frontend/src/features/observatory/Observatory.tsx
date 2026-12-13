import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { AppShell, Burger, Button, Group, NavLink, Stack, Text, Title } from '@mantine/core';
import { IconHome, IconPhoto, IconChartBar, IconLogout, IconHeart, IconMusic } from '@tabler/icons-react';
import { SoundsPage } from './SoundsPage';
import { GalleryPage } from './GalleryPage';
import { HomePage } from './HomePage';
import { ObservationsPage } from './ObservationsPage';
import { StatisticsPage } from './StatisticsPage';
import { ObservationDialog } from './ObservationDialog';
import type { Observation } from './ObservationMedia';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
type Account=NonNullable<components['schemas']['Session']['role']>;
const accountLabel={owner:'Dad',admin:'Admin',guest:'Guest'};

const mutation={'X-Perch-Request':'1'};
export function Observatory(){
  const [session,setSession]=useState<'loading'|'signed-in'|'signed-out'|'unconfigured'|'error'>('loading');
  const [allowShare,setAllowShare]=useState(false);
  const [password,setPassword]=useState('');
  const [account,setAccount]=useState<Account>('owner');
  const [accounts,setAccounts]=useState<Account[]>(['owner']);
  const guest=account==='guest';
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [tab,setTab]=useState<'Today'|'Journal'|'Explore'|'Gallery'|'Sounds'>('Today');
  const [navOpen,setNavOpen]=useState(false);
  const [revision,setRevision]=useState(0);
  const [galleryRevision,setGalleryRevision]=useState(0);
  const [initialFavorites,setInitialFavorites]=useState(false);
  const [selected,setSelected]=useState<Observation>();
  const openToken=useRef(0);
  const unauthorized=useCallback(()=>{openToken.current++;setSelected(undefined);setTab('Today');setInitialFavorites(false);setSession('signed-out');},[]);
  const checkSession=useCallback(async()=>{
    try{
      const r=await api.GET('/api/session');
      if(!r.data)throw new Error();
      setAllowShare(!!r.data.sharing_allowed);
      const options=r.data.accounts??['owner'];setAccounts(options);
      setAccount(r.data.role??options[0]??'owner');
      setSession(!r.data.configured?'unconfigured':r.data.authenticated?'signed-in':'signed-out');
    }catch{setSession('error');}
  },[]);
  useEffect(()=>{void checkSession();},[checkSession]);
  async function login(event:FormEvent){
    event.preventDefault();setBusy(true);setError('');
    try{
      const r=await api.POST('/api/session',{body:{password,role:account},headers:mutation});
      if(!r.data?.authenticated)throw new Error();
      setAllowShare(!!r.data.sharing_allowed);setAccount(r.data.role??account);setPassword('');setTab('Today');setInitialFavorites(false);setSession('signed-in');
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
    {session==='loading'?<p>Checking connection…</p>:session==='unconfigured'?<p>The owner has not configured access yet.</p>:session==='error'?<><p>Unable to connect.</p><button onClick={()=>void checkSession()}>Retry</button></>:<form onSubmit={login}>{accounts.length>1&&<label>Account<select aria-label="Account" value={account} onChange={e=>{setAccount(e.target.value as Account);setPassword('');setError('');}}>{accounts.map(a=><option key={a} value={a}>{accountLabel[a]}</option>)}</select></label>}<label>Password<input type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} required/></label><button disabled={busy}>Sign in</button></form>}
    {error&&<p role="alert" className="error">{error}</p>}
  </main>;
  const navItems=[{tab:'Today',label:'Home',icon:IconHome},{tab:'Journal',label:'Observations',icon:IconPhoto},{tab:'Sounds',label:'Sounds',icon:IconMusic},{tab:'Gallery',label:'Gallery',icon:IconHeart},{tab:'Explore',label:'Statistics',icon:IconChartBar}] as const;
  return <AppShell navbar={{width:224,breakpoint:'sm',collapsed:{mobile:!navOpen}}} header={{height:{base:52,sm:0}}} padding={{base:'md',md:'xl'}} className="observatory-app">
    <AppShell.Header hiddenFrom="sm"><Group h="100%" px="md"><Burger opened={navOpen} onClick={()=>setNavOpen(v=>!v)} size="sm" aria-label="Toggle navigation"/><Text fw={650}>Perch</Text></Group></AppShell.Header>
    <AppShell.Navbar p="md" className="perch-sidebar">
      <Group gap="xs" mb="xl"><img src="/perch.svg" width={29} height={29} alt=""/><Title order={2} size="h3">Perch</Title></Group>
      <AppShell.Section grow><Stack gap={3}>{navItems.filter(item=>!guest||item.tab!=='Gallery').map(item=><NavLink key={item.tab} label={item.label} active={tab===item.tab} leftSection={<item.icon size={19} stroke={1.7}/>} onClick={()=>{if(item.tab!=='Journal')setInitialFavorites(false);setTab(item.tab);close();setNavOpen(false);setError('');}}/>)}</Stack>
      </AppShell.Section>
      <AppShell.Section>{account!=='owner'&&<Text size="xs" c="dimmed" ta="center" mb="sm">{accountLabel[account]} account</Text>}<Text size="xs" c="dimmed" ta="center" mb="sm">Made for Dad, by Kai.<br/>Christmas 2026</Text><Button fullWidth variant="subtle" color="gray" leftSection={<IconLogout size={18}/>} onClick={()=>void logout()}>Sign out</Button></AppShell.Section>
    </AppShell.Navbar>
    <AppShell.Main>
      {error&&<Text role="alert" c="red" mb="md">{error}</Text>}
      {tab==='Today'&&<HomePage readOnly={guest} suspendLive={!!selected} layout="split" onOpen={open} onBrowse={favorite=>{setInitialFavorites(favorite);setTab('Journal');close();}} onUnauthorized={unauthorized} revision={revision}/>}
      {tab==='Journal'&&<ObservationsPage readOnly={guest} initialFavorites={initialFavorites} onOpen={open} onUnauthorized={unauthorized} revision={revision}/>}
      {tab==='Sounds'&&<SoundsPage readOnly={guest} onUnauthorized={unauthorized} allowShare={allowShare}/>}
      {!guest&&tab==='Gallery'&&<GalleryPage onOpen={id=>void openId(id)} onUnauthorized={unauthorized} allowShare={allowShare} revision={galleryRevision}/>}
      {tab==='Explore'&&<StatisticsPage onOpen={id=>void openId(id)} onUnauthorized={unauthorized} revision={revision}/>}
      <ObservationDialog readOnly={guest} canChooseCover={account==='owner'} item={selected} onClose={close} onChanged={changed} onUnauthorized={unauthorized} allowShare={allowShare} onGalleryChanged={()=>setGalleryRevision(v=>v+1)}/>
    </AppShell.Main>
  </AppShell>;
}

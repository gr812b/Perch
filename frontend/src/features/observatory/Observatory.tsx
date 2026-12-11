import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { LivePlayer } from './LivePlayer';
import { AppShell, Burger, Button, Group, Modal, NavLink, Radio, Stack, Text, Title } from '@mantine/core';
import { IconHome, IconVideo, IconPhoto, IconChartBar, IconLogout, IconFeather } from '@tabler/icons-react';
import { useLocalStorage } from '@mantine/hooks';
import { HomePage, layoutOptions, type HomeLayout } from './HomePage';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';

type Observation = components['schemas']['Observation'];
type Status = components['schemas']['Status'];
type Count = components['schemas']['Count'];
type Edit = components['schemas']['Edit'];
const mutation = { 'X-Perch-Request': '1' };
const date = (seconds: number) => new Date(seconds * 1000).toLocaleString();
const duration = (item: Observation) => item.start != null && item.end != null
  ? 'Tracked for ' + Math.round(item.end - item.start) + ' s' : 'Duration unavailable';

function Frame({ item }: { item: Observation }) {
  const [failed, setFailed] = useState(false);
  return failed
    ? <div className="frame-placeholder">Original frame unavailable or expired</div>
    : <img className="bird-frame" loading="lazy" alt="Full recording frame"
        src={'/api/journal/' + item.id + '/frame'} onError={() => setFailed(true)} />;
}

export function Observatory() {
  const [session, setSession] = useState<'loading' | 'signed-in' | 'signed-out' | 'unconfigured' | 'error'>('loading');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<'Today' | 'Live' | 'Journal' | 'Explore'>('Today');
  const [layout, setLayout] = useLocalStorage<HomeLayout>({ key: 'perch-home-layout', defaultValue: 'split' });
  const [navOpen, setNavOpen] = useState(false);
  const [homeRevision, setHomeRevision] = useState(0);
  const unauthorized = useCallback(() => setSession('signed-out'), []);
  const [items, setItems] = useState<Observation[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [species, setSpecies] = useState('');
  const [day, setDay] = useState('');
  const [favorites, setFavorites] = useState(false);
  const [status, setStatus] = useState<Status>();
  const [counts, setCounts] = useState<Count[]>([]);
  const [selected, setSelected] = useState<Observation>();
  const [correction, setCorrection] = useState('');
  const [note, setNote] = useState('');
  const [previewTime, setPreviewTime] = useState(Date.now());
  const [showPreview, setShowPreview] = useState(false);
  const [previewFailed, setPreviewFailed] = useState(false);
  const [clipError, setClipError] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const checkSession = useCallback(async () => {
    try {
      const result = await api.GET('/api/session');
      if (!result.data) throw new Error('Session unavailable');
      setSession(!result.data.configured ? 'unconfigured'
        : result.data.authenticated ? 'signed-in' : 'signed-out');
    } catch { setSession('error'); }
  }, []);
  useEffect(() => { void checkSession(); }, [checkSession]);

  const journalFilters = useCallback(() => {
    if (tab !== 'Journal') return {};
    const start = day ? new Date(day + 'T00:00:00') : undefined;
    const end = start ? new Date(start) : undefined;
    if (end) end.setDate(end.getDate() + 1);
    return { species: species && species !== '__unknown__' ? species : undefined,
      unknown: species === '__unknown__', favorite: favorites,
      start: start ? start.getTime() / 1000 : undefined,
      end: end ? end.getTime() / 1000 : undefined };
  }, [day, species, favorites, tab]);

  const refresh = useCallback(async () => {
    try {
      const [journal, state, totals] = await Promise.all([
        api.GET('/api/journal', { params: { query: { limit: 24, ...journalFilters() } } }),
        api.GET('/api/status'), api.GET('/api/counts'),
      ]);
      if (journal.response.status === 401) { setSession('signed-out'); return; }
      if (!journal.data || !state.data || !totals.data) throw new Error('Journal unavailable');
      setItems(journal.data.items);
      setCursor(journal.data.next_before ?? null);
      setStatus(state.data);
      setCounts(totals.data);
      setLoaded(true);
      setError('');
    } catch { setError('Could not load journal. Try refreshing.'); }
  }, [journalFilters]);

  useEffect(() => {
    if (session !== 'signed-in') return;
    setLoaded(false);
    void refresh();
    const timer = tab === 'Today' ? window.setInterval(() => void refresh(), 45000) : undefined;
    return () => { if (timer !== undefined) window.clearInterval(timer); };
  }, [session, refresh, tab]);

  useEffect(() => {
    if (session !== 'signed-in' || tab !== 'Live' || !showPreview) return;
    const timer = window.setInterval(() => setPreviewTime(Date.now()), 3000);
    return () => window.clearInterval(timer);
  }, [session, tab, showPreview]);


  async function login(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const result = await api.POST('/api/session', { body: { password }, headers: mutation });
      if (!result.data?.authenticated) throw new Error('Sign-in failed');
      setPassword(''); setSession('signed-in');
    } catch { setError('Could not sign in. Check the password or try again later.'); }
    finally { setBusy(false); }
  }

  async function logout() {
    try {
      const result = await api.DELETE('/api/session', { headers: mutation });
      if (!result.data) throw new Error();
      setSession('signed-out'); setItems([]); setCounts([]); setSelected(undefined);
      setStatus(undefined); setLoaded(false);
    } catch { setError('Sign-out failed. Try again.'); }
  }

  async function more() {
    if (cursor == null || busy) return;
    setBusy(true);
    try {
      const result = await api.GET('/api/journal', { params: { query: {
        limit: 24, before: cursor, ...journalFilters(),
      } } });
      if (!result.data) throw new Error();
      const page = result.data;
      setItems(old => [...old, ...page.items.filter(item => !old.some(x => x.id === item.id))]);
      setCursor(page.next_before ?? null);
    } catch { setError('Could not load more observations.'); }
    finally { setBusy(false); }
  }

  function select(item: Observation) {
    setSelected(item); setCorrection(item.species ?? ''); setNote(item.note); setClipError(false);
  }

  async function save(changes: Partial<Edit>) {
    if (!selected) return;
    setBusy(true); setError('');
    try {
      const result = await api.PATCH('/api/journal/{oid}', {
        params: { path: { oid: selected.id } }, body: { reset_species: false, ...changes }, headers: mutation,
      });
      if (!result.data) throw new Error();
      select(result.data); setHomeRevision(x => x + 1); await refresh();
    } catch { setError('Could not save this change.'); }
    finally { setBusy(false); }
  }

  async function preserve() {
    if (!selected) return;
    setBusy(true); setError('');
    try {
      const result = await api.POST('/api/journal/{oid}/preserve-frame', {
        params: { path: { oid: selected.id } }, headers: mutation,
      });
      if (!result.data) throw new Error();
      select(result.data); setHomeRevision(x => x + 1); await refresh();
    } catch { setError('Could not preserve frame: recording unavailable or storage budget reached.'); }
    finally { setBusy(false); }
  }

  async function preserveClip() {
    if (!selected) return;
    setBusy(true); setError('');
    try {
      const result = await api.POST('/api/journal/{oid}/preserve-clip', {
        params: { path: { oid: selected.id } }, headers: mutation,
      });
      if (!result.data) throw new Error();
      select(result.data); setHomeRevision(x => x + 1); await refresh();
    } catch { setError('Could not keep clip: wait for the event to finish, check recording availability or storage budget.'); }
    finally { setBusy(false); }
  }

  if (session !== 'signed-in') return <main className="perch-shell login-shell">
    <span className="eyebrow">Your backyard observatory</span>
    <h1>Perch</h1>
    {session === 'loading' ? <p>Checking connection…</p>
      : session === 'unconfigured' ? <p>The owner has not configured access yet.</p>
      : session === 'error' ? <><p>Unable to connect.</p><button onClick={() => void checkSession()}>Retry</button></>
      : <form onSubmit={login}><label>Owner password<input type="password" autoComplete="current-password"
        value={password} onChange={e => setPassword(e.target.value)} required /></label>
        <button disabled={busy}>Sign in</button></form>}
    {error && <p role="alert" className="error">{error}</p>}
  </main>;

  const observationDetail = selected && <section className="detail" aria-label="Observation details">
      <div className="section-title"><h2>{selected.species ?? 'Unknown bird'}</h2>
      <button onClick={() => setSelected(undefined)}>Close</button></div>
      <Frame key={selected.id} item={selected} />
      <p>{date(selected.observed_at)} · {duration(selected)}</p>
      <p className="muted">Full recording frame at requested observation time, not necessarily the classifier input.</p>
      <p>Provider: {selected.provider_species ?? 'Unknown'} · model {selected.model ?? 'unreported'}<br/>
      Species score: {selected.species_score == null ? 'unreported' : Math.round(selected.species_score * 100) + '%'} ·
      detection score: {selected.detection_score == null ? 'unreported' : Math.round(selected.detection_score * 100) + '%'}</p>
      {(selected.has_clip || selected.preserved_clip) && <><video key={selected.id} controls preload="none" src={'/api/journal/' + selected.id + '/clip'}
        onError={() => setClipError(true)} />{clipError && <p role="alert">Clip unavailable or expired.</p>}</>}
      <div className="filters"><button disabled={busy} onClick={() => void save({ favorite: !selected.favorite })}>
        {selected.favorite ? 'Remove favorite' : 'Favorite'}</button>
        <button disabled={busy || selected.preserved_frame} onClick={() => void preserve()}>
          {selected.preserved_frame ? 'Full frame preserved' : 'Preserve full frame'}</button>
        <button disabled={busy || selected.preserved_clip || selected.end == null || !selected.has_clip} onClick={() => void preserveClip()}>{selected.preserved_clip ? 'Clip preserved' : 'Keep video clip'}</button></div>
      <label>Correct species (leave blank for unknown)<input value={correction}
        onChange={e => setCorrection(e.target.value)} maxLength={160} /></label>
      <div className="filters"><button disabled={busy} onClick={() => void save({ species: correction.trim() || null })}>Save correction</button>
        {selected.corrected && <button disabled={busy} onClick={() => void save({ reset_species: true })}>Use provider result</button>}</div>
      <label>Notes<textarea value={note} onChange={e => setNote(e.target.value)} maxLength={4000} /></label>
      <button disabled={busy} onClick={() => void save({ note })}>Save note</button>
      <p className="muted">Favorites and notes persist independently of recording retention. Use Keep video clip to protect a clip from recorder expiry.</p>
    </section>;
  const navItems = [
    { tab: 'Today', label: 'Home', icon: IconHome },
    { tab: 'Live', label: 'Live', icon: IconVideo },
    { tab: 'Journal', label: 'Journal', icon: IconPhoto },
    { tab: 'Explore', label: 'Statistics', icon: IconChartBar },
  ] as const;
  return <AppShell navbar={{width: 224, breakpoint: 'sm', collapsed: {mobile: !navOpen}}} header={{height: {base: 52, sm: 0}}} padding={{base: 'md', md: 'xl'}} className="observatory-app">
    <AppShell.Header hiddenFrom="sm"><Group h="100%" px="md"><Burger opened={navOpen} onClick={() => setNavOpen(v => !v)} size="sm" aria-label="Toggle navigation"/><Text fw={650}>Perch</Text></Group></AppShell.Header>
    <AppShell.Navbar p="md" className="perch-sidebar">
      <Group gap="xs" mb="xl"><IconFeather size={25} stroke={1.7}/><Title order={2} size="h3">Perch</Title></Group>
      <AppShell.Section grow>
        <Stack gap={3}>
          {navItems.map(item => <NavLink key={item.tab} label={item.label} active={tab === item.tab} leftSection={<item.icon size={19} stroke={1.7}/>} onClick={() => {setTab(item.tab); setSelected(undefined); setNavOpen(false);}}/>)}
        </Stack>
        <Radio.Group name="home-layout" label="Home layout" value={layout} onChange={v => {setLayout(v as HomeLayout); setTab('Today'); setSelected(undefined); setNavOpen(false);}} mt="xl" className="perch-layout-selector">
          <Stack gap="sm" mt="sm">{layoutOptions.map(option => <Radio key={option.value} value={option.value} label={option.label} size="sm"/>)}</Stack>
        </Radio.Group>
      </AppShell.Section>
      <AppShell.Section>
        {status?.site.startsWith('lab') && <Text size="xs" c="dimmed" mb="sm">Private research replay</Text>}
        <Button fullWidth variant="subtle" color="gray" leftSection={<IconLogout size={18}/>} onClick={() => void logout()}>Sign out</Button>
      </AppShell.Section>
    </AppShell.Navbar>
    <AppShell.Main>
      {error && <Text role="alert" c="red" mb="md">{error}</Text>}
      {tab === 'Today' && <HomePage layout={layout} onOpen={select} onBrowse={favorite => {setFavorites(favorite);setSpecies('');setDay('');setTab('Journal');setSelected(undefined);}} onUnauthorized={unauthorized} revision={homeRevision} replay={!!status?.site.startsWith('lab')}/>}
      <div className="perch-shell legacy-content">
    {tab === 'Live' && <section><h2>Live camera</h2>
      <LivePlayer />
      <button onClick={() => setShowPreview(x => !x)}>{showPreview ? 'Hide still preview' : 'Show still preview'}</button>
      {showPreview && <><p className="muted">Fallback still-image preview, updated every three seconds; no sound.</p>
      <img className="live-frame" src={'/api/preview?t=' + previewTime} alt="Latest camera frame"
        onError={() => setPreviewFailed(true)} onLoad={() => setPreviewFailed(false)} />
      {previewFailed && <p role="alert">Camera preview unavailable; retrying.</p>}</>}
    </section>}
    {tab === 'Explore' && <section><h2>Species evidence</h2>
      <p className="muted">All imported captures at this site; repeated tracks and replay cycles are not independent visits.</p>
      <div className="species-list">{counts.map(c => <button key={c.species ?? 'unknown'}
        onClick={() => { setSpecies(c.species ?? '__unknown__'); setTab('Journal'); }}>
        <span>{c.species ?? 'Unknown bird'}</span><strong>{c.captures}</strong></button>)}
      {!counts.length && <p>No imported evidence yet.</p>}</div>
    </section>}
    {tab === 'Journal' && <section>
      <div className="section-title"><h2>{tab === 'Journal' ? 'Observation journal' : 'Latest captures'}</h2>
        {tab === 'Journal' && <button onClick={() => void refresh()}>Refresh</button>}</div>
      {tab === 'Journal' && <div className="filters">
        <label>Species<select value={species} onChange={e => setSpecies(e.target.value)}>
          <option value="">All species</option><option value="__unknown__">Unknown bird</option>{counts.filter(c => c.species).map(c =>
          <option key={c.species!}>{c.species}</option>)}</select></label>
        <label>Date<input type="date" value={day} onChange={e => setDay(e.target.value)} /></label>
        <label className="check"><input type="checkbox" checked={favorites}
          onChange={e => setFavorites(e.target.checked)} /> Favorites</label></div>}
      {!loaded && <p role="status">Loading observations…</p>}
      {loaded && !items.length && <p>No matching observations imported. Check provider sync and recording coverage.</p>}
      <div className="journal-grid">{items.map(item =>
        <button className="observation-card" key={item.id} onClick={() => select(item)}>
          <Frame item={item} /><div><span className="eyebrow">{date(item.observed_at)}</span>
          <h3>{item.species ?? 'Unknown bird'}{item.favorite ? ' ★' : ''}</h3>
          <small>{duration(item)} · {item.corrected ? 'Owner corrected' : 'Provider inference'}</small></div></button>)}</div>
      {tab === 'Journal' && cursor != null && <button disabled={busy} onClick={() => void more()}>Load more</button>}
    </section>}
    {tab !== 'Today' && observationDetail}
      </div>
      {tab === 'Today' && <Modal opened={!!selected} onClose={() => setSelected(undefined)} title="Observation" size="xl" centered><div className="perch-shell legacy-content">{observationDetail}</div></Modal>}
    </AppShell.Main>
  </AppShell>;
}

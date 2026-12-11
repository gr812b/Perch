import { useEffect, useState } from 'react';
import { ActionIcon, Button, Group, Paper, SegmentedControl, SimpleGrid, Skeleton, Stack, Text, Title, Tooltip } from '@mantine/core';
import { IconArrowRight, IconRefresh, IconStar, IconPhoto, IconVideo } from '@tabler/icons-react';
import { api } from '../../api/client';
import type { components } from '../../api/generated/schema';
import { LivePlayer } from './LivePlayer';

export type HomeLayout = 'focus' | 'split' | 'dashboard' | 'gallery';
type Range = '24h' | 'today' | 'week';
type Observation = components['schemas']['Observation'];
type Summary = components['schemas']['HomeSummary'];

export const layoutOptions = [
  { value: 'split', label: 'Split' },
  { value: 'focus', label: 'Focus' },
  { value: 'dashboard', label: 'Dashboard' },
  { value: 'gallery', label: 'Gallery' },
] as const;

export function observationWindow(range: Range, now = new Date()) {
  const end = now.getTime() / 1000;
  const midnight = new Date(now);
  midnight.setHours(0, 0, 0, 0);
  return {
    start: range === 'today' ? Math.min(midnight.getTime() / 1000, end - 1) : end - (range === 'week' ? 7 : 1) * 86400,
    end, buckets: range === 'week' ? 28 : 24,
  };
}

function Photo({ item }: { item: Observation }) {
  const [failed, setFailed] = useState(false);
  return <div className="home-photo">
    {failed || !(item.has_frame || item.preserved_frame) ? <div className="home-photo-missing"><IconPhoto size={22} stroke={1.5}/><Text size="xs" c="dimmed">Frame unavailable</Text></div>
      : <img src={'/api/journal/' + item.id + '/frame'} alt={item.species ?? 'Unidentified bird'} loading="lazy" onError={() => setFailed(true)} />}
    {item.favorite && <span className="home-photo-star"><IconStar size={15} fill="currentColor"/></span>}
    {(item.has_clip || item.preserved_clip) && <span className="home-photo-video"><IconVideo size={15}/></span>}
  </div>;
}

function Photos({ title, rows, loaded, failed, onOpen, onBrowse, favorites = false }: {
  title: string; rows: Observation[]; loaded: boolean; failed: boolean;
  onOpen: (item: Observation) => void; onBrowse: (favorites: boolean) => void; favorites?: boolean;
}) {
  return <section className={favorites ? 'home-favorites' : 'home-recent'}>
    <Group justify="space-between" mb="sm" wrap="nowrap">
      <Title order={3} size="h4">{title}</Title>
      <Button variant="subtle" color="gray" size="compact-sm" rightSection={<IconArrowRight size={15}/>} onClick={() => onBrowse(favorites)}>View all</Button>
    </Group>
    {!loaded ? <SimpleGrid cols={{base: 2, sm: 4}}>{[0,1,2,3].map(i => <Skeleton key={i} height={120}/>)}</SimpleGrid>
      : rows.length === 0 ? <Paper withBorder p="lg" radius="sm"><Text size="sm" c="dimmed">{failed ? 'Observations unavailable.' : favorites ? 'No favorites in this period.' : 'No imported observations in this period.'}</Text></Paper>
      : <div className="home-photos">{rows.map(item => <button key={item.id} className="home-sighting" onClick={() => onOpen(item)}>
        <Photo key={item.id + ':' + item.preserved_frame} item={item}/>
        <div className="home-sighting-meta"><Text fw={500} size="sm" truncate>{item.species ?? 'Unknown bird'}</Text>
          <Text size="xs" c="dimmed">{new Date(item.observed_at * 1000).toLocaleString(undefined, {month:'short', day:'numeric', hour:'numeric', minute:'2-digit'})}</Text></div>
      </button>)}</div>}
  </section>;
}

export function HomePage({ layout, onOpen, onBrowse, onUnauthorized, revision, replay }: {
  layout: HomeLayout; onOpen: (item: Observation) => void; onBrowse: (favorites: boolean) => void;
  onUnauthorized: () => void; revision: number; replay: boolean;
}) {
  const [range, setRange] = useState<Range>('24h');
  const [summary, setSummary] = useState<Summary>();
  const [windowUsed, setWindowUsed] = useState<ReturnType<typeof observationWindow>>();
  const [failed, setFailed] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let active = true;
    let sequence = 0;
    setSummary(undefined); setFailed(false);
    async function load() {
      const token = ++sequence;
      const query = observationWindow(range);
      try {
        const result = await api.GET('/api/home', {params: {query}});
        if (!active || token !== sequence) return;
        if (result.response.status === 401) { onUnauthorized(); return; }
        if (!result.data) throw new Error();
        setSummary(result.data); setWindowUsed(query); setFailed(false);
      } catch { if (active && token === sequence) setFailed(true); }
    }
    void load();
    const timer = window.setInterval(() => void load(), 45000);
    return () => { active = false; clearInterval(timer); };
  }, [range, refresh, revision, onUnauthorized]);

  const max = Math.max(1, ...(summary?.activity ?? []));
  const bucketLabel = (i: number) => windowUsed ? new Date((windowUsed.start + i * (windowUsed.end - windowUsed.start) / windowUsed.buckets) * 1000).toLocaleString(undefined, {month:'short', day:'numeric', hour:'numeric', minute:'2-digit'}) : '';
  return <div className="home-page">
    <Group justify="space-between" align="center" mb="lg">
      <Title order={1} size="h2">Home</Title>
      <Group gap="xs">
        <SegmentedControl size="sm" value={range} onChange={v => setRange(v as Range)} data={[{label:'24 hours',value:'24h'},{label:'Today',value:'today'},{label:'Week',value:'week'}]} aria-label="Observation time range"/>
        <Tooltip label="Refresh observations"><ActionIcon aria-label="Refresh observations" variant="default" size="lg" onClick={() => setRefresh(x => x + 1)}><IconRefresh size={17}/></ActionIcon></Tooltip>
      </Group>
    </Group>
    {failed && <Text role="alert" c="red" size="sm" mb="md">Observation summary unavailable. Try refreshing.{summary ? ' Showing last successful results.' : ''}</Text>}
    <div className={'home-grid home-layout-' + layout}>
      <section className="home-camera">
        <Group justify="space-between" mb="sm"><Title order={3} size="h4">Camera</Title>{replay && <Text size="xs" c="dimmed">Research replay</Text>}</Group>
        <LivePlayer/>
      </section>
      <section className="home-summary">
        <Title order={3} size="h4" mb="sm">Observations</Title>
        <Paper withBorder radius="sm" p="md">
          <div className="home-metrics">{([
            ['Captures', summary?.captures], ['Species', summary?.species], ['Favorites', summary?.favorites],
          ] as const).map(([label,value]) => <Stack key={label} gap={4}><Text size="xs" c="dimmed">{label}</Text>
            {value === undefined ? failed ? <Text c="dimmed">Unavailable</Text> : <Skeleton height={28} width={48}/> : <Text className="home-number" fw={600}>{value.toLocaleString()}</Text>}</Stack>)}</div>
          <Text size="xs" c="dimmed" mt="sm">Imported captures, not individual birds. Unknown species excluded from species count.</Text>
        </Paper>
        <Paper withBorder radius="sm" p="md" mt="md">
          <Group justify="space-between" mb="xs"><Text fw={500} size="sm">Activity</Text><Text size="xs" c="dimmed">Captures</Text></Group>
          {summary ? <><div className="home-chart" role="img" aria-label={'Capture counts by time: ' + summary.activity.join(', ')}>
            {summary.activity.map((count,i) => <div key={i} className="home-chart-column" title={bucketLabel(i) + ': ' + count + ' captures'}><div style={{height: count ? Math.max(3,count/max*100)+'%' : '1px'}} className={count ? 'home-bar' : 'home-bar empty'}/></div>)}
          </div><Group justify="space-between" mt={6}><Text size="xs" c="dimmed">{bucketLabel(0)}</Text><Text size="xs" c="dimmed">Now</Text></Group></> : failed ? <Text size="sm" c="dimmed">Activity unavailable</Text> : <Skeleton height={100}/>}
        </Paper>
      </section>
      <Photos title="Recent observations" rows={summary?.recent ?? []} loaded={!!summary || failed} failed={failed} onOpen={onOpen} onBrowse={onBrowse}/>
      <Photos title="Favorites" rows={summary?.saved ?? []} loaded={!!summary || failed} failed={failed} onOpen={onOpen} onBrowse={onBrowse} favorites/>
    </div>
  </div>;
}

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, test, vi } from 'vitest';
import { api } from '../../api/client';
import { SoundsPage } from './SoundsPage';
import type { components } from '../../api/generated/schema';

vi.mock('../../api/client',()=>({api:{GET:vi.fn(),PATCH:vi.fn()}}));
const get=vi.mocked(api.GET);
const sound=(id:number,species:string,day:string):components['schemas']['Sound']=>({id,species,provider_species:species,scientific_name:species,observed_at:new Date(day+'T10:00:00').getTime()/1000,start:null,end:null,confidence:.9,model:'BirdNET',source:'camera',has_audio:true,favorite:false,preserved:false});
const status={configured:true,last_sync:123,sync_error:null};
const days=[{day:'2026-12-25',detections:81},{day:'2026-12-24',detections:2}];
afterEach(()=>{cleanup();get.mockReset();localStorage.clear();});

test('acoustic overview uses the aggregate and independent day pagination leaves older dates accessible',async()=>{
  get.mockImplementation(async(path,init)=>{
    const query=(init as {params?:{query?:Record<string,unknown>}}|undefined)?.params?.query;
    let data:unknown;
    if(path==='/api/sounds/summary')data={detections:83,species_count:2,days:[...days].reverse(),hourly:Array.from({length:24},(_,i)=>i===10?83:0),top_species:[{species:'Jay',detections:81},{species:'Chickadee',detections:2}]};
    else if(path==='/api/sounds/days')data={...status,days};
    else if(path==='/api/sounds/species')data=['Jay','Chickadee'];
    else if(path==='/api/sounds'){
      const current=query?.start===new Date('2026-12-25T00:00:00').getTime()/1000;
      data={...status,items:current?[sound(query?.before?2:1,'Jay','2026-12-25')]:[sound(3,'Chickadee','2026-12-24')],next_before:current&&!query?.before?1:null,next_offset:null};
    }
    return {data,response:new Response()} as never;
  });
  render(<MantineProvider><SoundsPage allowShare onUnauthorized={vi.fn()}/></MantineProvider>);
  expect(await screen.findByRole('heading',{name:'Acoustic activity'})).toBeTruthy();
  expect(await screen.findByRole('button',{name:'Filter sounds by Jay, 81 detections'})).toBeTruthy();
  const latest=await screen.findByRole('button',{name:/December 25.*81 detections/});
  const earlier=screen.getByRole('button',{name:/December 24.*2 detections/});
  expect(earlier.getAttribute('aria-expanded')).toBe('false');
  await screen.findByRole('button',{name:'Listen to Jay'});
  expect(get.mock.calls.filter(c=>c[0]==='/api/sounds')).toHaveLength(1);
  fireEvent.click(earlier);
  expect(await screen.findByRole('button',{name:'Listen to Chickadee'})).toBeTruthy();
  expect(latest.getAttribute('aria-expanded')).toBe('true');
  fireEvent.click(screen.getByRole('button',{name:/Load more sounds from.*December 25/}));
  await waitFor(()=>expect(screen.getAllByRole('button',{name:'Listen to Jay'})).toHaveLength(2));
  expect(screen.getByRole('button',{name:'Listen to Chickadee'})).toBeTruthy();
  expect(get).toHaveBeenCalledWith('/api/sounds',{params:{query:expect.objectContaining({start:new Date('2026-12-25T00:00:00').getTime()/1000,before:1})}});
  fireEvent.click(screen.getByRole('button',{name:'Filter sounds by Chickadee, 2 detections'}));
  await waitFor(()=>expect(get).toHaveBeenCalledWith('/api/sounds/days',{params:{query:expect.objectContaining({species:'Chickadee'})}}));
  fireEvent.click(screen.getByRole('button',{name:'Browse sounds on Dec 24, 2 detections'}));
  await waitFor(()=>expect(get).toHaveBeenCalledWith('/api/sounds/days',{params:{query:expect.objectContaining({start:new Date('2026-12-24T00:00:00').getTime()/1000})}}));
  await waitFor(()=>expect(get).toHaveBeenCalledWith('/api/sounds/summary',{params:{query:expect.objectContaining({day:'2026-12-24',days:1,species:'Chickadee',confidence:.75})}}));
  const summary=screen.getByRole('heading',{name:'Acoustic activity'}).closest('.sound-summary')! as HTMLElement;
  fireEvent.click(within(summary).getByRole('button',{name:'Clear date'}));
  fireEvent.click(within(summary).getByText('30 days'));
  await waitFor(()=>expect(get).toHaveBeenCalledWith('/api/sounds/summary',{params:{query:expect.objectContaining({days:30})}}));
},15000);

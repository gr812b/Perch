import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, test, vi } from 'vitest';
import { api } from '../../api/client';
import { ObservationsPage } from './ObservationsPage';
import { StatisticsPage, timelineLanes } from './StatisticsPage';
import { GalleryPage } from './GalleryPage';
import { ObservationDialog } from './ObservationDialog';
import type { Observation } from './ObservationMedia';

vi.mock('../../api/client', () => ({api:{GET:vi.fn(),PATCH:vi.fn(),DELETE:vi.fn(),POST:vi.fn()}}));
const get=vi.mocked(api.GET);
const patch=vi.mocked(api.PATCH);
const bird:Observation={review_status:"unreviewed",id:7,site:'lab',provider:'test',source_id:'7',camera:'backyard',event_id:'123-abc',
  observed_at:1234,start:1230,end:1240,provider_species:'Jay',species:'Jay',species_score:.8,detection_score:.9,model:'test',
  favorite:false,corrected:false,note:'',has_frame:true,has_clip:false,preserved_frame:false,preserved_clip:false,preserved_context:false,title:'Morning jay',photo_version:'photo-digest'};
afterEach(()=>{cleanup();get.mockReset();patch.mockReset();vi.restoreAllMocks();vi.unstubAllGlobals();});

test('chronological rows use the chosen thumbnail and open the selected observation',async()=>{
  get.mockImplementation(async (path)=>({data:path==='/api/counts'?[{species:'Jay',captures:1}]:path==='/api/journal-days'?[{day:'1970-01-01',captures:1},{day:'1969-12-31',captures:5}]:{items:[bird],next_before:null},response:new Response()} as never));
  const open=vi.fn();
  render(<MantineProvider><ObservationsPage initialFavorites={false} onOpen={open} onUnauthorized={vi.fn()} revision={0}/></MantineProvider>);
  const row=await screen.findByRole('button',{name:/Morning jay/});
  expect(row.querySelector('img')?.getAttribute('src')).toContain('/photo?thumbnail=true');
  fireEvent.click(row);
  expect(open).toHaveBeenCalledWith(bird);
  fireEvent.click(screen.getByRole('button',{name:'Collapse all'}));
  expect(screen.queryByRole('button',{name:/Morning jay/})).toBeNull();
  expect(screen.getAllByRole('button',{name:/observations$/,expanded:false})).toHaveLength(2);
});

test('overlapping tracks are clickable in distinct lanes',async()=>{
  const events=[{id:7,title:'Morning jay',species:'Jay',observed_at:1234,start:1230,end:1240},{id:8,title:null,species:'Jay',observed_at:1235,start:1232,end:1245}];
  expect(timelineLanes(events,0,86400)[0].lanes).toBe(2);
  get.mockResolvedValue({data:{start:0,end:86400,timeline:events,truncated:false,days:[{day:'1970-01-01',counts:Array(24).fill(1)}],profiles:[{species:'Jay',counts:Array(24).fill(1)}]},response:new Response()} as never);
  const open=vi.fn();
  render(<MantineProvider><StatisticsPage onOpen={open} onUnauthorized={vi.fn()} revision={0}/></MantineProvider>);
  fireEvent.click(await screen.findByRole('button',{name:/Open Morning jay at/}));
  expect(open).toHaveBeenCalledWith(7);
});

test('shared viewer opens photo first and can edit title without editing species',async()=>{
  const changed=vi.fn();
  patch.mockResolvedValue({data:{...bird,title:'Breakfast'},response:new Response()} as never);
  render(<MantineProvider><ObservationDialog item={bird} onClose={vi.fn()} onChanged={changed} onUnauthorized={vi.fn()}/></MantineProvider>);
  expect(await screen.findByAltText('Morning jay')).toBeTruthy();
  expect(screen.getByRole('button',{name:'Favorite'})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Edit title'}));
  fireEvent.change(screen.getByRole('textbox',{name:'Observation title'}),{target:{value:'Breakfast'}});
  fireEvent.click(screen.getByRole('button',{name:'Save title'}));
  await screen.findByRole('button',{name:'Edit title'});
  expect(patch).toHaveBeenCalledWith('/api/journal/{oid}',expect.objectContaining({body:{reset_species:false,title:'Breakfast'}}));
  expect(changed).toHaveBeenCalledWith({...bird,title:'Breakfast'});
});

test('an observation without linked footage explains what is missing and preserves its details', async()=>{
  get.mockResolvedValue({data:{items:[],next_before:null},response:new Response()} as never);
  render(<MantineProvider><ObservationDialog item={{...bird,has_frame:false,photo_version:null}} onClose={vi.fn()} onChanged={vi.fn()} onUnauthorized={vi.fn()}/></MantineProvider>);
  expect(await screen.findByText('No linked video')).toBeTruthy();
  expect(screen.getByText('No photo available')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Play recording'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Video options'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Retry video'})).toBeNull();
  expect((screen.getByRole('button',{name:'Save photo'}) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByLabelText('Notes')).toBeTruthy();
});

test('failed recording keeps its photo and clearly offers retry and compatible quality',async()=>{
  vi.spyOn(HTMLMediaElement.prototype,'load').mockImplementation(()=>{});
  get.mockResolvedValue({data:{items:[],next_before:null},response:new Response()} as never);
  render(<MantineProvider><ObservationDialog item={{...bird,has_clip:true,preserved_clip:true}} onClose={vi.fn()} onChanged={vi.fn()} onUnauthorized={vi.fn()}/></MantineProvider>);
  const player=await screen.findByLabelText('Observation video') as HTMLVideoElement;
  Object.defineProperty(player,'error',{value:{code:3},configurable:true});
  fireEvent.error(player);
  expect(await screen.findByText('Recording unavailable')).toBeTruthy();
  expect(screen.getByText(/could not be decoded by your browser/)).toBeTruthy();
  expect(screen.getByAltText('Morning jay')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Play recording'})).toBeNull();
  expect(screen.getByRole('button',{name:'Try HD quality'})).toBeTruthy();
  fireEvent.error(screen.getByAltText('Morning jay'));
  expect(screen.getByText('Photo could not be loaded')).toBeTruthy();
  expect((screen.getByRole('button',{name:'Save photo'}) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Retry photo'}));
  expect(screen.getByAltText('Morning jay')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Retry video'}));
  expect(await screen.findByLabelText('Observation video')).not.toBe(player);
  expect(screen.queryByText('Recording unavailable')).toBeNull();
  expect(screen.getByText('Loading recording…')).toBeTruthy();
});

test('timeline zoom excludes outside events and clips intersecting tracks',()=>{
  const events=[
    {id:1,title:null,species:'Jay',observed_at:100,start:50,end:150},
    {id:2,title:null,species:'Jay',observed_at:250,start:150,end:350},
    {id:3,title:null,species:'Jay',observed_at:500,start:null,end:null},
    {id:4,title:null,species:'Jay',observed_at:900,start:800,end:1000},
  ];
  const rows=timelineLanes(events,200,600);
  expect(rows[0].entries.map(e=>e.event.id)).toEqual([2,3]);
  expect(rows[0].entries[0]).toMatchObject({a:200,b:350});
  expect(timelineLanes(events,1100,1200)).toEqual([]);
  expect(rows[0].entries[0].b-rows[0].entries[0].a).toBe(150);
  expect(rows[0].entries[1].hasInterval).toBe(false);
});

test('gallery opens an independent saved photograph and links to its observation',async()=>{
  const photo={id:21,observation_id:7,digest:'abc',source_key:'clip:5000',clip_offset:5,saved_at:1234,media_type:'image/jpeg',bytes:100,observed_at:1234,title:'Morning jay',species:'Jay'};
  get.mockImplementation(async path=>({data:path==='/api/counts'?[{species:'Jay',captures:1}]:{items:[photo,{...photo,id:22,title:'Evening jay'}],next_before:null},response:new Response()} as never));
  const open=vi.fn();
  render(<MantineProvider><GalleryPage onOpen={open} onUnauthorized={vi.fn()}/></MantineProvider>);
  fireEvent.click(await screen.findByRole('button',{name:'Open Morning jay 21'}));
  const full=within(await screen.findByRole('dialog')).getByRole('img',{name:'Morning jay'});
  expect(full.getAttribute('src')).toBe('/api/gallery/21/image');
  Object.defineProperty(full,'naturalWidth',{value:3840});
  Object.defineProperty(full,'naturalHeight',{value:2160});
  fireEvent.load(full);
  fireEvent.click(screen.getByRole('button',{name:'Zoom in'}));
  expect(full.style.transform).toContain('scale(1.5)');
  fireEvent.click(screen.getByRole('button',{name:'Fit photograph'}));
  expect(full.style.transform).toContain('scale(1)');
  const stage=screen.getByLabelText('Photo zoom and pan');
  Object.defineProperties(stage,{clientWidth:{value:800},clientHeight:{value:450}});
  vi.spyOn(stage,'getBoundingClientRect').mockReturnValue(new DOMRect(0,0,800,450));
  fireEvent.wheel(stage,{deltaY:-300,clientX:400,clientY:225});
  expect(full.style.transform).not.toContain('scale(1)');
  function pointer(type:string,id:number,x:number,y:number){
    const event=new Event(type,{bubbles:true,cancelable:true});
    Object.defineProperties(event,{pointerId:{value:id},pointerType:{value:'touch'},button:{value:0},clientX:{value:x},clientY:{value:y}});
    fireEvent(stage,event);
  }
  const zoomed=full.style.transform;
  pointer('pointerdown',1,400,225);pointer('pointermove',1,450,245);pointer('pointerup',1,450,245);
  expect(full.style.transform).not.toBe(zoomed);
  fireEvent.click(screen.getByRole('button',{name:'Fit photograph'}));
  pointer('pointerdown',1,360,225);pointer('pointerdown',2,440,225);
  pointer('pointermove',2,520,225);
  expect(full.style.transform).toContain('scale(2)');
  pointer('pointerup',1,360,225);pointer('pointerup',2,520,225);
  fireEvent.click(screen.getByRole('button',{name:'Fit photograph'}));
  expect(full.style.transform).toContain('scale(1)');
  expect(await screen.findByRole('button',{name:'Download'})).toBeTruthy();
  expect(screen.getByRole('button',{name:'Share'})).toBeTruthy();
  expect(screen.getByRole('button',{name:'Fullscreen'})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Next photograph'}));
  expect(await within(screen.getByRole('dialog')).findByRole('img',{name:'Evening jay'})).toBeTruthy();
  fireEvent.keyDown(window,{key:'ArrowLeft'});
  expect(await within(screen.getByRole('dialog')).findByRole('img',{name:'Morning jay'})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Open observation'}));
  expect(open).toHaveBeenCalledWith(7);
});

test('recording controls remain mounted while seeking; save a frame and edit cover explicitly',async()=>{
  vi.spyOn(HTMLMediaElement.prototype,'pause').mockImplementation(()=>{});
  vi.spyOn(HTMLMediaElement.prototype,'load').mockImplementation(()=>{});
  vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue({drawImage:()=>{}} as never);
  vi.spyOn(HTMLCanvasElement.prototype,'toDataURL').mockReturnValue('data:image/jpeg;base64,abc');
  const photo={id:21,observation_id:7,digest:'abc',source_key:'clip:12500',clip_offset:12.5,saved_at:1234,media_type:'image/jpeg',bytes:100,observed_at:1234,title:'Morning jay',species:'Jay'};
  get.mockImplementation(async path=>({data:path==='/api/journal/{oid}/filmstrip'?{previews:Array(8).fill('data:image/jpeg;base64,abc'),cadence:.1,duration:60}:path==='/api/journal/{oid}/video-track'?{duration:60,samples:[{offset:12.5,box:[.1,.2,.3,.4],estimated:false}]}:{items:[],next_before:null},response:new Response()} as never));
  const post=vi.mocked(api.POST);
  post.mockResolvedValue({data:photo,response:new Response()} as never);
  render(<MantineProvider><ObservationDialog item={{...bird,has_clip:true,preserved_clip:true}} onClose={vi.fn()} onChanged={vi.fn()} onUnauthorized={vi.fn()}/></MantineProvider>);
  const player=await screen.findByLabelText('Observation video') as HTMLVideoElement;
  expect(player.getAttribute('poster')).toContain('/photo');
  expect(player.getAttribute('src')).toBe('/api/journal/7/clip');
  const save=screen.getByRole('button',{name:'Save frame'}) as HTMLButtonElement;
  expect(save.disabled).toBe(true);
  const play=vi.spyOn(HTMLMediaElement.prototype,'play').mockResolvedValue(undefined);
  const playButton=screen.getByRole('button',{name:'Play recording'}) as HTMLButtonElement;
  expect(playButton.disabled).toBe(true);
  fireEvent.click(playButton);
  fireEvent.click(player);
  fireEvent.keyDown(player,{key:' ',code:'Space'});
  expect(play).not.toHaveBeenCalled();
  expect(screen.queryByRole('button',{name:'Save cover'})).toBeNull();
  expect(document.querySelectorAll('video')).toHaveLength(1);
  Object.defineProperties(player,{duration:{value:60},readyState:{value:2,configurable:true},paused:{value:true},seeking:{value:false,configurable:true},videoWidth:{value:1920},videoHeight:{value:1080}});
  fireEvent.loadedMetadata(player);
  fireEvent.loadedData(player);
  await waitFor(()=>expect(document.querySelectorAll('.frame-track-cell img')).toHaveLength(8));
  expect(document.querySelectorAll('video')).toHaveLength(1);
  const controls=screen.getByRole('group',{name:'Recording controls'});
  expect(playButton.disabled).toBe(false);
  fireEvent.click(player);
  expect(play).toHaveBeenCalledTimes(1);
  fireEvent.keyDown(player,{key:' ',code:'Space'});
  expect(play).toHaveBeenCalledTimes(2);
  fireEvent.keyDown(screen.getByLabelText('Notes'),{key:' ',code:'Space'});
  expect(play).toHaveBeenCalledTimes(2);
  expect(player.parentElement?.contains(controls)).toBe(true);
  expect(controls.contains(screen.getByRole('button',{name:'Play recording'}))).toBe(true);
  expect(controls.contains(screen.getByRole('button',{name:'Recording quality'}))).toBe(true);
  expect(player.parentElement?.contains(screen.getByRole('slider',{name:'Recording timeline'}))).toBe(false);
  expect(save.disabled).toBe(false);
  player.currentTime=12.5;
  fireEvent.seeking(player);
  expect(save.disabled).toBe(true);
  expect(playButton.disabled).toBe(true);
  fireEvent.click(player);
  fireEvent.keyDown(player,{key:' ',code:'Space'});
  expect(play).toHaveBeenCalledTimes(2);
  fireEvent.seeked(player);
  expect(playButton.disabled).toBe(false);
  expect(save.disabled).toBe(false);
  expect(screen.getByRole('button',{name:'Save frame'})).toBe(save);
  const pause=vi.mocked(HTMLMediaElement.prototype.pause);
  const calls=pause.mock.calls.length;
  const timeline=screen.getByRole('slider',{name:'Recording timeline'});
  fireEvent.timeUpdate(player);
  fireEvent.click(screen.getByRole('checkbox',{name:'Detection box'}));
  await screen.findByText('Detection box',{selector:'.video-detection-message'});
  expect(screen.getByLabelText('Observation video')).toBe(player);
  expect(screen.getByRole('slider',{name:'Recording timeline'})).toBe(timeline);
  expect(player.currentTime).toBe(12.5);
  expect(pause.mock.calls.length).toBe(calls);
  fireEvent.click(screen.getByRole('checkbox',{name:'Detection box'}));
  expect(screen.queryByText('Detection box',{selector:'.video-detection-message'})).toBeNull();
  fireEvent.click(save);
  await screen.findByRole('button',{name:'Saved to Gallery'});
  expect(post).toHaveBeenCalledWith('/api/journal/{oid}/gallery',expect.objectContaining({body:expect.objectContaining({source:'clip',clip_offset:12.5,jpeg:'abc'})}));
  expect(screen.getByText('Photo saved to Gallery')).toBeTruthy();
  expect(screen.getByText('1 saved photo')).toBeTruthy();
  expect(screen.getByRole('button',{name:/Go to saved photo/})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Next frame'}));
  expect(player.currentTime).toBeGreaterThan(12.5);
  fireEvent.seeked(player);
  expect(screen.getByText('1 saved photo')).toBeTruthy();
  expect(screen.getByRole('button',{name:/Go to saved photo/})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Change cover'}));
  const cover=screen.getByRole('button',{name:'Save cover'}) as HTMLButtonElement;
  fireEvent.seeking(player);
  expect(cover.disabled).toBe(true);
  fireEvent.seeked(player);
  expect(cover.disabled).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:'Cancel'}));
  await waitFor(()=>expect(screen.queryByRole('button',{name:'Save cover'})).toBeNull());
  post.mockReset();
});

test('guest observation offers viewing without personal or editing controls',async()=>{
  get.mockResolvedValue({data:{items:[],next_before:null},response:new Response()} as never);
  render(<MantineProvider><ObservationDialog readOnly canChooseCover={false} allowShare={false} item={{...bird,title:null,photo_version:null,note:'',favorite:false}} onClose={vi.fn()} onChanged={vi.fn()} onUnauthorized={vi.fn()}/></MantineProvider>);
  expect(await screen.findByRole('button',{name:'Close observation'})).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Favorite'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Edit title'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Save photo'})).toBeNull();
  expect(screen.queryByLabelText('Notes')).toBeNull();
  expect(screen.queryByText('Detection details')).toBeNull();
  expect(get).not.toHaveBeenCalledWith('/api/gallery',expect.anything());
});

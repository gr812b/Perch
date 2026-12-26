import { useEffect, useRef, useState } from 'react';
import { ActionIcon, Button, Group, Popover, Text, Title, Tooltip } from '@mantine/core';
import { IconFocus2, IconSun, IconSunOff } from '@tabler/icons-react';

import { api } from '../../api/client';
import { LIVE_DELAY, liveWindow, PlayerControls } from './PlayerControls';
import { expandMedia } from './MediaToolbar';
import { CameraTools } from './CameraTools';

type Connection = 'connecting' | 'live' | 'reconnecting';

const LIVE_CODECS = ['avc1.640033', 'avc1.64002A', 'avc1.640029', 'avc1.42001f'];

export function selectLiveMediaSource(standard?: typeof MediaSource, managed?: typeof MediaSource) {
  for (const [Media, isManaged] of [[managed, true], [standard, false]] as const) {
    if (Media && LIVE_CODECS.some(codec => Media.isTypeSupported('video/mp4; codecs="' + codec + '"'))) {
      return {Media, isManaged};
    }
  }
  return undefined;
}

/** Receive-only fMP4 player. Never sends source URLs or recorder commands. */
export function LivePlayer({guest=false}:{guest?:boolean;admin?:boolean}={}) {
  const ref = useRef<HTMLVideoElement>(null);
  const stage=useRef<HTMLDivElement>(null);
  const followLive=useRef(true);
  const userPaused=useRef(false);
  const [expanded,setExpanded]=useState(false);
  const failures = useRef(0);
  const previewStarted = useRef(performance.now());
  const [previewReady, setPreviewReady] = useState(false);
  const [connection, setConnection] = useState<Connection>('connecting');
  const [attempt, retry] = useState(0);
  const [fallback, setFallback] = useState(false);
  const [needsPlay, setNeedsPlay] = useState(false);
  const [quality,setQuality]=useState('original');
  const [qualities,setQualities]=useState(['original']);
  const [resolution,setResolution]=useState(0);
  const [awake,setAwake]=useState(true);
  const [wakeStatus,setWakeStatus]=useState(false);
  const [controlsVisible,setControlsVisible]=useState(true);
  const [playing,setPlaying]=useState(false);
  const [lensOpen,setLensOpen]=useState(false);
  const [qualityOpen,setQualityOpen]=useState(false);
  const hideTimer=useRef<number|undefined>(undefined);
  const revealTap=useRef(false);
  const pinned=connection!=='live'||!playing||lensOpen||qualityOpen;
  const pinnedRef=useRef(pinned);pinnedRef.current=pinned;
  function revealControls(){
    setControlsVisible(true);clearTimeout(hideTimer.current);
    if(!pinnedRef.current)hideTimer.current=window.setTimeout(()=>setControlsVisible(false),3000);
  }
  useEffect(()=>{revealControls();return()=>clearTimeout(hideTimer.current);},[pinned]);
  useEffect(()=>{
    const video=ref.current;
    if(!video||!navigator.wakeLock||!awake||connection!=='live')return;
    let disposed=false, pending=false, lock:WakeLockSentinel|undefined;
    function release(){const old=lock;lock=undefined;setWakeStatus(false);if(old&&!old.released)void old.release().catch(()=>{});}
    async function sync(){
      if(disposed||document.hidden||video!.paused||video!.ended){release();return;}
      if(pending||(lock&&!lock.released))return;
      pending=true;
      try{
        const next=await navigator.wakeLock.request('screen');
        if(disposed||document.hidden||video!.paused||video!.ended){void next.release().catch(()=>{});return;}
        lock=next;setWakeStatus(true);
        next.addEventListener('release',()=>{if(lock===next){lock=undefined;setWakeStatus(false);}},{once:true});
      }catch{if(!disposed)setWakeStatus(false);}
      finally{pending=false;}
    }
    const events=['playing','play','pause','ended'];
    events.forEach(e=>video.addEventListener(e,sync));document.addEventListener('visibilitychange',sync);
    void sync();
    return()=>{disposed=true;events.forEach(e=>video.removeEventListener(e,sync));document.removeEventListener('visibilitychange',sync);release();};
  },[awake,connection]);
  useEffect(()=>{
    let active=true;
    void Promise.resolve(api.GET('/api/live-qualities')).then(r=>{if(active&&r?.data?.includes('original'))setQualities(r.data);}).catch(()=>{});
    return()=>{active=false;};
  },[]);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const video: HTMLVideoElement = element;
    const selected = selectLiveMediaSource(window.MediaSource,
      (window as Window & {ManagedMediaSource?: typeof MediaSource}).ManagedMediaSource);
    const nativeHls = !!video.canPlayType('application/vnd.apple.mpegurl');
    const mseSupported = !!selected;
    // Prefer WebSocket MSE whenever supported, even if native HLS is also advertised.
    const useHls = !mseSupported || fallback;
    const mode = useHls ? 'HLS' : selected?.isManaged ? 'Managed MSE' : 'MSE';
    let disposed = false;
    let failed = false;
    let started = false;
    let retryTimer: number | undefined;
    let release = () => {};
    let lastTime = 0;
    let lastProgress = Date.now();
    setConnection(failures.current ? 'reconnecting' : 'connecting');
    setNeedsPlay(false);
    setResolution(0);
    followLive.current=true;
    userPaused.current=false;
    // Safari requires remote playback to be disabled for ManagedMediaSource
    // when there is no alternate AirPlay source. Leave HLS/ordinary MSE alone.
    video.disableRemotePlayback = !useHls && !!selected?.isManaged;
    // Set both the content attribute and the live property before attaching
    // media: WebKit evaluates muted inline autoplay during initialization.
    video.defaultMuted = true;
    video.muted = true;
    video.autoplay = true;
    video.playsInline = true;
    const startedAt = performance.now();
    const timing = (stage: string) => console.info('Perch live ' + mode + ' ' + stage + ':', Math.round(performance.now() - startedAt), 'ms');
    timing('connecting');

    let startup = window.setTimeout(() => fail('startup timeout'), 30000);
    function requestPlay() {
      if (disposed || failed || started || userPaused.current) return;
      video.muted = true;
      void video.play().catch(error => {
        if (disposed || failed || started || error?.name !== 'NotAllowedError') return;
        if (document.hidden) return;
        // A real policy denial can occur before any frame is decoded. Keep
        // this transport and offer a direct gesture immediately; readiness
        // events may still retry automatically if policy permits it later.
        clearTimeout(startup);
        setNeedsPlay(true);
      });
    }
    function visibleAgain() {
      if (!document.hidden) requestPlay();
    }
    function resumedByGesture() {
      if (disposed || failed || started) return;
      clearTimeout(startup);
      startup = window.setTimeout(() => fail('startup timeout'), 30000);
      setNeedsPlay(false);
    }
    const heartbeat = window.setInterval(() => {
      if (!started || video.paused || document.hidden) {
        lastProgress = Date.now();
        return;
      }
      if (video.currentTime !== lastTime) {
        lastTime = video.currentTime;
        lastProgress = Date.now();
      } else if (Date.now() - lastProgress > 20000) fail('playback stalled');
    }, 2000);

    function stop() {
      clearTimeout(startup);
      clearInterval(heartbeat);
      video.removeEventListener('loadeddata', requestPlay);
      video.removeEventListener('canplay', requestPlay);
      document.removeEventListener('visibilitychange', visibleAgain);
      video.onplaying = null;
      video.onerror = null;
      video.removeEventListener('play', resumedByGesture);
      release();
      video.pause();
      video.playbackRate = 1;
      video.srcObject = null;
      video.removeAttribute('src');
      video.disableRemotePlayback = false;
      video.load();
    }
    function fail(reason: string) {
      if (disposed || failed) return;
      failed = true;
      console.warn('Perch live ' + mode + ' failed:', reason);
      stop();
      previewStarted.current = performance.now();
      if (started) setPreviewReady(false);
      failures.current++;
      setNeedsPlay(false);
      setConnection('reconnecting');
      // A failed HLS session is disposable. Alternate transports when possible,
      // with bounded backoff, rather than giving up or reusing a broken session.
      retryTimer = window.setTimeout(() => {
        if (disposed) return;
        setFallback(mseSupported && !useHls);
        retry(x => x + 1);
      }, Math.min(10000, 1000 * 2 ** Math.min(failures.current - 1, 4)));
    }
    video.onplaying = () => {
      if (disposed || failed) return;
      const wasStarted=started;
      started = true;
      setResolution(video.videoHeight);
      setNeedsPlay(false);
      lastTime = video.currentTime;
      lastProgress = Date.now();
      clearTimeout(startup);
      failures.current = 0;
      setConnection('live');
      if(!wasStarted)timing('playing');
    };
    video.onerror = () => fail('video error ' + (video.error?.code ?? 'unknown'));
    video.addEventListener('play', resumedByGesture);
    video.addEventListener('loadeddata', requestPlay);
    video.addEventListener('canplay', requestPlay);
    document.addEventListener('visibilitychange', visibleAgain);

    if (useHls) {
      const url = '/api/live-hls/stream.m3u8'+(quality==='original'?'':'?quality='+quality);
      if (nativeHls) {
        video.src = url;
        requestPlay();
      } else {
        void import('hls.js').then(({default: Hls}) => {
          if (disposed || failed) return;
          if (!Hls.isSupported()) { fail('HLS unsupported'); return; }
          const hls = new Hls({liveSyncDurationCount: 3, maxBufferLength: 12, backBufferLength: 60});
          release = () => hls.destroy();
          hls.on(Hls.Events.ERROR, (_event, data) => {
            if (data.fatal) fail(data.type + ': ' + data.details);
          });
          hls.on(Hls.Events.MANIFEST_PARSED, () => { requestPlay(); });
          hls.attachMedia(video);
          hls.loadSource(url);
        }).catch(() => fail('HLS initialization'));
      }
    } else if (selected) {
      const {Media, isManaged} = selected;
      const media = new Media();
      const object = isManaged ? undefined : URL.createObjectURL(media);
      let ws: WebSocket | undefined;
      let buffer: SourceBuffer | undefined;
      let queue: ArrayBuffer[] = [];
      let bytes = 0;
      let firstBuffered = true;
      let firstPacket = true;
      release = () => {
        ws?.close();
        queue = [];
        if (object) URL.revokeObjectURL(object);
      };
      function drain() {
        if (!buffer || buffer.updating || failed || disposed) return;
        try {
          if (buffer.buffered.length) {
            const end = buffer.buffered.end(buffer.buffered.length - 1);
            const start = buffer.buffered.start(0);
            if (firstBuffered) {
              firstBuffered = false;
              timing('first buffered video');
              if (video.currentTime < start || video.currentTime >= end) video.currentTime = start;
              requestPlay();
            } else if (!video.paused && !video.seeking) {
              const lag = end - video.currentTime;
              // Prefer a few seconds of resilience to constant live-edge seeks.
              if (video.currentTime < start) video.currentTime = start;
              else if (followLive.current && lag > 8 && !queue.length) video.currentTime = Math.max(start, end - LIVE_DELAY);
              video.playbackRate = followLive.current && lag > 5 ? 1.03 : 1;
            }
            if (end - start > 65) { buffer.remove(start, end - 60); return; }
          }
          const next = queue.shift();
          if (next) { bytes -= next.byteLength; buffer.appendBuffer(next); }
        } catch { fail('SourceBuffer append'); }
      }
      media.addEventListener('sourceopen', () => {
        if (disposed || failed) return;
        const url = new URL('/api/live', window.location.href);
        if(quality!=='original')url.searchParams.set('quality',quality);
        url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
        ws = new WebSocket(url);
        ws.binaryType = 'arraybuffer';
        ws.onopen = () => timing('websocket open');
        ws.onmessage = event => {
          if (disposed || failed) return;
          try {
            if (typeof event.data === 'string') {
              const message = JSON.parse(event.data);
              if (buffer || message.type !== 'mse' || !Media.isTypeSupported(message.value)) {
                fail('unsupported MSE negotiation'); return;
              }
              timing('codec negotiated');
              buffer = media.addSourceBuffer(message.value);
              buffer.mode = 'segments';
              if (isManaged) media.duration = Infinity;
              buffer.addEventListener('updateend', drain);
              buffer.addEventListener('error', () => fail('SourceBuffer error'));
            } else if (event.data instanceof ArrayBuffer && buffer) {
              if (firstPacket) { firstPacket = false; timing('first media bytes'); }
              queue.push(event.data); bytes += event.data.byteLength;
              if (bytes > 24 * 1024 * 1024) { fail('buffer limit'); return; }
              drain();
            } else fail('unexpected relay message');
          } catch { fail('invalid MSE data'); }
        };
        ws.onerror = () => fail('WebSocket error');
        ws.onclose = event => fail('WebSocket closed (' + event.code + ')');
      }, {once: true});
      try {
        if (isManaged) video.srcObject = media;
        else if (object) video.src = object;
        requestPlay();
      } catch { fail('media attachment'); }
    }
    return () => {
      disposed = true;
      if (retryTimer !== undefined) clearTimeout(retryTimer);
      if (!failed) stop();
    };
  }, [attempt, fallback, quality]);
  function seekLive(at:number,follow:boolean){
    const v=ref.current;if(!v)return;
    const range=liveWindow(v);if(!range)return;
    followLive.current=follow;
    v.playbackRate=1;
    v.currentTime=Math.max(range.start,Math.min(range.edge,at));
    if(follow){userPaused.current=false;void v.play().catch(()=>{});}
  }
  function toggleLive(v:HTMLVideoElement){
    if(!v.paused&&!v.ended){
      followLive.current=false;userPaused.current=true;v.playbackRate=1;
    }else{
      userPaused.current=false;
      const range=liveWindow(v);
      if(range&&v.currentTime<range.start)v.currentTime=range.start;
    }
  }
  return <div className="live-player">
    <Group justify="space-between" mb="sm" wrap="nowrap">
      <Title order={3} size="h4">Camera</Title>
      <Group gap="xs">
        <Text size="xs" c={connection === 'live' ? 'red.4' : 'dimmed'} role="status" className="camera-status">
          <span className={'camera-dot ' + (connection === 'live' ? 'is-live' : '')}/>
          {connection === 'live' ? 'Live' : needsPlay ? 'Tap to play' : connection === 'connecting' ? 'Connecting' : 'Reconnecting video'}
        </Text>
        {needsPlay && <Button size="compact-xs" variant="light" onClick={() => {void ref.current?.play().catch(() => {});}}>Play video</Button>}
        {connection === 'reconnecting' && <Button size="compact-xs" variant="subtle" onClick={() => {failures.current = 0;setFallback(false);retry(x => x + 1);}}>Retry now</Button>}
      </Group>
    </Group>
    <div ref={stage} className={"live-stage"+(expanded?" media-expanded":"")}
      onPointerMove={revealControls} onPointerDown={e=>{revealTap.current=e.pointerType==='touch'&&!controlsVisible&&!pinned&&e.target===ref.current;revealControls();}} onPointerCancel={()=>{revealTap.current=false;}} onClickCapture={e=>{if(revealTap.current){revealTap.current=false;e.stopPropagation();}}} onFocusCapture={revealControls} onKeyDownCapture={revealControls}>

      <video className="live-frame" ref={ref} tabIndex={0} autoPlay muted playsInline aria-label="Live camera video" onPlay={()=>setPlaying(true)} onPlaying={()=>setPlaying(true)} onPause={()=>setPlaying(false)} onEnded={()=>setPlaying(false)} />
      {connection !== 'live' && <div className="live-preview" aria-hidden="true">
        <img src={'/api/preview?attempt=' + attempt} alt="" className={previewReady ? 'is-ready' : ''}
          onLoad={() => { setPreviewReady(true); console.info('Perch camera preview:', Math.round(performance.now() - previewStarted.current), 'ms'); }}
          onError={() => setPreviewReady(false)}/>
        {previewReady && <span>Camera snapshot</span>}
      </div>}
      <PlayerControls live hidden={!controlsVisible&&!pinned} onMenuChange={setQualityOpen} extras={<>
        {'wakeLock' in navigator&&<Tooltip label={awake?(wakeStatus?'Screen kept awake · tap to disable':'Keep awake enabled · waiting for playback'):'Keep screen awake'}><ActionIcon variant="transparent" aria-label="Keep screen awake" aria-pressed={awake} onClick={()=>setAwake(v=>!v)}>{awake?<IconSun size={19}/>:<IconSunOff size={19}/>}</ActionIcon></Tooltip>}
        {!guest&&<Popover opened={lensOpen} onChange={setLensOpen} position="top-end" width={300} withinPortal={false} shadow="lg" trapFocus>
          <Popover.Target><Tooltip label="Optical camera controls"><ActionIcon variant="transparent" aria-label="Camera controls" aria-expanded={lensOpen} onClick={()=>setLensOpen(v=>!v)}><IconFocus2 size={20}/></ActionIcon></Tooltip></Popover.Target>
          <Popover.Dropdown className="live-lens-popover">{lensOpen&&<CameraTools/>}</Popover.Dropdown>
        </Popover>}
      </>} audioAllowed={!guest} onLiveSeek={seekLive} onToggle={toggleLive} video={ref} quality={quality} qualities={qualities.map(value=>({value,label:(value==='original'?'Original':value.toUpperCase())+(value===quality&&resolution?' ('+resolution+'p)':'')}))}
        onQuality={next=>{if(next!==quality){failures.current=0;setFallback(false);setQuality(next);}}}
        onFullscreen={()=>{void expandMedia(stage.current).then(done=>{if(!done)setExpanded(v=>!v);});}}/>
    </div>
    {guest&&<Text size="xs" c="dimmed" mt="xs">Live audio unavailable for guests</Text>}
  </div>;
}

import { useEffect, useRef, useState } from 'react';
import { Button, Group, Text, Title } from '@mantine/core';

type Connection = 'connecting' | 'live' | 'reconnecting' | 'unavailable';

/** Minimal receive-only fMP4 player. No arbitrary source or commands are sent to the recorder. */
export function LivePlayer() {
  const ref = useRef<HTMLVideoElement>(null);
  const [connection, setConnection] = useState<Connection>('connecting');
  const [attempt, retry] = useState(0);
  const [fallback, setFallback] = useState(false);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const video: HTMLVideoElement = element;
    const Media = window.MediaSource;
    const nativeHls = !!video.canPlayType('application/vnd.apple.mpegurl');
    const mseSupported = !!Media && ['avc1.640033','avc1.64002A','avc1.640029','avc1.42001f'].some(codec => Media.isTypeSupported('video/mp4; codecs="'+codec+'"'));
    // Safari's native HLS does not depend on desktop MediaSource support.
    if (nativeHls || fallback || !mseSupported) {
      let disposed=false;
      let destroy=()=>{};
      setConnection('connecting');
      const failed=()=>{if(!disposed)setConnection('unavailable');};
      const timer=window.setTimeout(failed,25000);
      video.onplaying=()=>{clearTimeout(timer);setConnection('live');};
      video.onerror=failed;
      const url='/api/live-hls/stream.m3u8';
      if(nativeHls){
        video.src=url;
        void video.play().catch(()=>{});
      }else{
        void import('hls.js').then(({default:Hls})=>{
          if(disposed)return;
          if(!Hls.isSupported()){failed();return;}
          const hls=new Hls({liveSyncDurationCount:2,maxBufferLength:8,backBufferLength:10});
          destroy=()=>hls.destroy();
          hls.on(Hls.Events.ERROR,(_event,data)=>{if(data.fatal)failed();});
          hls.loadSource(url);
          hls.attachMedia(video);
          hls.on(Hls.Events.MANIFEST_PARSED,()=>{void video.play().catch(()=>{});});
        }).catch(failed);
      }
      return ()=>{
        disposed=true;clearTimeout(timer);destroy();video.onplaying=null;video.onerror=null;
        video.pause();video.removeAttribute('src');video.load();
      };
    }
    let disposed = false;
    let retries = 0;
    let cleanup: (() => void) | undefined;
    let timer: number | undefined;
    const connect = () => {
      if (disposed) return;
      setConnection(retries ? 'reconnecting' : 'connecting');
      const media = new Media();
      const object = URL.createObjectURL(media);
      let ws: WebSocket | undefined;
      let buffer: SourceBuffer | undefined;
      let queue: ArrayBuffer[] = [];
      let bytes = 0;
      let failed = false;
      let watchdog = window.setTimeout(() => fail(), 20000);
      let lastPacket = Date.now();
      let firstBuffered = true;
      const started = performance.now();
      const heartbeat = window.setInterval(() => {
        if (Date.now() - lastPacket > 20000) fail();
      }, 5000);
      const stop = () => {
        failed = true;
        clearTimeout(watchdog);
        clearInterval(heartbeat);
        ws?.close();
        queue = [];
        video.pause();
        video.playbackRate = 1;
        video.removeAttribute('src');
        video.load();
        URL.revokeObjectURL(object);
      };
      cleanup = stop;
      function fail() {
        if (failed || disposed) return;
        stop();
        if (++retries <= 4) {
          setConnection('reconnecting');
          timer = window.setTimeout(connect, Math.min(10000, 1000 * 2 ** retries));
        } else setFallback(true);
      }
      function drain() {
        if (!buffer || buffer.updating || failed || disposed) return;
        try {
          if (buffer.buffered.length) {
            const end = buffer.buffered.end(buffer.buffered.length - 1);
            const start = buffer.buffered.start(0);
            if (firstBuffered) {
              firstBuffered = false;
              // An fMP4 stream can start on a nonzero media timeline.
              if (video.currentTime < start || video.currentTime >= end) video.currentTime = start;
              void video.play().catch(() => {});
            } else if (!video.paused && !video.seeking) {
              const lag = end - video.currentTime;
              if (lag > 4) video.currentTime = Math.max(start, end - 1);
              video.playbackRate = lag > 1.8 ? 1.05 : 1;
            }
            // Keep a bounded rolling browser buffer, including if the viewer pauses.
            if (end - start > 60) { buffer.remove(start, end - 30); return; }
          }
          const next = queue.shift();
          if (next) { bytes -= next.byteLength; buffer.appendBuffer(next); }
        } catch { fail(); }
      }
      media.addEventListener('sourceopen', () => {
        if (disposed || failed) return;
        const url = new URL('/api/live', window.location.href);
        url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
        ws = new WebSocket(url);
        ws.binaryType = 'arraybuffer';
        ws.onmessage = event => {
          if (disposed || failed) return;
          lastPacket = Date.now();
          try {
            if (typeof event.data === 'string') {
              const message = JSON.parse(event.data);
              if (buffer || message.type !== 'mse' || !Media.isTypeSupported(message.value)) { fail(); return; }
              buffer = media.addSourceBuffer(message.value);
              buffer.mode = 'segments';
              buffer.addEventListener('updateend', drain);
              buffer.addEventListener('error', fail);
            } else if (event.data instanceof ArrayBuffer && buffer) {
              queue.push(event.data); bytes += event.data.byteLength;
              if (bytes > 24 * 1024 * 1024) { fail(); return; }
              drain();
            } else fail();
          } catch { fail(); }
        };
        ws.onerror = fail; ws.onclose = fail;
      }, { once: true });
      video.src = object;
      video.onplaying = () => {
        console.debug('Perch camera playing', Math.round(performance.now() - started), 'ms since connection attempt');
        clearTimeout(watchdog);
        retries = 0;
        setConnection('live');
      };
      video.onerror = fail;
      // Muted autoplay complies with normal browser autoplay rules; user can unmute.
      void video.play().catch(() => {});
    };
    connect();
    return () => {
      disposed = true;
      if (timer !== undefined) clearTimeout(timer);
      cleanup?.();
      video.onplaying = null;
      video.onerror = null;
    };
  }, [attempt, fallback]);
  return <div className="live-player">
    <Group justify="space-between" mb="sm" wrap="nowrap">
      <Title order={3} size="h4">Camera</Title>
      <Group gap="xs">
        <Text size="xs" c={connection === 'live' ? 'red.4' : 'dimmed'} role="status" className="camera-status">
          <span className={'camera-dot ' + (connection === 'live' ? 'is-live' : '')}/>
          {connection === 'live' ? 'Live' : connection === 'connecting' ? 'Connecting' : connection === 'reconnecting' ? 'Reconnecting' : 'Offline'}
        </Text>
        {connection === 'unavailable' && <Button size="compact-xs" variant="subtle" onClick={() => {setFallback(false);retry(x => x + 1);}}>Retry</Button>}
      </Group>
    </Group>
    <video className="live-frame" ref={ref} controls autoPlay muted playsInline poster="/api/preview" aria-label="Live camera video" />
  </div>;
}

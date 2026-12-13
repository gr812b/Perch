import { useEffect, useRef, useState } from 'react';
import { Button, Group, Text, Title } from '@mantine/core';

type Connection = 'connecting' | 'live' | 'reconnecting';

/** Receive-only fMP4 player. Never sends source URLs or recorder commands. */
export function LivePlayer() {
  const ref = useRef<HTMLVideoElement>(null);
  const failures = useRef(0);
  const previewStarted = useRef(performance.now());
  const [previewReady, setPreviewReady] = useState(false);
  const [connection, setConnection] = useState<Connection>('connecting');
  const [attempt, retry] = useState(0);
  const [fallback, setFallback] = useState(false);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const video: HTMLVideoElement = element;
    const Media = window.MediaSource;
    const nativeHls = !!video.canPlayType('application/vnd.apple.mpegurl');
    const mseSupported = !!Media && ['avc1.640033', 'avc1.64002A', 'avc1.640029', 'avc1.42001f'].some(
      codec => Media.isTypeSupported('video/mp4; codecs="' + codec + '"'));
    // Prefer WebSocket MSE whenever supported, even if native HLS is also advertised.
    const useHls = !mseSupported || fallback;
    const mode = useHls ? 'HLS' : 'MSE';
    let disposed = false;
    let failed = false;
    let started = false;
    let retryTimer: number | undefined;
    let release = () => {};
    let lastTime = 0;
    let lastProgress = Date.now();
    setConnection(failures.current ? 'reconnecting' : 'connecting');
    const startedAt = performance.now();
    const timing = (stage: string) => console.info('Perch live ' + mode + ' ' + stage + ':', Math.round(performance.now() - startedAt), 'ms');
    timing('connecting');

    const startup = window.setTimeout(() => fail('startup timeout'), 30000);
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
      video.onplaying = null;
      video.onerror = null;
      release();
      video.pause();
      video.playbackRate = 1;
      video.removeAttribute('src');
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
      started = true;
      lastTime = video.currentTime;
      lastProgress = Date.now();
      clearTimeout(startup);
      failures.current = 0;
      setConnection('live');
      timing('playing');
    };
    video.onerror = () => fail('video error ' + (video.error?.code ?? 'unknown'));

    if (useHls) {
      const url = '/api/live-hls/stream.m3u8';
      if (nativeHls) {
        video.src = url;
        void video.play().catch(() => {});
      } else {
        void import('hls.js').then(({default: Hls}) => {
          if (disposed || failed) return;
          if (!Hls.isSupported()) { fail('HLS unsupported'); return; }
          const hls = new Hls({liveSyncDurationCount: 2, maxBufferLength: 8, backBufferLength: 10});
          release = () => hls.destroy();
          hls.on(Hls.Events.ERROR, (_event, data) => {
            if (data.fatal) fail(data.type + ': ' + data.details);
          });
          hls.on(Hls.Events.MANIFEST_PARSED, () => { void video.play().catch(() => {}); });
          hls.attachMedia(video);
          hls.loadSource(url);
        }).catch(() => fail('HLS initialization'));
      }
    } else {
      const media = new Media();
      const object = URL.createObjectURL(media);
      let ws: WebSocket | undefined;
      let buffer: SourceBuffer | undefined;
      let queue: ArrayBuffer[] = [];
      let bytes = 0;
      let firstBuffered = true;
      let firstPacket = true;
      release = () => {
        ws?.close();
        queue = [];
        URL.revokeObjectURL(object);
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
              void video.play().catch(() => {});
            } else if (!video.paused && !video.seeking) {
              const lag = end - video.currentTime;
              if (lag > 2.5 && !queue.length) video.currentTime = Math.max(start, end - 0.5);
              video.playbackRate = lag > 1.5 ? 1.1 : 1;
            }
            if (end - start > 60) { buffer.remove(start, end - 30); return; }
          }
          const next = queue.shift();
          if (next) { bytes -= next.byteLength; buffer.appendBuffer(next); }
        } catch { fail('SourceBuffer append'); }
      }
      media.addEventListener('sourceopen', () => {
        if (disposed || failed) return;
        const url = new URL('/api/live', window.location.href);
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
      video.src = object;
      void video.play().catch(() => {});
    }
    return () => {
      disposed = true;
      if (retryTimer !== undefined) clearTimeout(retryTimer);
      if (!failed) stop();
    };
  }, [attempt, fallback]);
  return <div className="live-player">
    <Group justify="space-between" mb="sm" wrap="nowrap">
      <Title order={3} size="h4">Camera</Title>
      <Group gap="xs">
        <Text size="xs" c={connection === 'live' ? 'red.4' : 'dimmed'} role="status" className="camera-status">
          <span className={'camera-dot ' + (connection === 'live' ? 'is-live' : '')}/>
          {connection === 'live' ? 'Live' : connection === 'connecting' ? 'Connecting' : 'Reconnecting video'}
        </Text>
        {connection === 'reconnecting' && <Button size="compact-xs" variant="subtle" onClick={() => {failures.current = 0;setFallback(false);retry(x => x + 1);}}>Retry now</Button>}
      </Group>
    </Group>
    <div className="live-stage">
      <video className="live-frame" ref={ref} controls autoPlay muted playsInline aria-label="Live camera video" />
      {connection !== 'live' && <div className="live-preview" aria-hidden="true">
        <img src={'/api/preview?attempt=' + attempt} alt="" className={previewReady ? 'is-ready' : ''}
          onLoad={() => { setPreviewReady(true); console.info('Perch camera preview:', Math.round(performance.now() - previewStarted.current), 'ms'); }}
          onError={() => setPreviewReady(false)}/>
        {previewReady && <span>Camera snapshot</span>}
      </div>}
    </div>
  </div>;
}

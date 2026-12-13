import { useEffect, useRef, useState } from 'react';
import { Button, Group, Text, Title } from '@mantine/core';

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
export function LivePlayer() {
  const ref = useRef<HTMLVideoElement>(null);
  const failures = useRef(0);
  const previewStarted = useRef(performance.now());
  const [previewReady, setPreviewReady] = useState(false);
  const [connection, setConnection] = useState<Connection>('connecting');
  const [attempt, retry] = useState(0);
  const [fallback, setFallback] = useState(false);
  const [needsPlay, setNeedsPlay] = useState(false);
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
    let autoplayRetry: number | undefined;
    let readyDenials = 0;
    function requestPlay() {
      if (disposed || failed || started) return;
      // The initial play() request can be rejected before Safari has decoded
      // a frame. Never interpret that as a final autoplay-policy decision.
      const ready = video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA;
      video.muted = true;
      void video.play().catch(error => {
        if (disposed || failed || started || error?.name !== 'NotAllowedError') return;
        if (!ready || document.hidden) return;
        if (autoplayRetry !== undefined) return;
        if (++readyDenials < 2) {
          autoplayRetry = window.setTimeout(() => {
            autoplayRetry = undefined;
            requestPlay();
          }, 500);
        } else if (!useHls && nativeHls) {
          // Native HLS has a different autoplay/attachment path on Apple.
          fail('autoplay denied with ready media');
        } else {
          // Only a genuine, repeated policy denial on ready media may require
          // a gesture (for example Safari Low Power Mode).
          clearTimeout(startup);
          setNeedsPlay(true);
        }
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
      if (autoplayRetry !== undefined) clearTimeout(autoplayRetry);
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
      if (autoplayRetry !== undefined) clearTimeout(autoplayRetry);
      setNeedsPlay(false);
      lastTime = video.currentTime;
      lastProgress = Date.now();
      clearTimeout(startup);
      failures.current = 0;
      setConnection('live');
      timing('playing');
    };
    video.onerror = () => fail('video error ' + (video.error?.code ?? 'unknown'));
    video.addEventListener('play', resumedByGesture);
    video.addEventListener('loadeddata', requestPlay);
    video.addEventListener('canplay', requestPlay);
    document.addEventListener('visibilitychange', visibleAgain);

    if (useHls) {
      const url = '/api/live-hls/stream.m3u8';
      if (nativeHls) {
        video.src = url;
        requestPlay();
      } else {
        void import('hls.js').then(({default: Hls}) => {
          if (disposed || failed) return;
          if (!Hls.isSupported()) { fail('HLS unsupported'); return; }
          const hls = new Hls({liveSyncDurationCount: 2, maxBufferLength: 8, backBufferLength: 10});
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
  }, [attempt, fallback]);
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

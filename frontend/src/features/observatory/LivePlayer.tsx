import { useEffect, useRef, useState } from 'react';
import { Button, Group, Text } from '@mantine/core';

type Connection = 'connecting' | 'live' | 'reconnecting' | 'unavailable';

/** Minimal receive-only fMP4 player. No arbitrary source or commands are sent to the recorder. */
export function LivePlayer() {
  const ref = useRef<HTMLVideoElement>(null);
  const [connection, setConnection] = useState<Connection>('connecting');
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const video: HTMLVideoElement = element;
    const Media = window.MediaSource;
    if (!Media || !Media.isTypeSupported('video/mp4; codecs="avc1.640033,mp4a.40.2"')) {
      setConnection('unavailable');
      return;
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
        } else setConnection('unavailable');
      }
      function drain() {
        if (!buffer || buffer.updating || failed || disposed) return;
        try {
          if (buffer.buffered.length) {
            const end = buffer.buffered.end(buffer.buffered.length - 1);
            const start = buffer.buffered.start(0);
            if (!video.paused && end - video.currentTime > 8) video.currentTime = Math.max(start, end - 2);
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
  }, [attempt]);
  return <div className="live-player">
    <video className="live-frame" ref={ref} controls autoPlay muted playsInline aria-label="Live camera video" />
    <Group justify="space-between" mt="xs" align="center">
    <Text size="xs" c="dimmed" role="status">{connection === 'live' ? 'Live · unmute for sound' :
      connection === 'connecting' ? 'Connecting to camera…' :
      connection === 'reconnecting' ? 'Camera disconnected; reconnecting…' :
      'Live video unavailable in this browser or the camera is offline.'}</Text>
    {connection === 'unavailable' && <Button size="compact-xs" variant="subtle" onClick={() => retry(x => x + 1)}>Retry</Button>}
    </Group>
  </div>;
}

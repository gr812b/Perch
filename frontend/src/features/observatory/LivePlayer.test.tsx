import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, test, vi } from 'vitest';
import { LivePlayer } from './LivePlayer';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test('native HLS recovers from a failed session without declaring the camera offline', () => {
  vi.useFakeTimers();
  vi.stubGlobal('MediaSource', undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockReturnValue('maybe');
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
  const {container} = render(<MantineProvider><LivePlayer/></MantineProvider>);
  const preview = container.querySelector<HTMLImageElement>('.live-preview img')!;
  expect(preview.getAttribute('src')).toBe('/api/preview?attempt=0');
  fireEvent.load(preview);
  expect(screen.getByText('Camera snapshot')).toBeTruthy();
  const video = screen.getByLabelText('Live camera video') as HTMLVideoElement;
  expect(video.getAttribute('src')).toBe('/api/live-hls/stream.m3u8');
  fireEvent.error(video);
  expect(screen.getByRole('status').textContent).toContain('Reconnecting video');
  expect(video.hasAttribute('src')).toBe(false);
  act(() => { vi.advanceTimersByTime(1000); });
  expect(video.getAttribute('src')).toBe('/api/live-hls/stream.m3u8');
  fireEvent.playing(video);
  expect(screen.getByRole('status').textContent).toContain('Live');
  expect(screen.queryByText('Retry now')).toBeNull();
  expect(container.querySelector('.live-preview')).toBeNull();
});

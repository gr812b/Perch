import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, test, vi } from 'vitest';
import { LivePlayer, selectLiveMediaSource } from './LivePlayer';

vi.mock('../../api/client',()=>({api:{GET:vi.fn().mockResolvedValue({data:['original'],response:new Response()})}}));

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
  const controls=screen.getByRole('group',{name:'Live video controls'});
  expect(video.parentElement?.contains(controls)).toBe(true);
  expect(controls.contains(screen.getByRole('button',{name:'Live quality'}))).toBe(true);
  fireEvent.error(video);
  expect(screen.getByRole('status').textContent).toContain('Reconnecting video');
  expect(video.hasAttribute('src')).toBe(false);
  act(() => { vi.advanceTimersByTime(1000); });
  expect(video.getAttribute('src')).toBe('/api/live-hls/stream.m3u8');
  fireEvent.playing(video);
  expect(screen.getByRole('status').textContent).toContain('Live');
  expect(screen.queryByText('Retry now')).toBeNull();
  expect(container.querySelector('.live-preview')).toBeNull();
  act(()=>vi.advanceTimersByTime(3100));
  expect(controls.classList.contains('player-controls-hidden')).toBe(true);
  fireEvent.timeUpdate(video);
  expect(controls.classList.contains('player-controls-hidden')).toBe(true);
  fireEvent.pointerMove(video);
  expect(controls.classList.contains('player-controls-hidden')).toBe(false);
});


test('iPhone uses managed MSE and Android/desktop retain standard MSE', () => {
  const supported = class { static isTypeSupported() { return true; } } as unknown as typeof MediaSource;
  const unsupported = class { static isTypeSupported() { return false; } } as unknown as typeof MediaSource;
  const managed = class { static isTypeSupported() { return true; } } as unknown as typeof MediaSource;
  expect(selectLiveMediaSource(undefined, managed)).toEqual({Media: managed, isManaged: true});
  expect(selectLiveMediaSource(supported, undefined)).toEqual({Media: supported, isManaged: false});
  expect(selectLiveMediaSource(supported, unsupported)).toEqual({Media: supported, isManaged: false});
  expect(selectLiveMediaSource(undefined, undefined)).toBeUndefined();
});

test('managed MSE attaches to srcObject with remote playback disabled and cleans up', () => {
  const managed = class extends EventTarget {
    static isTypeSupported() { return true; }
  };
  vi.stubGlobal('ManagedMediaSource', managed);
  vi.stubGlobal('MediaSource', undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockReturnValue('maybe');
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
  const {unmount} = render(<MantineProvider><LivePlayer/></MantineProvider>);
  const video = screen.getByLabelText('Live camera video') as HTMLVideoElement;
  expect(video.srcObject).toBeInstanceOf(managed);
  expect(video.disableRemotePlayback).toBe(true);
  expect(video.playsInline).toBe(true);
  unmount();
  expect(video.srcObject).toBeNull();
  expect(video.disableRemotePlayback).toBe(false);
});


test('autoplay denial immediately offers a gesture even before a frame is decoded', async () => {
  vi.useFakeTimers();
  vi.stubGlobal('MediaSource', undefined);
  vi.stubGlobal('ManagedMediaSource', undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockReturnValue('maybe');
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  const play = vi.spyOn(HTMLMediaElement.prototype, 'play')
    .mockRejectedValueOnce(new DOMException('Autoplay blocked', 'NotAllowedError'))
    .mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
  render(<MantineProvider><LivePlayer/></MantineProvider>);
  const video = screen.getByLabelText('Live camera video') as HTMLVideoElement;
  await act(async () => {});
  expect(screen.getByRole('status').textContent).toBe('Tap to play');
  expect(video.defaultMuted && video.muted && video.autoplay && video.playsInline).toBe(true);
  await act(async () => { await vi.advanceTimersByTimeAsync(31000); });
  expect(screen.getByRole('status').textContent).toBe('Tap to play');
  expect(video.getAttribute('src')).toBe('/api/live-hls/stream.m3u8');
  fireEvent.click(screen.getByRole('button', {name: 'Play video'}));
  expect(play).toHaveBeenCalledTimes(2);
  fireEvent.play(video);
  fireEvent.playing(video);
  expect(screen.getByRole('status').textContent).toBe('Live');
  expect(screen.queryByRole('button', {name: 'Play video'})).toBeNull();
});

test('readiness retries autoplay without requiring a gesture if policy permits', async () => {
  vi.stubGlobal('MediaSource', undefined);
  vi.stubGlobal('ManagedMediaSource', undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockReturnValue('maybe');
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  const play = vi.spyOn(HTMLMediaElement.prototype, 'play')
    .mockRejectedValueOnce(new DOMException('Autoplay blocked', 'NotAllowedError'))
    .mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
  render(<MantineProvider><LivePlayer/></MantineProvider>);
  const video = screen.getByLabelText('Live camera video');
  await act(async () => {});
  expect(screen.getByRole('button', {name: 'Play video'})).toBeTruthy();
  fireEvent.canPlay(video);
  expect(play).toHaveBeenCalledTimes(2);
  fireEvent.playing(video);
  expect(screen.getByRole('status').textContent).toBe('Live');
  expect(screen.queryByRole('button', {name: 'Play video'})).toBeNull();
});

test('live rewind seeks within available history and returns to the safe live edge', () => {
  vi.useFakeTimers();
  vi.stubGlobal('MediaSource',undefined);
  vi.stubGlobal('ManagedMediaSource',undefined);
  vi.spyOn(HTMLMediaElement.prototype,'canPlayType').mockReturnValue('maybe');
  const play=vi.spyOn(HTMLMediaElement.prototype,'play').mockResolvedValue(undefined);
  const pause=vi.spyOn(HTMLMediaElement.prototype,'pause').mockImplementation(()=>{});
  vi.spyOn(HTMLMediaElement.prototype,'load').mockImplementation(()=>{});
  render(<MantineProvider><LivePlayer/></MantineProvider>);
  const video=screen.getByLabelText('Live camera video') as HTMLVideoElement;
  const range={length:1,start:()=>10,end:()=>70};
  let paused=false;
  Object.defineProperties(video,{buffered:{value:range},seekable:{value:range},paused:{get:()=>paused}});
  video.currentTime=66.5;
  fireEvent.playing(video);
  act(()=>vi.advanceTimersByTime(250));
  const slider=screen.getByRole('slider',{name:'Live rewind timeline'}) as HTMLInputElement;
  expect(slider.disabled).toBe(false);
  expect(Number(slider.min)).toBe(10);
  expect(Number(slider.max)).toBe(66.5);
  fireEvent.change(slider,{target:{value:'30'}});
  expect(video.currentTime).toBe(30);
  expect(video.playbackRate).toBe(1);
  expect(screen.getByLabelText('Time behind live').textContent).toBe('-0:36');
  fireEvent.click(video);
  expect(pause).toHaveBeenCalled();
  paused=true;
  fireEvent.pause(video);
  play.mockClear();
  fireEvent.keyDown(video,{key:' ',code:'Space'});
  expect(play).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button',{name:'Return to live'}));
  expect(video.currentTime).toBe(66.5);
  expect(play).toHaveBeenCalledTimes(2);
});

test('guest receives no live audio control or privileged camera tools', () => {
  vi.stubGlobal('MediaSource', undefined);
  vi.spyOn(HTMLMediaElement.prototype,'canPlayType').mockReturnValue('maybe');
  vi.spyOn(HTMLMediaElement.prototype,'play').mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype,'pause').mockImplementation(()=>{});
  vi.spyOn(HTMLMediaElement.prototype,'load').mockImplementation(()=>{});
  render(<MantineProvider><LivePlayer guest/></MantineProvider>);
  expect(screen.queryByRole('button',{name:'Unmute live video'})).toBeNull();
  expect(screen.queryByText('Camera controls')).toBeNull();
  expect(screen.queryByText('Detection debug')).toBeNull();
  expect(screen.getByText('Live audio unavailable for guests')).toBeTruthy();
});

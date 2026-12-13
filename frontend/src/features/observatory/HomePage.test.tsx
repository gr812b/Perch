import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, test, vi } from 'vitest';
import { api } from '../../api/client';
import { HomePage, observationWindow } from './HomePage';

vi.mock('../../api/client', () => ({api: {GET: vi.fn()}}));
vi.mock('./LivePlayer', () => ({LivePlayer: () => <video aria-label="Live camera video"/>}));
const get = vi.mocked(api.GET);
afterEach(() => { cleanup(); get.mockReset(); });

test('range changes fetch real summaries; changing layout preserves the camera node', async () => {
  const summary = {captures: 42, species: 3, favorites: 1, activity:[1, 41], recent: [], saved: []};
  get.mockResolvedValue({data: summary, response: new Response()} as never);
  const props = {onOpen: vi.fn(), onBrowse: vi.fn(), onUnauthorized: vi.fn(), revision: 0};
  const {rerender} = render(<MantineProvider><HomePage {...props} layout="split"/></MantineProvider>);
  expect(await screen.findByText('42')).toBeTruthy();
  const video = screen.getByLabelText('Live camera video');
  fireEvent.click(screen.getByText('Week', {exact: true}));
  expect(await screen.findByText('42')).toBeTruthy();
  expect(get).toHaveBeenLastCalledWith('/api/home', {params: {query: expect.objectContaining({buckets: 28})}});
  rerender(<MantineProvider><HomePage {...props} layout="gallery"/></MantineProvider>);
  expect(screen.getByLabelText('Live camera video')).toBe(video);
  expect(video.closest('.home-layout-gallery')).toBeTruthy();
  expect(get).toHaveBeenCalledTimes(2);
  rerender(<MantineProvider><HomePage {...props} layout="gallery" suspendLive/></MantineProvider>);
  expect(screen.queryByLabelText('Live camera video')).toBeNull();
  rerender(<MantineProvider><HomePage {...props} layout="gallery"/></MantineProvider>);
  expect(screen.getByLabelText('Live camera video')).toBeTruthy();
});

test('local Today begins at midnight and week is a rolling seven days', () => {
  const now = new Date(2026, 11, 10, 18, 30);
  expect(observationWindow('today', now).start).toBe(new Date(2026, 11, 10).getTime()/1000);
  const week = observationWindow('week', now);
  expect(week.end - week.start).toBe(7 * 86400);
});

test('guest home omits favorites metrics and collection',async()=>{
  get.mockResolvedValue({data:{captures:42,species:3,favorites:0,activity:[1,41],recent:[],saved:[]},response:new Response()} as never);
  render(<MantineProvider><HomePage readOnly layout="split" onOpen={vi.fn()} onBrowse={vi.fn()} onUnauthorized={vi.fn()} revision={0}/></MantineProvider>);
  expect(await screen.findByText('42')).toBeTruthy();
  expect(screen.queryByText('Favorites')).toBeNull();
});

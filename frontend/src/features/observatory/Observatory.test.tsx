import { cleanup, render, screen } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, test, vi } from 'vitest';
import { api } from '../../api/client';
import { Observatory } from './Observatory';

vi.mock('../../api/client',()=>({api:{GET:vi.fn(),POST:vi.fn(),DELETE:vi.fn()}}));
vi.mock('./HomePage',()=>({HomePage:()=> <div>Home ready</div>}));
vi.mock('./ObservationDialog',()=>({ObservationDialog:()=>null}));

afterEach(()=>{cleanup();vi.mocked(api.GET).mockReset();});

test.each(['owner','admin','guest'] as const)('dedication is visible only to Dad: %s',async role=>{
  vi.mocked(api.GET).mockResolvedValue({data:{authenticated:true,configured:true,role,sharing_allowed:false},response:new Response()} as never);
  render(<MantineProvider><Observatory/></MantineProvider>);
  await screen.findByText('Home ready');
  expect(!!screen.queryByText(/Made for Dad, by Kai/)).toBe(role==='owner');
  expect(!!screen.queryByText(/Christmas 2026/)).toBe(role==='owner');
  expect(!!screen.queryByText('Diagnostics')).toBe(role==='admin');
});

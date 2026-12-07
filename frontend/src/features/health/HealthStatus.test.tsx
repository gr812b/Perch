import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { api } from '../../api/client';
import { HealthStatus } from './HealthStatus';

// Only mock the network boundary. The actual nginx → FastAPI path is covered
// separately by the container smoke test before publication.
vi.mock('../../api/client', () => ({ api: { GET: vi.fn() } }));
const get = vi.mocked(api.GET);

beforeEach(() => { get.mockReset(); });
afterEach(() => { cleanup(); });

function mount() {
  render(<MantineProvider><HealthStatus /></MantineProvider>);
}

function success() {
  return { data: { status: 'ok', service: 'api' }, error: undefined, response: new Response() };
}

test('displays a successful API response', async () => {
  get.mockResolvedValueOnce(success() as never);
  mount();
  expect((await screen.findByText('Connected to api')).textContent).toBe('Connected to api');
  expect(get).toHaveBeenCalledOnce();
});

test('reports a failed request and recovers on retry', async () => {
  get.mockRejectedValueOnce(new Error('Network unavailable'))
    .mockResolvedValueOnce(success() as never);
  mount();
  expect((await screen.findByRole('alert')).textContent).toContain('Network unavailable');
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect((await screen.findByText('Connected to api')).textContent).toBe('Connected to api');
  expect(get).toHaveBeenCalledTimes(2);
});

import { Badge, Button, Group, Paper, Stack, Text } from '@mantine/core';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../../api/client';

type State =
  | { kind: 'loading' }
  | { kind: 'ready'; service: string }
  | { kind: 'error'; message: string };

/** API data is inferred from the FastAPI-generated `paths`, never copied by hand. */
export function HealthStatus() {
  const [state, setState] = useState<State>({ kind: 'loading' });

  const refresh = useCallback(async () => {
    setState({ kind: 'loading' });
    try {
      const { data, error, response } = await api.GET('/api/health');
      if (error || !data || data.status !== 'ok') {
        setState({ kind: 'error', message: `API check failed (HTTP ${response.status})` });
        return;
      }
      setState({ kind: 'ready', service: data.service });
    } catch (cause) {
      setState({ kind: 'error', message: cause instanceof Error ? cause.message : 'Unable to reach API' });
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  return (
    <Paper withBorder radius="md" p="md">
      <Stack gap="sm">
        <Group justify="space-between" align="center">
          <Text fw={600}>API connection</Text>
          <Badge color={state.kind === 'ready' ? 'green' : state.kind === 'error' ? 'red' : 'gray'}>
            {state.kind}
          </Badge>
        </Group>
        {state.kind === 'ready' && <Text role="status">Connected to {state.service}</Text>}
        {state.kind === 'loading' && <Text role="status">Checking connection…</Text>}
        {state.kind === 'error' && <Text role="alert">{state.message}</Text>}
        <Group>
          <Button variant="light" size="xs" onClick={() => void refresh()} disabled={state.kind === 'loading'}>
            {state.kind === 'error' ? 'Retry' : 'Check again'}
          </Button>
        </Group>
      </Stack>
    </Paper>
  );
}

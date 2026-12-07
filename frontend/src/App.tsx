import { Container, Stack, Text, Title } from '@mantine/core';
import { HealthStatus } from './features/health/HealthStatus';

export default function App() {
  return (
    <Container size="sm" py="lg">
      <Stack gap="md">
        <Title order={1}>New Project</Title>
        <Text c="dimmed">A small typed React/FastAPI starting point.</Text>
        <HealthStatus />
      </Stack>
    </Container>
  );
}

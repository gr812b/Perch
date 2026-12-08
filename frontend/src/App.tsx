import { Container, Stack, Text, Title } from '@mantine/core';
import { HealthStatus } from './features/health/HealthStatus';

export default function App() {
  return (
    <Container size="sm" py="lg">
      <Stack gap="md">
        <Title order={1}>Perch</Title>
        <Text c="dimmed">Backyard bird observatory. Camera monitoring and sightings are not configured yet.</Text>
        <HealthStatus />
      </Stack>
    </Container>
  );
}

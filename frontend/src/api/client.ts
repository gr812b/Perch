import createClient from 'openapi-fetch';
import type { paths } from './generated/schema';

// Same-origin in production; Vite proxies /api/* during development.
export const api = createClient<paths>({ baseUrl: '' });

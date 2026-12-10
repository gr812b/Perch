import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', 'DEV_');
  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: env.DEV_API_URL || 'http://127.0.0.1:8000',
          changeOrigin: false,
          ws: true,
        },
      },
    },
  };
});

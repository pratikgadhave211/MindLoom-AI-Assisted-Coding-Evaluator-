import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Set MINDLOOM_GATEWAY=0 only when directly debugging FastAPI locally.
const useGateway = process.env.MINDLOOM_GATEWAY !== '0';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/agent-api': {
        target: useGateway ? 'http://127.0.0.1:18000' : 'http://127.0.0.1:8000',
        ws: true,
        rewrite: path => useGateway ? path : path.replace(/^\/agent-api/, '')
      },
      '/api': 'http://localhost:3001',
      '/ws': {
        target: 'ws://localhost:3001',
        ws: true
      }
    }
  }
});

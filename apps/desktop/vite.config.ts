import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import fs from 'fs';
import path from 'path';
import os from 'os';

function getSessionToken(): string | null {
  try {
    const tokenPath = path.join(os.homedir(), 'Library', 'Application Support', 'PracticeGO', '.session_token');
    if (fs.existsSync(tokenPath)) {
      return fs.readFileSync(tokenPath, 'utf8').trim();
    }
  } catch (err) {
    console.warn('[Vite Proxy] Could not read .session_token:', err);
  }
  return null;
}

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    host: '127.0.0.1',
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on('proxyReq', (proxyReq) => {
            const token = getSessionToken();
            if (token) {
              proxyReq.setHeader('Authorization', `Bearer ${token}`);
            }
          });
        }
      }
    }
  }
});



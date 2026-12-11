import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const lancertCert = 'C:/Users/DELL UZER/AppData/Roaming/lancert/certs/ancient-fox.lancert.dev/fullchain.pem';
const lancertKey = 'C:/Users/DELL UZER/AppData/Roaming/lancert/certs/ancient-fox.lancert.dev/privkey.pem';
const localCert = path.resolve(__dirname, 'cert.pem');
const localKey = path.resolve(__dirname, 'key.pem');

const certPath = fs.existsSync(lancertCert) ? lancertCert : (fs.existsSync(localCert) ? localCert : null);
const keyPath = fs.existsSync(lancertKey) ? lancertKey : (fs.existsSync(localKey) ? localKey : null);
const hasCerts = Boolean(certPath && keyPath);

const httpsConfig = hasCerts
  ? {
      cert: fs.readFileSync(certPath),
      key: fs.readFileSync(keyPath),
    }
  : false;


export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    https: httpsConfig,
    proxy: {
      '/auth': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/meetings': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/projects': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/dashboard': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/ai': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/decisions': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/reset': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  preview: {
    host: '0.0.0.0',
    port: 5173,
    https: httpsConfig,
    proxy: {
      '/auth': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/meetings': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/projects': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/dashboard': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/ai': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/decisions': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/reset': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});


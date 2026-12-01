import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
// In services mode Vercel routes /api to our runtime proxy and injects APP_URL
// there. Keep this fallback only for the standalone local FastAPI/Vite workflow.
export default defineConfig({ plugins: [react()], server: {
  proxy: process.env.VERCEL === '1' ? undefined : { '/api': 'http://127.0.0.1:8000' },
} });

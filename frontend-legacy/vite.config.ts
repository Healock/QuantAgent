import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://127.0.0.1:7800", ws: true } } },
  preview: { proxy: { "/api": { target: "http://127.0.0.1:7800", ws: true } } },
  resolve: {
    alias: {
      'react-transition-group/TransitionGroupContext': 'react-transition-group/cjs/TransitionGroupContext.js',
    },
  },
  ssr: {
    noExternal: ['@mui/material', '@mui/icons-material', 'react-transition-group'],
  },
  test: {
    server: {
      deps: {
        inline: ['@mui/material', '@mui/icons-material', 'react-transition-group'],
      },
    },
  },
  build: {
    // Keep the static build output in frontend-legacy/dist for the FastAPI mount.
    outDir: 'dist',
    emptyOutDir: true,
  },
});

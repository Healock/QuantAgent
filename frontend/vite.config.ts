import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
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
    // Keep the static build output in frontend/dist for the FastAPI mount.
    outDir: 'dist',
    emptyOutDir: true,
  },
});

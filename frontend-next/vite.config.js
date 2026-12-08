import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from 'tailwindcss';
import tailwind from './tailwind.config.js';

const proxy = { '/api': { target: 'http://127.0.0.1:7800', ws: true } };

export default defineConfig({
  plugins: [react()],
  css: { postcss: { plugins: [tailwindcss(tailwind)] } },
  server: { proxy },
  preview: { proxy },
});

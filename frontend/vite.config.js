import { defineConfig } from 'vite';

export default defineConfig({
  root: '.',
  base: '/static/',
  build: {
    outDir: '../dist/static',
    emptyOutDir: true,
    sourcemap: false,          // never expose source maps in production
    minify: 'terser',
    terserOptions: {
      compress: { drop_console: true, drop_debugger: true },
      mangle: true,
    },
    rollupOptions: {
      input: { main: './index.html' },
      output: {
        // content-addressable filenames for cache busting
        entryFileNames:   'js/[name].[hash].js',
        chunkFileNames:   'js/[name].[hash].js',
        assetFileNames:   'assets/[name].[hash][extname]',
      },
    },
  },
  // Ensures no env vars are inlined unless explicitly whitelisted
  // (VITE_ prefix required — never expose ANTHROPIC_API_KEY etc.)
  envPrefix: 'VITE_PUBLIC_',
});

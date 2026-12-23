import { defineConfig } from 'vite'
export default defineConfig({
  root: 'ui', base: '/', build: { outDir: '../dist', emptyOutDir: true, target: 'chrome140', chunkSizeWarningLimit: 4000, assetsInlineLimit: 0 },
})

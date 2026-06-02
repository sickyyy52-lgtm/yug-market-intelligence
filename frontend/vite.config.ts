import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'
import path from 'path'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const proxyTarget = (env.YUG_API_PROXY_TARGET || 'http://127.0.0.1:8000').replace(/\/$/, '')
  const proxyWsTarget = proxyTarget.replace(/^http/, 'ws')
  const isDev = mode === 'development'

  return {
    plugins: [
      react(),
      !isDev && VitePWA({
        strategies: 'injectManifest',
        srcDir: 'src',
        filename: 'sw.ts',
        registerType: 'autoUpdate',
        includeAssets: ['icons/*.png'],
        manifest: {
          name: 'YUG â€” Market Clarity',
          short_name: 'Yug',
          description: 'Decision-first market clarity for NIFTY, BANKNIFTY, SENSEX',
          theme_color: '#123B6D',
          background_color: '#F7F9FC',
          display: 'standalone',
          orientation: 'portrait',
          start_url: '/',
          icons: [
            { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
            { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
            { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
          ],
        },
        injectManifest: {
          globPatterns: ['**/*.{js,css,html,ico,png,svg}'],
        },
      }),
    ].filter(Boolean),
    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src'),
      },
    },
    server: {
      port: 5173,
      proxy: {
        '/api': { target: proxyTarget, changeOrigin: true },
        '/ws': { target: proxyWsTarget, ws: true },
      },
    },
  }
})

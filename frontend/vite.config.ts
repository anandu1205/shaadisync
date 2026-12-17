import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({mode}) => ({
  server: {
    proxy: {'/v1': loadEnv(mode, '.', 'SHAADISYNC_').SHAADISYNC_API_PROXY || 'http://127.0.0.1:8000'},
  },
}))

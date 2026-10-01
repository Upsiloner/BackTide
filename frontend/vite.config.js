import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import pythonRunner from './plugins/pythonRunner.js'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [vue(), pythonRunner()],
  server: {
    port: 5173,
    host: true,
    open: true,
  },
})

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

// Cloudflare Tunnel 測試用；綁正式網域後，把正式網域加進來，
// 並可移除 '.trycloudflare.com'
const allowedHosts = ['.trycloudflare.com']

const proxy = {
  '/api': {
    target: 'http://127.0.0.1:8000',   // 明確 IPv4，避免 Windows 11 解析成 ::1
    changeOrigin: true,
  },
  '/kg-files': {
    target: 'http://127.0.0.1:8000',   // 知識圖譜靜態輸出目錄
    changeOrigin: true,
  },
  '/docs-static': {
    target: 'http://127.0.0.1:8000',   // portal/docs/ 靜態說明文件
    changeOrigin: true,
  },
}

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5300,
    strictPort: true,
    allowedHosts,
    proxy,
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
    strictPort: true,
    allowedHosts,
    proxy,
  },
})

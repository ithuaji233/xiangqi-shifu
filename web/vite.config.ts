import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, type Plugin } from 'vite';
import vue from '@vitejs/plugin-vue';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const VENDOR_DIR = path.resolve(ROOT, 'vendor');

const MIME: Record<string, string> = {
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.md': 'text/plain; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.svg': 'image/svg+xml',
};

/** 开发/预览期把 /vendor/* 指到 web/vendor，构建后把整个 vendor 目录拷进 dist。 */
function vendorPlugin(): Plugin {
  let outDir = path.resolve(ROOT, 'dist');
  const middleware = (req: any, res: any, next: () => void) => {
    const url = String(req.url || '').split('?')[0];
    if (!url.startsWith('/vendor/')) return next();
    const rel = decodeURIComponent(url.slice('/vendor/'.length));
    const file = path.resolve(VENDOR_DIR, rel);
    if (!file.startsWith(VENDOR_DIR + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      return next();
    }
    res.statusCode = 200;
    res.setHeader('Content-Type', MIME[path.extname(file).toLowerCase()] || 'application/octet-stream');
    res.setHeader('Cache-Control', 'no-cache');
    fs.createReadStream(file).pipe(res);
  };
  return {
    name: 'xq-vendor',
    configResolved(cfg) {
      outDir = path.resolve(ROOT, cfg.build.outDir);
    },
    configureServer(server) {
      server.middlewares.use(middleware);
    },
    configurePreviewServer(server) {
      server.middlewares.use(middleware);
    },
    closeBundle() {
      if (!fs.existsSync(outDir)) return;
      const dest = path.join(outDir, 'vendor');
      fs.rmSync(dest, { recursive: true, force: true });
      fs.cpSync(VENDOR_DIR, dest, { recursive: true });
    },
  };
}

/** 开发模式下从页面 URL 的 ?api=http://127.0.0.1:<port> 取后端端口（XQ_DEV=1 时由 main.py 注入）。 */
function devApiTarget(req: any): string {
  const fallback = process.env.XQ_API || 'http://127.0.0.1:8000';
  try {
    const ref = String(req.headers?.referer || '');
    if (ref) {
      const u = new URL(ref);
      const api = u.searchParams.get('api');
      if (api && /^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(api)) return api;
    }
  } catch {
    /* 使用 fallback */
  }
  return fallback;
}

export default defineConfig({
  base: '/',
  plugins: [vue(), vendorPlugin()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', router: devApiTarget, changeOrigin: false },
      '/ws': { target: 'http://127.0.0.1:8000', ws: true, router: devApiTarget, changeOrigin: false },
      '/calibrate': { target: 'http://127.0.0.1:8000', router: devApiTarget, changeOrigin: false },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'es2020',
    chunkSizeWarningLimit: 900,
  },
});

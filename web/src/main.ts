import { createApp } from 'vue';
import '../vendor/xiangqiboardjs/xiangqiboard.css';
import './styles.css';
import App from './App.vue';
import { api } from './api/client';

window.__XQ_ERROR__ = (code: string, detail: string) => {
  try {
    void api.log({ kind: 'frontend_error', code, detail });
  } catch {
    /* 记录失败不影响界面 */
  }
};

window.addEventListener('error', (ev) => {
  window.__XQ_ERROR__?.('E502', String(ev.message || ev.error || 'script error'));
});

window.addEventListener('unhandledrejection', (ev) => {
  window.__XQ_ERROR__?.('E500', String(ev.reason || 'unhandled rejection'));
});

createApp(App).mount('#app');

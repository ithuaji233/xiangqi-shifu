export interface WsEnvelope {
  type: string;
  seq: number;
  ts: number;
  payload: any;
}

export type WsConnState = 'connecting' | 'open' | 'closed';

export interface WsHandlers {
  onEvent: (ev: WsEnvelope) => void;
  onAuth: () => void;
  onGap: () => void;
  onStatus: (s: { state: WsConnState; attempt: number }) => void;
}

/** /ws 客户端：首帧鉴权、seq 跳号回调、指数退避重连（1/2/4/8/… 上限 30s）、20s ping。 */
export class XqSocket {
  private ws: WebSocket | null = null;
  private seq = 0;
  private tries = 0;
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;
  private stopped = false;

  constructor(private token: string, private handlers: WsHandlers) {}

  start(): void {
    this.stopped = false;
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    this.clearTimers();
    if (this.ws) {
      try {
        this.ws.close();
      } catch {
        /* 忽略 */
      }
      this.ws = null;
    }
  }

  private clearTimers(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  private connect(): void {
    if (this.stopped) return;
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    let ws: WebSocket;
    try {
      ws = new WebSocket(`${proto}://${location.host}/ws`);
    } catch {
      this.scheduleReconnect();
      return;
    }
    this.ws = ws;
    this.handlers.onStatus({ state: 'connecting', attempt: this.tries });
    ws.onopen = () => {
      try {
        ws.send(JSON.stringify({ type: 'auth', token: this.token }));
      } catch {
        /* 忽略 */
      }
    };
    ws.onmessage = (e: MessageEvent) => {
      let msg: WsEnvelope;
      try {
        msg = JSON.parse(String(e.data));
      } catch {
        return;
      }
      if (msg.type === 'pong') return;
      if (msg.type === 'auth.ok') {
        this.tries = 0;
        this.seq = typeof msg.seq === 'number' ? msg.seq : 0;
        this.handlers.onStatus({ state: 'open', attempt: 0 });
        this.startPing();
        this.handlers.onAuth();
        return;
      }
      if (typeof msg.seq !== 'number') return;
      if (this.seq > 0 && msg.seq > this.seq + 1) this.handlers.onGap();
      if (msg.seq > this.seq) this.seq = msg.seq;
      this.handlers.onEvent(msg);
    };
    ws.onerror = () => {
      try {
        ws.close();
      } catch {
        /* 忽略 */
      }
    };
    ws.onclose = () => {
      if (this.ws === ws) this.ws = null;
      this.stopPing();
      if (this.stopped) return;
      this.handlers.onStatus({ state: 'closed', attempt: this.tries });
      this.scheduleReconnect();
    };
  }

  private scheduleReconnect(): void {
    if (this.stopped) return;
    const delay = Math.min(30000, 1000 * Math.pow(2, Math.min(this.tries, 5)));
    this.tries += 1;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, delay);
  }

  private startPing(): void {
    this.stopPing();
    this.pingTimer = window.setInterval(() => {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        try {
          this.ws.send(JSON.stringify({ type: 'ping' }));
        } catch {
          /* 忽略 */
        }
      }
    }, 20000);
  }

  private stopPing(): void {
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }
}

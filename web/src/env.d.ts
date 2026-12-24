/// <reference types="vite/client" />

export {};

declare global {
  interface Window {
    Xiangqiboard: any;
    jQuery: any;
    $: any;
    __XQ_ERROR__?: (code: string, detail: string) => void;
  }
}

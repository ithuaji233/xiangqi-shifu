export const ERROR_TEXT: Record<string, string> = {
  E101: '等落子动画结束再点分析',
  E102: '截图被应用保护，尝试兜底通道',
  E103: '检查 USB 调试与数据线',
  E201: '可能走了多步或识别有误',
  E202: '局面非法，请修正',
  E203: '有不确定的格子，请确认',
  E204: '有弹窗挡住棋盘',
  E205: '识别可能有误，请核对棋盘',
  E301: '检查 nnue 路径',
  E302: '局面被引擎拒绝，已重启引擎',
  E303: '请重新下载引擎',
  E304: '该实验未完成，结论标为未证实',
  E305: '当前引擎版本不支持该实验',
  E306: '该假设局面不合规则，实验跳过',
  E401: '引用了白名单外的着法',
  E402: '含机器坐标（ICCS/FEN）',
  E403: '未引用引擎首选着法',
  E404: '疑似自创建议',
  E405: '解说服务不可用',
  E406: '引用了不存在的步骤',
  E407: '段落缺少引用或缺失',
  E408: '交叉证据不足（需至少两步）',
  E409: '把未证实写成确定',
  E410: '引用了未完成或不支持的步骤',
  E411: '反事实未标注为假设',
  E412: '未体现限定条件（caveat）',
  E413: '数值不在白名单内',
  E500: '内部错误',
  E501: '需安装 WebView2（或用浏览器模式）',
  E502: '棋盘渲染异常，已记录',
  E503: '连接中断，正在重连…',
  E504: '请运行 fetch_assets.py',
};

export function errorHint(code?: string | null): string {
  if (!code) return '';
  return ERROR_TEXT[code] || '';
}

export function errorLine(code?: string | null, message?: string | null): string {
  const hint = errorHint(code);
  const parts: string[] = [];
  if (code) parts.push(code);
  if (message) parts.push(message);
  let text = parts.join(' ');
  if (hint && hint !== message) text += text ? `（${hint}）` : hint;
  return text;
}

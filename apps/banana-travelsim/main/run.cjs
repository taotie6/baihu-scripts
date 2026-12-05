#!/usr/bin/env node
'use strict';

/**
 * Banana Travel SIM 流量查询（白虎面板版）。
 *
 * 原 Quantumult X 脚本通过 BoxJS 保存 SIM 卡配置。白虎版改为读取
 * BANANA_TRAVELSIM_CARDS 机密变量，并使用白虎原生通知发送汇总结果。
 */

const API_URL = 'https://simcheck.bananatravelsim.com/api/storefront/sim-check';
const CONFIG_ENV = 'BANANA_TRAVELSIM_CARDS';
const SCRIPT_NAME = 'Banana Travel SIM 流量';
const DEFAULT_TIMEOUT_MS = 30_000;
const DISPLAY_TIME_ZONE = 'Asia/Shanghai';
const USER_AGENT =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) ' +
  'AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148';

function log(message) {
  console.log(`[banana-travelsim] ${message}`);
}

function stringValue(value) {
  return value === null || value === undefined ? '' : String(value);
}

function oneLine(value) {
  return stringValue(value).replace(/\s+/g, ' ').trim();
}

function stringifyError(error) {
  if (!error) return '未知错误';
  if (typeof error === 'string') return error;
  if (error.message) return stringValue(error.message);
  try {
    return JSON.stringify(error);
  } catch (_) {
    return String(error);
  }
}

function normalizeSimType(value) {
  const type = oneLine(value).toLowerCase();
  if (type === 'sim') return 'SIM';
  if (type === 'esim' || type === 'e-sim' || type === 'e_sim') return 'eSIM';
  return '';
}

function maskIccid(value) {
  const iccid = stringValue(value);
  if (!iccid) return '未填写';
  if (iccid.length <= 4) return '*'.repeat(iccid.length);
  return `****${iccid.slice(-4)}`;
}

function buildLabel(name, iccid, simType, index) {
  return [
    name || `SIM ${index + 1}`,
    simType,
    maskIccid(iccid),
  ].filter(Boolean).join(' · ');
}

function normalizeCard(raw, index) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return {
      valid: false,
      label: `第 ${index + 1} 项`,
      error: `第 ${index + 1} 项必须是 JSON 对象`,
    };
  }

  const name = oneLine(raw.name || raw.label);
  const iccid = stringValue(raw.iccid).replace(/\s+/g, '');
  const simType = normalizeSimType(raw.simType ?? raw.sim_type);
  const label = buildLabel(name, iccid, simType, index);

  if (!iccid) {
    return { valid: false, label, error: `${label}\n第 ${index + 1} 项缺少 iccid` };
  }
  if (!simType) {
    return {
      valid: false,
      label,
      error: `${label}\n第 ${index + 1} 项的 simType 只能是 SIM 或 eSIM`,
    };
  }

  return {
    valid: true,
    name,
    iccid,
    simType,
    label,
    maskedIccid: maskIccid(iccid),
  };
}

function parseCardsConfig(raw) {
  const text = stringValue(raw).trim();
  if (!text) {
    return { cards: [], errors: [`未配置机密变量 ${CONFIG_ENV}`] };
  }

  let document;
  try {
    document = JSON.parse(text);
  } catch (error) {
    return { cards: [], errors: [`${CONFIG_ENV} 不是合法 JSON：${error.message}`] };
  }

  let entries;
  if (Array.isArray(document)) {
    entries = document;
  } else if (document && typeof document === 'object' && Array.isArray(document.cards)) {
    entries = document.cards;
  } else if (document && typeof document === 'object' && !Array.isArray(document)) {
    entries = [document];
  } else {
    return {
      cards: [],
      errors: [`${CONFIG_ENV} 应为 JSON 数组、单个 SIM 卡对象，或包含 cards 数组的对象`],
    };
  }

  if (entries.length === 0) {
    return { cards: [], errors: [`${CONFIG_ENV} 中没有任何 SIM 卡配置`] };
  }

  const normalized = entries.map(normalizeCard);
  return {
    cards: normalized.filter(item => item.valid),
    errors: normalized.filter(item => !item.valid).map(item => item.error),
  };
}

function formatData(value) {
  if (value === null || value === undefined || value === '') return '-';
  const amount = Number(value);
  if (!Number.isFinite(amount)) return '-';
  if (Math.abs(amount) >= 1024) return `${(amount / 1024).toFixed(2)} GB`;
  return `${amount.toFixed(Number.isInteger(amount) ? 0 : 2)} MB`;
}

function formatDate(value) {
  if (!value) return '-';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return stringValue(value);
  return new Intl.DateTimeFormat('sv-SE', {
    timeZone: DISPLAY_TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(date);
}

function responseErrorMessage(body) {
  const text = stringValue(body).trim();
  if (!text) return '';
  try {
    const payload = JSON.parse(text);
    const candidate = payload && (
      payload.message || payload.msg || payload.error || payload.detail
    );
    if (typeof candidate === 'string') return oneLine(candidate).slice(0, 160);
    if (candidate && typeof candidate === 'object') {
      return oneLine(candidate.message || candidate.msg || JSON.stringify(candidate)).slice(0, 160);
    }
  } catch (_) {
    // 非 JSON 错误响应按纯文本提取摘要。
  }
  return oneLine(text.replace(/<[^>]*>/g, ' ')).slice(0, 160);
}

async function queryCard(card, options = {}) {
  const fetchImpl = options.fetchImpl || globalThis.fetch;
  const timeoutMs = Number(options.timeoutMs || DEFAULT_TIMEOUT_MS);
  const request = {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Accept-Language': 'zh-CN,zh;q=0.9',
      'Content-Type': 'application/json',
      Origin: 'https://simcheck.bananatravelsim.com',
      Referer: 'https://simcheck.bananatravelsim.com/',
      'User-Agent': USER_AGENT,
    },
    body: JSON.stringify({ iccid: card.iccid, simType: card.simType }),
    signal: AbortSignal.timeout(Math.max(1, timeoutMs)),
  };

  try {
    if (typeof fetchImpl !== 'function') throw new Error('当前 Node.js 环境不支持 fetch');
    const response = await fetchImpl(API_URL, request);
    const status = Number(response.status ?? response.statusCode ?? 0);
    const body = typeof response.text === 'function'
      ? await response.text()
      : stringValue(response.body);

    if (status < 200 || status >= 300) {
      const detail = responseErrorMessage(body);
      return {
        ok: false,
        label: card.label,
        error: `HTTP ${status || '未知状态'}${detail ? `：${detail}` : ''}`,
      };
    }

    let payload;
    try {
      payload = JSON.parse(body || '{}');
    } catch (error) {
      return {
        ok: false,
        label: card.label,
        error: `响应不是合法 JSON：${error.message}`,
      };
    }

    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      return { ok: false, label: card.label, error: '响应 JSON 不是对象' };
    }

    return { ok: true, label: card.label, card, payload };
  } catch (error) {
    if (error && (error.name === 'TimeoutError' || error.name === 'AbortError')) {
      return {
        ok: false,
        label: card.label,
        error: `请求超时（${Math.ceil(Math.max(1, timeoutMs) / 1000)} 秒）`,
      };
    }
    return { ok: false, label: card.label, error: stringifyError(error) };
  }
}

function formatSuccess(result) {
  const { card, payload } = result;
  const orders = Array.isArray(payload.orders)
    ? payload.orders.filter(order => order && typeof order === 'object')
    : [];

  if (orders.length === 0) {
    const orderError = payload.errors && payload.errors.orders;
    return [`${card.label}\n未查询到订单${orderError ? `：${stringValue(orderError)}` : ''}`];
  }

  return orders.map(order => {
    const planName = stringValue(order.displayName || order.productCode || '未知套餐');
    const status = stringValue(order.orderStatus || 'UNKNOWN');
    const remaining = formatData(order.remainingMb);
    const total = formatData(order.dataTotal);
    const used = formatData(order.dataUsage);
    const expiry = formatDate(order.expiryDate);
    const activated = formatDate(order.activatedDate);
    const lines = [
      card.label,
      planName,
      `剩余 ${remaining} / 总量 ${total}，已用 ${used}`,
      `状态 ${status}，到期 ${expiry}`,
    ];
    if (activated !== '-') lines.push(`激活 ${activated}`);
    return lines.join('\n');
  });
}

function buildReport(results, configErrors = []) {
  const successful = results.filter(result => result.ok);
  const queryFailures = results
    .filter(result => !result.ok)
    .map(result => `${result.label}\n${result.error}`);
  const failures = [...configErrors, ...queryFailures];
  const successBlocks = successful.flatMap(formatSuccess);

  const sections = [];
  if (successBlocks.length > 0) sections.push(successBlocks.join('\n\n'));
  if (failures.length > 0) sections.push(`失败\n${failures.join('\n\n')}`);

  return {
    summary: `成功 ${successful.length} 张，失败 ${failures.length} 项`,
    body: sections.join('\n\n') || '没有可展示的流量信息',
    successCount: successful.length,
    failureCount: failures.length,
    hasFailure: failures.length > 0,
  };
}

function loadBaihu() {
  try {
    return require('baihu');
  } catch (_) {
    return null;
  }
}

async function sendNotification(report, notifyImpl) {
  const message = `${report.summary}\n\n${report.body}`;
  log(`通知\n${SCRIPT_NAME}\n${message}`);

  try {
    let notify = notifyImpl;
    if (typeof notify !== 'function') {
      const baihu = loadBaihu();
      if (baihu && typeof baihu.notify === 'function') {
        notify = (...args) => baihu.notify(...args);
      }
    }
    if (typeof notify === 'function') await notify(SCRIPT_NAME, message);
  } catch (error) {
    // 通知失败不应覆盖查询结果。
    log(`WARN: 白虎通知发送失败：${stringifyError(error)}`);
  }
}

async function run(options = {}) {
  const hasRawConfig = Object.prototype.hasOwnProperty.call(options, 'rawConfig');
  const rawConfig = hasRawConfig ? options.rawConfig : process.env[CONFIG_ENV];
  const { cards, errors } = parseCardsConfig(rawConfig);

  log(`读取到 ${cards.length} 张有效 SIM 卡`);
  if (errors.length > 0) {
    for (const error of errors) log(`配置错误：${error}`);
  }

  const results = cards.length > 0
    ? await Promise.all(cards.map(card => queryCard(card, options)))
    : [];

  for (const result of results) {
    if (result.ok) log(`查询成功：${result.label}`);
    else log(`查询失败：${result.label}：${result.error}`);
  }

  const report = buildReport(results, errors);
  await sendNotification(report, options.notifyImpl);

  return {
    exitCode: report.hasFailure ? 1 : 0,
    report,
    results,
  };
}

if (require.main === module) {
  run()
    .then(result => {
      process.exitCode = result.exitCode;
    })
    .catch(async error => {
      log(`执行失败：${stringifyError(error)}`);
      const report = buildReport([], [`执行失败：${stringifyError(error)}`]);
      await sendNotification(report);
      process.exitCode = 1;
    });
}

module.exports = {
  API_URL,
  CONFIG_ENV,
  SCRIPT_NAME,
  buildLabel,
  buildReport,
  formatData,
  formatDate,
  formatSuccess,
  maskIccid,
  normalizeCard,
  normalizeSimType,
  parseCardsConfig,
  queryCard,
  run,
  sendNotification,
};

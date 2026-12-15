'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

process.env.IIOS_UNIT_TEST = '1';

const preferences = new Map();
globalThis.$prefs = {
  valueForKey(key) { return preferences.get(key) || ''; },
  setValueForKey(value, key) { preferences.set(key, String(value)); return true; },
};
globalThis.$task = { fetch() { throw new Error('unexpected real request'); } };

const { checkinSession, rememberRefreshedToken } = require('../main/iios-original.js');

function fakeRuntime(decodedPayload) {
  return {
    async encode() { return { s: 'request-signature', d: 'encoded-request' }; },
    async decode() { return { d: JSON.stringify(decodedPayload) }; },
  };
}

function sequenceRuntime(decodedPayloads) {
  const configs = [];
  let decodeIndex = 0;
  return {
    configs,
    async encode(config) {
      configs.push(config);
      return { s: 'request-signature', d: 'encoded-request' };
    },
    async decode() {
      if (decodeIndex >= decodedPayloads.length) throw new Error('unexpected decode');
      return { d: JSON.stringify(decodedPayloads[decodeIndex++]) };
    },
  };
}

function signedResponse(status) {
  return {
    status,
    headers: { 'x-signature': 'response-signature' },
    body: 'encoded-response',
  };
}

test('signed 403 saying the account already checked in is successful', async () => {
  const result = await checkinSession(
    { label: 'account-2', token: 'test-token', cookie: '', userAgent: 'test-agent' },
    {
      runtime: fakeRuntime({ message: '今日已签到' }),
      async request() {
        return {
          status: 403,
          headers: { 'x-signature': 'response-signature' },
          body: 'encoded-response',
        };
      },
    },
  );

  assert.equal(result.ok, true);
  assert.equal(result.alreadyCheckedIn, true);
});

test('an unsigned generic 403 remains a failure', async () => {
  const result = await checkinSession(
    { label: 'expired', token: 'test-token', cookie: '', userAgent: 'test-agent' },
    {
      runtime: fakeRuntime({ message: '今日已签到' }),
      async request() {
        return { status: 403, headers: {}, body: 'Forbidden' };
      },
    },
  );

  assert.equal(result.ok, false);
  assert.match(result.error, /^HTTP 403/);
});

test('a Cloudflare challenge produces an actionable error', async () => {
  const result = await checkinSession(
    { label: 'cloudflare', token: 'test-token', cookie: '', userAgent: 'test-agent' },
    {
      runtime: fakeRuntime({}),
      async request() {
        return {
          status: 403,
          headers: { 'cf-mitigated': 'challenge' },
          body: '<!DOCTYPE html><title>Just a moment...</title>',
        };
      },
    },
  );

  assert.equal(result.ok, false);
  assert.match(result.error, /被 Cloudflare 验证页拦截/);
  assert.match(result.error, /完成验证后重试/);
});

test('a successful account is not requested again during a same-day task retry', async () => {
  preferences.delete('iios_success_cache');
  const session = { label: 'account-cached', token: 'stable-token', cookie: '', userAgent: 'test-agent' };
  const first = await checkinSession(session, {
    runtime: sequenceRuntime([
      { result: { points: 2 } },
      { result: { points: 42 } },
    ]),
    async request() {
      return signedResponse(200);
    },
  });
  assert.equal(first.ok, true);
  assert.equal(first.balance, 42);
  assert.equal(first.summary, '签到成功，获得 2 积分，当前积分余额：42');

  const retry = await checkinSession(session, {
    runtime: fakeRuntime({}),
    async request() { throw new Error('the successful account was requested again'); },
  });
  assert.equal(retry.ok, true);
  assert.equal(retry.cached, true);
  assert.match(retry.payload.message, /此前已签到成功/);
  assert.match(retry.payload.message, /当前积分余额：42/);
});

test('single-account refreshed tokens are persisted to IIOS_TOKEN', () => {
  delete process.env.IIOS_SESSIONS;
  preferences.delete('iios_token');
  const session = { label: 'single-refresh', token: 'old-token', cookie: '', userAgent: 'test-agent' };

  rememberRefreshedToken(session, 'new-token');

  assert.equal(preferences.get('iios_token'), 'new-token');
});

test('multi-account refreshed tokens are persisted to IIOS_SESSIONS', () => {
  preferences.set('iios_sessions', JSON.stringify([
    { label: 'multi-refresh-1', token: 'old-token-1', cookie: 'cookie-1', userAgent: 'test-agent-1' },
    { label: 'multi-refresh-2', token: 'old-token-2', cookie: 'cookie-2', userAgent: 'test-agent-2' },
  ]));
  const session = { label: 'multi-refresh-2', token: 'old-token-2', cookie: 'cookie-2', userAgent: 'test-agent-2' };

  rememberRefreshedToken(session, 'new-token-2');

  const persisted = JSON.parse(preferences.get('iios_sessions'));
  assert.equal(persisted[0].token, 'old-token-1');
  assert.equal(persisted[1].token, 'new-token-2');
});

test('refreshed tokens are reused by account on the next request', async () => {
  preferences.delete('iios_token_cache');
  preferences.delete('iios_success_cache');
  const session = { label: 'account-2', token: 'old-token', cookie: '', userAgent: 'test-agent' };
  rememberRefreshedToken(session, 'new-token');

  const result = await checkinSession(session, {
    runtime: fakeRuntime({ result: { points: 1 } }),
    async request(options) {
      assert.equal(options.headers.Authorization, 'Basic new-token');
      return {
        status: 200,
        headers: { 'x-signature': 'response-signature' },
        body: 'encoded-response',
      };
    },
  });

  assert.equal(result.ok, true);
});

test('successful check-in queries and displays the current points balance', async () => {
  preferences.delete('iios_success_cache');
  const session = { label: 'balance-success', token: 'test-token', cookie: 'cookie', userAgent: 'test-agent' };
  const runtime = sequenceRuntime([
    { result: { points: 2 } },
    { result: { points: 42 } },
  ]);
  const requests = [];

  const result = await checkinSession(session, {
    runtime,
    async request(options) {
      requests.push(options);
      if (options.url.endsWith('/api/task')) return signedResponse(200);
      if (options.url.endsWith('/api/user/info')) return signedResponse(200);
      throw new Error('unexpected request: ' + options.url);
    },
  });

  assert.equal(result.ok, true);
  assert.equal(result.balance, 42);
  assert.equal(result.summary, '签到成功，获得 2 积分，当前积分余额：42');
  assert.equal(requests.length, 2);
  assert.equal(requests[0].url, 'https://www.iios.fun/api/task');
  assert.equal(requests[0].method, 'POST');
  assert.ok(requests[0].body);
  assert.equal(requests[1].url, 'https://www.iios.fun/api/user/info');
  assert.equal(requests[1].method, 'GET');
  assert.equal(Object.prototype.hasOwnProperty.call(requests[1], 'body'), false);
  assert.equal(runtime.configs.length, 2);
  assert.equal(runtime.configs[0].url, '/task');
  assert.equal(runtime.configs[0].method, 'POST');
  assert.equal(runtime.configs[1].url, '/user/info');
  assert.equal(runtime.configs[1].method, 'GET');
  assert.equal(Object.prototype.hasOwnProperty.call(runtime.configs[1], 'data'), false);
});

test('balance lookup failure does not turn a successful check-in into a failure', async () => {
  preferences.delete('iios_success_cache');
  const session = { label: 'balance-failure', token: 'test-token', cookie: '', userAgent: 'test-agent' };
  const runtime = sequenceRuntime([
    { result: { points: 2 } },
    { message: 'balance endpoint unavailable' },
  ]);

  const result = await checkinSession(session, {
    runtime,
    async request(options) {
      if (options.url.endsWith('/api/task')) return signedResponse(200);
      if (options.url.endsWith('/api/user/info')) return signedResponse(500);
      throw new Error('unexpected request: ' + options.url);
    },
  });

  assert.equal(result.ok, true);
  assert.equal(result.balance, null);
  assert.equal(result.balanceError, 'HTTP 500');
  assert.equal(result.summary, '签到成功，获得 2 积分，积分余额查询失败');
});

test('an already checked-in account still queries and displays its points balance', async () => {
  preferences.delete('iios_success_cache');
  const session = { label: 'balance-already-checked', token: 'test-token', cookie: '', userAgent: 'test-agent' };
  const requests = [];
  const runtime = sequenceRuntime([
    { message: '今日已签到' },
    { result: { points: 0 } },
  ]);

  const result = await checkinSession(session, {
    runtime,
    async request(options) {
      requests.push(options);
      if (options.url.endsWith('/api/task')) return signedResponse(403);
      if (options.url.endsWith('/api/user/info')) return signedResponse(200);
      throw new Error('unexpected request: ' + options.url);
    },
  });

  assert.equal(result.ok, true);
  assert.equal(result.alreadyCheckedIn, true);
  assert.equal(result.balance, 0);
  assert.equal(result.summary, '今日已签到，当前积分余额：0');
  assert.equal(requests.length, 2);
});

test('a valid check-in with missing balance data reports a balance lookup failure', async () => {
  preferences.delete('iios_success_cache');
  const session = { label: 'balance-missing', token: 'test-token', cookie: '', userAgent: 'test-agent' };
  const runtime = sequenceRuntime([
    { result: { points: 2 } },
    { result: {} },
  ]);

  const result = await checkinSession(session, {
    runtime,
    async request() { return signedResponse(200); },
  });

  assert.equal(result.ok, true);
  assert.equal(result.balance, null);
  assert.equal(result.balanceError, '响应缺少积分余额');
  assert.equal(result.summary, '签到成功，获得 2 积分，积分余额查询失败');
});

test('refreshed tokens are reused for the balance request and balance tokens are persisted', async () => {
  delete process.env.IIOS_SESSIONS;
  preferences.delete('iios_sessions');
  preferences.delete('iios_token');
  preferences.delete('iios_token_cache');
  preferences.delete('iios_success_cache');
  const session = { label: 'balance-token-refresh', token: 'old-token', cookie: '', userAgent: 'test-agent' };
  const runtime = sequenceRuntime([
    { result: { points: 2 }, token: 'new-token' },
    { result: { points: 50 }, token: 'newer-token' },
  ]);
  const requests = [];

  const result = await checkinSession(session, {
    runtime,
    async request(options) {
      requests.push(options);
      return signedResponse(200);
    },
  });

  assert.equal(result.ok, true);
  assert.equal(result.balance, 50);
  assert.equal(requests.length, 2);
  assert.equal(requests[0].headers.Authorization, 'Basic old-token');
  assert.equal(requests[1].headers.Authorization, 'Basic new-token');
  assert.equal(preferences.get('iios_token'), 'newer-token');
});

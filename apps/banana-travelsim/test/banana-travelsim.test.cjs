'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  API_URL,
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
} = require('../main/run.cjs');

test('normalizes SIM types and masks ICCIDs', () => {
  assert.equal(normalizeSimType('sim'), 'SIM');
  assert.equal(normalizeSimType(' eSIM '), 'eSIM');
  assert.equal(normalizeSimType('e-sim'), 'eSIM');
  assert.equal(normalizeSimType('unknown'), '');
  assert.equal(maskIccid('89860012345678901234'), '****1234');
  assert.equal(maskIccid('1234'), '****');
  assert.equal(maskIccid(''), '未填写');
});

test('parses a JSON array and reports invalid entries without exposing full ICCIDs', () => {
  const parsed = parseCardsConfig(JSON.stringify([
    { name: '主卡', iccid: '8986 0012 3456 7890 1234', simType: 'eSIM' },
    { name: '缺类型', iccid: '89860012345678901235' },
    { name: '缺卡号', simType: 'SIM' },
  ]));

  assert.equal(parsed.cards.length, 1);
  assert.equal(parsed.cards[0].iccid, '89860012345678901234');
  assert.equal(parsed.cards[0].simType, 'eSIM');
  assert.equal(parsed.cards[0].label, '主卡 · eSIM · ****1234');
  assert.equal(parsed.errors.length, 2);
  assert.doesNotMatch(parsed.errors.join('\n'), /89860012345678901235/);
});

test('accepts cards wrapper and a single card object', () => {
  const wrapped = parseCardsConfig(JSON.stringify({
    cards: [{ iccid: '1111222233334444', simType: 'SIM' }],
  }));
  assert.equal(wrapped.cards.length, 1);
  assert.equal(wrapped.cards[0].label, 'SIM 1 · SIM · ****4444');

  const single = parseCardsConfig(JSON.stringify({
    name: '旅行卡',
    iccid: '5555666677778888',
    simType: 'eSIM',
  }));
  assert.equal(single.cards.length, 1);
  assert.equal(single.cards[0].name, '旅行卡');
});

test('returns actionable errors for missing or malformed configuration', () => {
  assert.match(parseCardsConfig('').errors[0], /未配置/);
  assert.match(parseCardsConfig('{').errors[0], /不是合法 JSON/);
  assert.match(parseCardsConfig('[]').errors[0], /没有任何/);
  assert.match(parseCardsConfig('"text"').errors[0], /JSON 数组/);
});

test('formats data and dates in Banana GMT+0 time', () => {
  assert.equal(formatData(null), '-');
  assert.equal(formatData(0), '0 MB');
  assert.equal(formatData(512), '512 MB');
  assert.equal(formatData(1536), '1.50 GB');
  assert.equal(formatDate('2026-06-20T15:59:59.000Z'), '2026-06-20');
  assert.equal(formatDate('2026-06-20T16:00:00.000Z'), '2026-06-20');
  assert.equal(formatDate('not-a-date'), 'not-a-date');
});

test('formats orders and no-order responses', () => {
  const card = normalizeCard(
    { name: '主卡', iccid: '89860012345678901234', simType: 'eSIM' },
    0,
  );
  const withOrder = formatSuccess({
    ok: true,
    card,
    payload: {
      orders: [{
        displayName: '亚洲 10GB',
        orderStatus: 'ACTIVE',
        remainingMb: 5120,
        dataTotal: 10240,
        dataUsage: 5120,
        expiryDate: '2026-07-01T15:59:59.000Z',
        activatedDate: '2026-06-01T00:00:00.000Z',
      }],
    },
  });
  assert.equal(withOrder.length, 1);
  assert.match(withOrder[0], /主卡 · eSIM · \*\*\*\*1234/);
  assert.match(withOrder[0], /亚洲 10GB/);
  assert.match(withOrder[0], /剩余 5\.00 GB \/ 总量 10\.00 GB，已用 5\.00 GB/);
  assert.match(withOrder[0], /到期 2026-07-01/);
  assert.match(withOrder[0], /激活 2026-06-01/);

  const noOrder = formatSuccess({
    ok: true,
    card,
    payload: { orders: [], errors: { orders: '暂无订单' } },
  });
  assert.deepEqual(noOrder, ['主卡 · eSIM · ****1234\n未查询到订单：暂无订单']);
});

test('queryCard posts the expected payload and parses JSON', async () => {
  let request;
  const card = normalizeCard(
    { name: '测试卡', iccid: '1234567890123456', simType: 'SIM' },
    0,
  );
  const result = await queryCard(card, {
    timeoutMs: 1000,
    fetchImpl: async (url, options) => {
      request = { url, options };
      return {
        status: 200,
        async text() { return JSON.stringify({ orders: [{ displayName: '测试套餐' }] }); },
      };
    },
  });

  assert.equal(result.ok, true);
  assert.equal(result.payload.orders[0].displayName, '测试套餐');
  assert.equal(request.url, API_URL);
  assert.equal(request.options.method, 'POST');
  assert.equal(request.options.headers.Origin, 'https://simcheck.bananatravelsim.com');
  assert.deepEqual(JSON.parse(request.options.body), {
    iccid: '1234567890123456',
    simType: 'SIM',
  });
});

test('queryCard turns HTTP and JSON errors into failed results', async () => {
  const card = normalizeCard(
    { name: '失败卡', iccid: '1234567890123456', simType: 'eSIM' },
    0,
  );

  const httpFailure = await queryCard(card, {
    fetchImpl: async () => ({
      status: 503,
      async text() { return JSON.stringify({ message: '服务暂不可用' }); },
    }),
  });
  assert.equal(httpFailure.ok, false);
  assert.match(httpFailure.error, /HTTP 503：服务暂不可用/);

  const jsonFailure = await queryCard(card, {
    fetchImpl: async () => ({
      status: 200,
      async text() { return '<html>bad gateway</html>'; },
    }),
  });
  assert.equal(jsonFailure.ok, false);
  assert.match(jsonFailure.error, /响应不是合法 JSON/);
});

test('buildReport combines successful cards and failures', () => {
  const card = normalizeCard(
    { name: '主卡', iccid: '89860012345678901234', simType: 'eSIM' },
    0,
  );
  const report = buildReport([
    { ok: true, card, payload: { orders: [] } },
    { ok: false, label: '备用卡 · SIM · ****9999', error: 'HTTP 500' },
  ], ['配置错误：第 3 项缺少 iccid']);

  assert.equal(report.summary, '成功 1 张，失败 2 项');
  assert.equal(report.hasFailure, true);
  assert.match(report.body, /未查询到订单/);
  assert.match(report.body, /失败/);
  assert.match(report.body, /HTTP 500/);
  assert.match(report.body, /第 3 项缺少 iccid/);
});

test('run emits one merged notification JSON and returns a failing status', async () => {
  const logs = [];
  const originalLog = console.log;
  console.log = (...args) => logs.push(args.join(' '));

  let result;
  try {
    result = await run({
      rawConfig: JSON.stringify([
        { name: '主卡', iccid: '89860012345678901234', simType: 'eSIM' },
        { name: '备用卡', iccid: '89860012345678901235', simType: 'SIM' },
      ]),
      fetchImpl: async (_url, options) => {
        const body = JSON.parse(options.body);
        if (body.iccid.endsWith('1235')) {
          return { status: 500, async text() { return 'server error'; } };
        }
        return {
          status: 200,
          async text() {
            return JSON.stringify({ orders: [{ displayName: '亚洲套餐', remainingMb: 1024 }] });
          },
        };
      },
    });
  } finally {
    console.log = originalLog;
  }

  assert.equal(result.exitCode, 1);
  assert.equal(result.report.summary, '成功 1 张，失败 1 项');
  const notificationLines = logs.filter(line => line.startsWith('[BHP_JSON] '));
  assert.equal(notificationLines.length, 1);
  const notification = JSON.parse(notificationLines[0].slice('[BHP_JSON] '.length));
  assert.equal(notification.banana_summary, '成功 1 张，失败 1 项');
  assert.match(notification.banana_report, /主卡/);
  assert.match(notification.banana_report, /HTTP 500/);
});

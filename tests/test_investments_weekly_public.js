import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const script = fs.readFileSync('scripts/investments-weekly-public.js', 'utf8');

function isoWeek(date) {
  const x = new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()));
  const day = x.getUTCDay() || 7;
  x.setUTCDate(x.getUTCDate() + 4 - day);
  const year = new Date(Date.UTC(x.getUTCFullYear(), 0, 1));
  return `${x.getUTCFullYear()}-W${String(Math.ceil((((x - year) / 86400000) + 1) / 7)).padStart(2, '0')}`;
}

function validWeek() {
  return {
    week_id: isoWeek(new Date()),
    forecast_created_at: new Date().toISOString(),
    instruments: [{
      instrument_id: 'eurusd',
      symbol: 'EURUSD=X',
      label_pl: 'EUR/USD',
      label_en: 'EUR/USD',
      direction: 'short',
      trade_status: 'closed',
      entry_price: 1.15,
      entry_captured_at: '2026-07-31T10:00:00+02:00',
      exit_price: 1.14,
      exit_captured_at: '2026-07-31T11:00:00+02:00',
      exit_reason: 'take_profit',
      notional_eur: 10000,
      result_value: 100,
      result_units: 100,
      result_percent: 0.869565,
      risk_plan: {
        stop_loss_price: 1.16,
        take_profit_price: 1.14,
        reward_to_risk: 1,
      },
    }],
  };
}

async function renderWithLive({ updatedAt, week = validWeek(), quarantine = { records: [] }, exposure = {}, lang = 'pl' }) {
  const classes = new Set();
  const elements = {
    updated: {
      textContent: '',
      classList: {
        add(value) { classes.add(value); },
        toggle(value, enabled) { enabled ? classes.add(value) : classes.delete(value); },
      },
      setAttribute() {},
    },
    app: { innerHTML: '' },
  };
  const live = {
    updated_at: updatedAt,
    prices: {
      eurusd: { price: 1.14456 },
      sp500_futures: { price: 7607.5 },
      btcusd: { price: 64946.88 },
    },
  };
  const window = { BR_WEEKLY: { lang } };
  const context = vm.createContext({
    console,
    document: {
      hidden: false,
      getElementById: (id) => elements[id] || null,
      addEventListener() {},
      dispatchEvent() {},
    },
    fetch: async (url) => {
      if (url.startsWith('/data/investments/live_prices.json')) return { ok: true, json: async () => live };
      if (url.startsWith('/data/investments/public_quarantine.json')) return { ok: true, json: async () => quarantine };
      if (url.startsWith('/data/investments/multi_instrument_exposure_report_v5.json')) return { ok: true, json: async () => exposure };
      if (url.startsWith(`/data/investments/weekly/${week.week_id}.json`)) return { ok: true, json: async () => week };
      return { ok: false, json: async () => ({}) };
    },
    setTimeout,
    setInterval() { return 1; },
    CustomEvent: class CustomEvent {
      constructor(type, init) { this.type = type; this.detail = init?.detail; }
    },
    window,
  });
  vm.runInContext(script, context);
  await new Promise((resolve) => setTimeout(resolve, 30));
  return { elements, classes, window };
}

test('an open EUR/USD weekly trade displays otwarta pozycja and not w trakcie', async () => {
  const week = validWeek();
  const item = week.instruments[0];
  item.trade_status = 'open';
  item.entry_captured_at = new Date().toISOString();
  item.exit_price = null;
  item.exit_captured_at = null;
  item.exit_reason = null;
  delete item.result_value;
  delete item.result_units;
  delete item.result_percent;
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  const html = elements.app.innerHTML;
  assert.match(html, /<dt>Status<\/dt><dd>otwarta pozycja<\/dd>/);
  assert.doesNotMatch(html, /w trakcie/);
  assert.doesNotMatch(html, /eurusd-cb-status/);
});

test('weekly pages do not load the unnecessary Fed/ECB commentary panel', () => {
  for (const page of [
    'pl/inwestycje/pozycje-tygodniowe.html',
    'pl/inwestycje/prognozy-tygodniowe.html',
    'en/investing/open-weekly-positions.html',
    'en/investing/weekly-forecasts.html',
  ]) {
    const html = fs.readFileSync(page, 'utf8');
    assert.doesNotMatch(html, /<script[^>]+eurusd-cb-risk-public\.js/);
    assert.match(html, /investments-weekly-public\.js/);
    assert.match(html, /weekly-tickets-only-20261120/);
  }
  const decorator = fs.readFileSync('scripts/investments-weekly-position-state.js', 'utf8');
  assert.match(decorator, /otwarta pozycja/);
  assert.match(decorator, /open position/);
});

test('all three Weekly tickets omit analysis, descriptions and CB source links', async () => {
  const week = validWeek();
  week.instruments[0].rationale_pl = 'EURUSD PRIVATE ANALYSIS';
  week.instruments.push({
    instrument_id: 'sp500_futures',
    label_pl: 'S&P 500 Futures',
    label_en: 'S&P 500 Futures',
    direction: 'neutral',
    trade_status: 'no_trade',
    rationale_pl: 'SP500 PRIVATE ANALYSIS',
  });
  week.instruments.push({
    instrument_id: 'btcusd',
    label_pl: 'BTC/USD',
    label_en: 'BTC/USD',
    direction: 'neutral',
    trade_status: 'no_trade',
    rationale_pl: 'BTC PRIVATE ANALYSIS',
  });
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  const html = elements.app.innerHTML;
  assert.match(html, /EUR\/USD/);
  assert.match(html, /S&amp;P 500 Futures/);
  assert.match(html, /BTC\/USD/);
  assert.doesNotMatch(html, /<dt>(Opis|Description)<\/dt>/);
  assert.doesNotMatch(html, /PRIVATE ANALYSIS|Pokaż opis|Show description/);
  assert.doesNotMatch(html, /data-eurusd-cb-card|eurusd-cb-status|Dokument źródłowy/);
});

test('shows normalized investment results with units and notional', async () => {
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString() });
  const html = elements.app.innerHTML;
  assert.match(html, /<th>Tydzień<\/th>/);
  assert.match(html, /<dt>Nominał<\/dt>/);
  assert.match(html, /10(?:\s|&nbsp;|\u00a0)000 EUR/);
  assert.match(html, /\+100,00 USD · \+100,0 pips · \+0,87%/);
  assert.doesNotMatch(html, /DANE W AUDYCIE/);
});

test('publishes current BTC percentage result units', async () => {
  const week = validWeek();
  week.method_version = '5.0.0-experimental';
  week.instruments = [{
    instrument_id: 'btcusd',
    symbol: 'BTC-USD',
    label_pl: 'BTC/USD',
    label_en: 'BTC/USD',
    direction: 'short',
    trade_status: 'closed',
    entry_price: 200,
    entry_captured_at: '2026-08-03T10:00:00+02:00',
    exit_price: 190,
    exit_captured_at: '2026-08-07T22:00:00+02:00',
    exit_reason: 'scheduled_week_close',
    notional_usd: 10000,
    result_value: 500,
    result_units: 5,
    result_percent: 5,
  }];
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assert.doesNotMatch(elements.app.innerHTML, /DANE W AUDYCIE/);
  assert.match(elements.app.innerHTML, /\+500,00 USD · \+5,00%/);
});

test('preserves reconstructed BTC price-move result units', async () => {
  const week = validWeek();
  week.method_version = '5.0.1-reconstructed';
  week.instruments = [{
    instrument_id: 'btcusd',
    symbol: 'BTC-USD',
    label_pl: 'BTC/USD',
    label_en: 'BTC/USD',
    direction: 'short',
    trade_status: 'closed',
    entry_price: 200,
    entry_captured_at: '2026-07-27T10:00:00+02:00',
    exit_price: 190,
    exit_captured_at: '2026-07-31T22:00:00+02:00',
    exit_reason: 'scheduled_week_close',
    notional_usd: 10000,
    result_value: 500,
    result_units: 10,
    result_percent: 5,
  }];
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assert.doesNotMatch(elements.app.innerHTML, /DANE W AUDYCIE/);
  assert.match(elements.app.innerHTML, /\+500,00 USD · \+5,00%/);
});

test('pending BTC re-entry keeps the closed SHORT result publishable and separate from new LONG', async () => {
  const week = validWeek();
  week.method_version = '5.7.0-experimental';
  week.market_window = { exit_target_local: '2099-09-25T22:00:00+02:00' };
  week.instruments = [{
    instrument_id: 'btcusd',
    symbol: 'BTC-USD',
    label_pl: 'BTC/USD',
    label_en: 'BTC/USD',
    direction: 'short',
    trade_status: 'pending',
    entry_price: 81593.9765625,
    entry_captured_at: '2026-09-21T09:25:00+02:00',
    exit_price: 84024.33708186,
    exit_captured_at: '2026-09-21T10:35:00+02:00',
    exit_reason: 'stop_loss',
    notional_usd: 10000,
    result_value: -297.86028599,
    result_units: -2.9786,
    result_percent: -2.9786,
    risk_plan: {
      model_version: 'WES-1.0.0',
      direction: 'short',
      stop_loss_price: 84024.33708186,
      take_profit_price: 76707.42716313,
      reward_to_risk: 2.0106,
    },
    pending_entry_decision: {
      decided_at: '2026-09-21T12:52:50+02:00',
      entry_not_before: '2026-09-21T12:52:50+02:00',
      decision: { direction: 'long', strategy_id: 'base_v2' },
    },
  }];

  const { elements, window } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  const html = elements.app.innerHTML;

  assert.doesNotMatch(html, /DANE W AUDYCIE/);
  assert.ok(html.includes('<h3>SHORT</h3>'));
  assert.doesNotMatch(html, /<h3>LONG<\/h3>|Poprzedni wynik/);
  assert.match(html, /data-executed-state="closed"/);
  assert.match(html, /-297,86 USD · -2,98%/);
  assert.ok(html.includes('<td>SHORT</td>'));
  assert.equal(window.BR_WEEKLY_INTEGRITY.executedDir(week.instruments[0]), 'short');
  assert.deepEqual(
    Array.from(window.BR_WEEKLY_INTEGRITY.integrityIssues(week.instruments[0], week.method_version, week)),
    [],
  );
});

test('WES 1.2 pending entry exposes no trade ticket before actual execution', async () => {
  const week = validWeek();
  week.method_version = '5.8.0-experimental';
  week.market_window = { exit_target_local: '2099-09-25T22:00:00+02:00' };
  week.instruments = [{
    instrument_id: 'btcusd',
    symbol: 'BTC-USD',
    label_pl: 'BTC/USD',
    label_en: 'BTC/USD',
    direction: 'neutral',
    trade_status: 'pending',
    entry_price: null,
    wes_methodology: 'WES-1.2.0',
    pending_entry_decision: {
      decided_at: '2026-09-21T13:10:00+02:00',
      entry_not_before: '2026-09-21T13:10:00+02:00',
      decision: { direction: 'long', strategy_id: 'base_v2' },
      entry_price_plan: {
        version: 'WES-1.2.0',
        direction: 'long',
        target_price: 82460.25,
        reference_price: 84151.90,
        expires_at: '2099-09-21T14:10:00+02:00',
      },
    },
  }];
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  const html = elements.app.innerHTML;
  assert.doesNotMatch(html, /DANE W AUDYCIE/);
  assert.doesNotMatch(html, /Cena docelowa wejścia|82(?:\s|&nbsp;|\u00a0)460,25/);
  assertFlatCard(html);
  assert.doesNotMatch(html, /<dt>Cena otwarcia<\/dt><dd>84/);
});

test('EURUSD MARKET pending cannot display archived LIMIT target as executable', async () => {
  const week = validWeek();
  week.market_window = { exit_target_local: '2099-09-25T22:00:00Z' };
  week.instruments = [{
    instrument_id: 'eurusd', label_pl: 'EUR/USD', label_en: 'EUR/USD',
    direction: 'short', trade_status: 'pending', entry_price: null, exit_price: null,
    wes_entry_authorization: {
      directional_admission_passed: true,
      expires_at: '2099-09-25T22:00:00Z',
    },
    pending_entry_decision: {
      decided_at: '2026-11-19T11:00:00+01:00',
      entry_not_before: '2026-11-19T11:00:00+01:00',
      decision: { direction: 'short', strategy_id: 'weekly_trend' },
      entry_price_plan: {
        execution_mode: 'market_now', order_type: 'market',
        target_price: 1.10029, original_target_price: 1.10029,
        expires_at: '2099-09-25T22:00:00Z',
      },
    },
  }];
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  const html = elements.app.innerHTML;
  assert.doesNotMatch(html, /Typ wejścia|MARKET|Oczekiwanie na potwierdzone wykonanie EPE/);
  assertFlatCard(html);
  assert.doesNotMatch(html, /Cena docelowa wejścia/);
  assert.doesNotMatch(html, /1,10029/);
});

test('EURUSD expired or CB-blocked entry suppresses a stale target', async () => {
  const week = validWeek();
  week.market_window = { exit_target_local: '2099-09-25T22:00:00Z' };
  const item = {
    instrument_id: 'eurusd', direction: 'short', trade_status: 'pending',
    entry_price: null, exit_price: null,
    pending_entry_decision: {
      decided_at: '2026-11-18T20:00:00+01:00',
      entry_not_before: '2026-11-18T20:00:00+01:00',
      decision: { direction: 'short', strategy_id: 'weekly_trend' },
      entry_price_plan: {
        execution_mode: 'limit_pullback', order_type: 'sell_limit',
        target_price: 1.10029, expires_at: '2026-11-18T20:15:00+01:00',
      },
    },
  };
  week.instruments = [item];
  const expired = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assertFlatCard(expired.elements.app.innerHTML);
  assert.doesNotMatch(expired.elements.app.innerHTML, /Plan wejścia wygasł/);
  assert.doesNotMatch(expired.elements.app.innerHTML, /1,10029/);

  item.next_entry_status = 'blocked_by_central_bank_event_risk';
  const blocked = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assertFlatCard(blocked.elements.app.innerHTML);
  assert.doesNotMatch(blocked.elements.app.innerHTML, /BLOKADA — ryzyko FED\/ECB/);
  assert.doesNotMatch(blocked.elements.app.innerHTML, /1,10029/);
});

test('keeps stale market status silent while preserving stale state and last stored prices', async () => {
  const { elements, classes } = await renderWithLive({ updatedAt: '2000-01-01T00:00:00Z' });
  assert.equal(elements.updated.textContent, '');
  assert.equal(classes.has('stale'), true);
  assert.match(elements.app.innerHTML, /1,14456/);
  assert.doesNotMatch(elements.app.innerHTML, /Dane rynkowe są opóźnione/);
});

test('withholds a record when exit precedes entry', async () => {
  const week = validWeek();
  week.instruments[0].exit_captured_at = '2026-07-30T09:00:00+02:00';
  const { elements, window } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assert.match(elements.app.innerHTML, /DANE W AUDYCIE/);
  assert.match(elements.app.innerHTML, /Wynik wstrzymany/);
  assert.match(elements.app.innerHTML, /\+0,00 USD/);
  assert.deepEqual(Array.from(window.BR_WEEKLY_INTEGRITY.integrityIssues(week.instruments[0])), ['exit_before_entry']);
});

test('honors explicit public quarantine even when arithmetic is valid', async () => {
  const week = validWeek();
  const quarantine = {
    records: [{
      week_id: week.week_id,
      instrument_id: 'eurusd',
      public_status: 'withheld',
      reason: 'Manual reconciliation pending.',
    }],
  };
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week, quarantine });
  assert.match(elements.app.innerHTML, /DANE W AUDYCIE/);
  assert.match(elements.app.innerHTML, /Manual reconciliation pending/);
  assert.doesNotMatch(elements.app.innerHTML, /\+100,00 USD · \+100,0 pips/);
});

test('publishes an explicitly approved arithmetic stop settlement', async () => {
  const week = validWeek();
  week.instruments[0].exit_captured_at = '2026-07-30T09:00:00+02:00';
  const quarantine = {
    records: [{
      week_id: week.week_id,
      instrument_id: 'eurusd',
      public_status: 'withheld',
      manual_public_result: true,
      entry_price: 1.15,
      exit_price: 1.16,
      result_value: -100,
      result_units: -100,
      result_percent: -0.869565,
      reason: 'Approved arithmetic settlement.',
    }],
  };
  const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week, quarantine });
  assert.doesNotMatch(elements.app.innerHTML, /DANE W AUDYCIE/);
  assert.match(elements.app.innerHTML, /-100,00 USD · -100,0 pips · -0,87%/);
  assert.match(elements.app.innerHTML, /<strong>0 \/ 1<\/strong>/);
});

test('directional forecast without pending decision is a valid planned lifecycle state', async () => {
  const week = validWeek();
  week.method_version = '5.6.0-experimental';
  week.market_window = { exit_target_local: '2099-08-14T22:00:00+02:00' };
  week.instruments = [{
    instrument_id: 'sp500_futures',
    symbol: 'ES=F',
    label_pl: 'S&P 500 FUTURES',
    label_en: 'S&P 500 FUTURES',
    direction: 'long',
    trade_status: 'planned',
    entry_price: null,
  }];
  const { elements, window } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assert.doesNotMatch(elements.app.innerHTML, /DANE W AUDYCIE/);
  assertFlatCard(elements.app.innerHTML);
  assert.deepEqual(Array.from(window.BR_WEEKLY_INTEGRITY.integrityIssues(week.instruments[0], week.method_version, week)), []);
});

test('authorized pending entry remains publishable while waiting for its first eligible bar', async () => {
  const week = validWeek();
  week.method_version = '5.6.0-experimental';
  week.market_window = { exit_target_local: '2099-08-14T22:00:00+02:00' };
  week.instruments = [{
    instrument_id: 'sp500_futures',
    symbol: 'ES=F',
    label_pl: 'S&P 500 FUTURES',
    label_en: 'S&P 500 FUTURES',
    direction: 'neutral',
    trade_status: 'pending',
    entry_price: null,
    pending_entry_decision: {
      decided_at: '2026-08-10T08:58:59+02:00',
      entry_not_before: '2026-08-10T08:58:59+02:00',
      decision: { direction: 'long' },
    },
  }];
  const { elements, window } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assert.doesNotMatch(elements.app.innerHTML, /DANE W AUDYCIE/);
  assertFlatCard(elements.app.innerHTML);
  assert.doesNotMatch(elements.app.innerHTML, /<h3>LONG<\/h3>/);
  assert.deepEqual(Array.from(window.BR_WEEKLY_INTEGRITY.integrityIssues(week.instruments[0], week.method_version, week)), []);
});

test('pending state without frozen decision is withheld as a broken lifecycle contract', async () => {
  const week = validWeek();
  week.method_version = '5.6.0-experimental';
  week.market_window = { exit_target_local: '2099-08-14T22:00:00+02:00' };
  week.instruments = [{
    instrument_id: 'sp500_futures',
    direction: 'long',
    trade_status: 'pending',
    entry_price: null,
  }];
  const { elements, window } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assert.match(elements.app.innerHTML, /DANE W AUDYCIE/);
  assert.deepEqual(
    Array.from(window.BR_WEEKLY_INTEGRITY.integrityIssues(week.instruments[0], week.method_version, week)),
    ['directional_missing_entry', 'pending_missing_decision'],
  );
});

test('planned directional state is withheld only after the governed week deadline', async () => {
  const week = validWeek();
  week.method_version = '5.6.0-experimental';
  week.market_window = { exit_target_local: '2000-08-14T22:00:00+02:00' };
  week.instruments = [{
    instrument_id: 'sp500_futures',
    direction: 'long',
    trade_status: 'planned',
    entry_price: null,
  }];
  const { elements, window } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assert.match(elements.app.innerHTML, /DANE W AUDYCIE/);
  assert.deepEqual(
    Array.from(window.BR_WEEKLY_INTEGRITY.integrityIssues(week.instruments[0], week.method_version, week)),
    ['directional_missing_entry'],
  );
});

test('open state without entry price remains fail-closed', async () => {
  const week = validWeek();
  week.method_version = '5.6.0-experimental';
  week.market_window = { exit_target_local: '2099-08-14T22:00:00+02:00' };
  week.instruments = [{
    instrument_id: 'sp500_futures',
    direction: 'long',
    trade_status: 'open',
    entry_price: null,
  }];
  const { elements, window } = await renderWithLive({ updatedAt: new Date().toISOString(), week });
  assert.match(elements.app.innerHTML, /DANE W AUDYCIE/);
  assert.deepEqual(
    Array.from(window.BR_WEEKLY_INTEGRITY.integrityIssues(week.instruments[0], week.method_version, week)),
    ['directional_missing_entry'],
  );
});

function assertFlatCard(html, lang = 'pl') {
  const cards = [...html.matchAll(/<article class="card neutral" data-executed-state="flat">([\s\S]*?)<\/article>/g)];
  assert.ok(cards.length > 0);
  for (const [, card] of cards) {
    assert.match(card, /<div class="now">/);
    assert.match(card, lang === 'pl' ? /<h3>Brak otwartej pozycji<\/h3>/ : /<h3>No open position<\/h3>/);
    assert.doesNotMatch(card, /<dl|<dt>|MARKET|LONG|SHORT|NO TRADE|10000|10[\s,]000/);
  }
  return cards.length;
}

test('PL and EN: flat EURUSD MARKET, BTC LIMIT and SPX monitoring show flat label, instrument and live quote', async () => {
  const week = validWeek();
  week.market_window = { exit_target_local: '2099-09-25T22:00:00Z' };
  week.instruments = ['eurusd', 'btcusd', 'sp500_futures'].map((instrument_id, index) => ({
    instrument_id, label_pl: instrument_id, label_en: instrument_id,
    direction: 'short', trade_status: index === 2 ? 'no_trade' : 'pending',
    entry_price: null, exit_price: null, notional_eur: 10000, notional_usd: 10000,
    risk_plan: { stop_loss_price: 90, take_profit_price: 80, reward_to_risk: 1.64 },
    ...(index === 2 ? { wes_status: 'no_trade_monitoring_trigger' } : {
      pending_entry_decision: {
        decided_at: '2026-11-19T11:00:00+01:00', entry_not_before: '2026-11-19T11:00:00+01:00',
        decision: { direction: 'short' },
        entry_price_plan: { execution_mode: index === 0 ? 'market_now' : 'limit_pullback', target_price: 12345.67 }
      }
    })
  }));
  for (const lang of ['pl', 'en']) {
    const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), week, lang });
    assert.equal(assertFlatCard(elements.app.innerHTML, lang), 3);
  }
});

test('terminal prioritizes selected-week tickets before performance history in both languages', async () => {
  for (const lang of ['pl', 'en']) {
    const { elements } = await renderWithLive({ updatedAt: new Date().toISOString(), lang });
    const html = elements.app.innerHTML;
    const selector = html.indexOf('weekly-week-selector');
    const positions = html.indexOf('weekly-positions');
    const performance = html.indexOf('weekly-performance');
    assert.ok(selector >= 0 && selector < positions && positions < performance);
    assert.match(html, /<details class="history">/);
  }
});


// Actual rollover incident reduced to immutable execution facts; fixed clock
// makes the test independent of the current production week and later exits.
async function rolloverFixture(lang, { close = false, quarantine = false, currentExecuted = false, priorPending = false,
    startAt = '2026-12-14T10:22:00Z', priorId = '2026-W50', currentId = '2026-W51', futureId = '2026-W52',
    omitPrior = false, omitCurrent = false, omitFuture = false, omitCurrentSp = false } = {}) {
  const prior = {week_id:priorId,method_version:'5.9.1',instruments:[{
    instrument_id:'sp500_futures',label_pl:'S&P 500 futures',label_en:'S&P 500 futures',
    direction:'short',trade_status:'open',entry_price:7257,exit_price:null,
    entry_captured_at:'2026-12-08T19:50:00+01:00',
    wes_weekend_carry_allowed:true, wes_holding_deadline_local:'2026-12-15T19:50:00+01:00',
    risk_plan:{direction:'short',stop_loss_price:7409.49,take_profit_price:6927.9284,reward_to_risk:2.158}
  }]};
  const item = prior.instruments[0];
  const current = {week_id:currentId,method_version:'5.9.1',
    market_window:{exit_target_local:'2026-12-18T22:00:00+01:00'},
    instruments:[
      {instrument_id:'eurusd',direction:'neutral',trade_status:'no_trade'},
      {instrument_id:'sp500_futures',label_pl:'S&P 500 futures',label_en:'S&P 500 futures',direction:'short',trade_status:'planned',entry_price:null,exit_price:null},
      {instrument_id:'btcusd',direction:'neutral',trade_status:'no_trade'}
    ]};
  const future = {...current, week_id:futureId, instruments:structuredClone(current.instruments),
    market_window:{exit_target_local:'2027-01-08T22:00:00+01:00'}};
  if (omitCurrentSp) current.instruments.splice(1,1);
  if (currentExecuted) Object.assign(current.instruments[1], item, {entry_price:7200,entry_captured_at:'2026-12-14T08:00:00+01:00'});
  if (priorPending) Object.assign(item,{trade_status:'planned',entry_price:null,entry_captured_at:null});
  const settle = () => Object.assign(item,{trade_status:'closed',exit_price:7100,exit_captured_at:'2026-12-14T11:25:00+01:00'});
  if (close) settle();
  const app = {innerHTML:''};
  const updated = {classList:{add(){},toggle(){}},setAttribute(){}};
  const window = {BR_WEEKLY:{lang}};
  let clock = Date.parse(startAt);
  class FixedDate extends Date {
    constructor(...args) { super(...(args.length ? args : [clock])); }
    static now() { return clock; }
  }
  let refresh, detail;
  const fetched = [];
  const fixtures = {
    [`/data/investments/weekly/${priorId}.json`]:prior,
    [`/data/investments/weekly/${currentId}.json`]:current,
    [`/data/investments/weekly/${futureId}.json`]:future,
    '/data/investments/live_prices.json':{updated_at:'2026-12-14T10:22:00Z',prices:{sp500_futures:{price:7106}}},
    '/data/investments/public_quarantine.json':{records:quarantine?[{week_id:priorId,instrument_id:'sp500_futures',public_status:'withheld',reason:'audit'}]:[]},
    '/data/investments/multi_instrument_exposure_report_v5.json':{week_id:currentId,actions:[{instrument_id:'sp500_futures',action:'keep_prior_week_position',prior_week_id:priorId}]}
  };
  if (omitPrior) delete fixtures[`/data/investments/weekly/${priorId}.json`];
  if (omitCurrent) delete fixtures[`/data/investments/weekly/${currentId}.json`];
  if (omitFuture) delete fixtures[`/data/investments/weekly/${futureId}.json`];
  vm.runInNewContext(script,{
    window,Date:FixedDate,console,
    document:{hidden:false,getElementById:id=>({app,updated})[id],addEventListener(){},dispatchEvent(e){detail=e.detail;}},
    CustomEvent:class {constructor(type,opts){this.type=type;this.detail=opts.detail;}},
    setInterval(fn){refresh=fn;},
    fetch:async url=>{
      const key=url.split('?')[0];fetched.push(key);
      return {ok:Object.hasOwn(fixtures,key),json:async()=>structuredClone(fixtures[key])};
    }
  });
  await new Promise(setImmediate);
  return {app,window,prior,current,future,fixtures,detail:()=>detail,settle,
    refresh:async(at)=>{clock=at?Date.parse(at):clock+61000;fetched.length=0;await refresh();},fetched};
}
const spxCard = app => [...app.innerHTML.matchAll(/<article\b[\s\S]*?<\/article>/g)].map(m=>m[0]).find(s=>s.includes('S&amp;P 500 futures'));
const tradeHistory = app => app.innerHTML.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];

test('W50 carried S&P 500 short remains visible in current W51 in PL and EN, never in closed history',async()=>{
  for (const lang of ['pl','en']) {
    const {app,window,current,detail}=await rolloverFixture(lang);
    const card=spxCard(app);
    assert.match(app.innerHTML, /<h2>(Wybrany tydzień|Selected week): 2026-W51<\/h2>/);
    assert.match(card,/data-executed-state="open"/);
    assert.match(card,lang==='pl'?/pozycja z 2026-W50/:/position from 2026-W50/);
    assert.match(card,/<h3>SHORT<\/h3>/);
    assert.match(card,/7[\s,]?257[,.]00/);
    assert.match(card,/7[\s,]?409[,.]49/);
    assert.match(card,/6[\s,]?927[,.]93/);
    assert.doesNotMatch(tradeHistory(app),/S&amp;P/);
    assert.equal(detail().instruments[1].entry_price,7257);
    assert.equal(current.instruments[1].entry_price,null);
    assert.equal(current.instruments[1].trade_status,'planned');
    assert.equal((app.innerHTML.match(/data-executed-state="flat"/g)||[]).length,2);
    window.BR_WEEKLY_SELECT('2026-W50');
    assert.match(spxCard(app),/data-executed-state="open"/);
    assert.doesNotMatch(spxCard(app),/pozycja z|position from/);
    window.BR_WEEKLY_SELECT('2026-W52');
    assert.doesNotMatch(spxCard(app),/data-executed-state="open"/);
  }
});
test('carried source is refreshed; closure appears once under original week and removes open ticket',async()=>{
  const {app,detail,settle,refresh,fetched}=await rolloverFixture('pl');
  settle();
  await refresh();
  assert.ok(fetched.includes('/data/investments/weekly/2026-W50.json'));
  assert.match(spxCard(app),/data-executed-state="flat"/);
  assert.equal(detail().instruments[1].entry_price,null);
  assert.match(tradeHistory(app),/<td>2026-W50<\/td><td>S&amp;P 500 futures<\/td>/);
  assert.equal((tradeHistory(app).match(/S&amp;P 500 futures/g)||[]).length,1);
});
test('current real execution wins, closed and never-filled prior records cannot appear open',async()=>{
  for(const opts of [{close:true},{priorPending:true}]) {
    const {app}=await rolloverFixture('pl',opts);
    assert.match(spxCard(app),/data-executed-state="flat"/);
  }
  const {app}=await rolloverFixture('pl',{currentExecuted:true});
  assert.match(spxCard(app),/data-executed-state="open"/);
  assert.match(spxCard(app),/7[\s,]?200[,.]00/);
  assert.doesNotMatch(spxCard(app),/pozycja z/);
});
test('carried source uses original audit key; quarantined exposure cannot claim open or result',async()=>{
  const {app}=await rolloverFixture('en',{quarantine:true});
  assert.match(spxCard(app),/DATA UNDER AUDIT/);
  assert.doesNotMatch(spxCard(app),/data-executed-state="open"/);
  assert.doesNotMatch(tradeHistory(app),/S&amp;P/);
});


test('Warsaw Monday rollover follows current tab before the regular refresh is due; close archives once in source week',async()=>{
  for (const lang of ['pl','en']) {
    const {app,current,detail,refresh,fetched}=await rolloverFixture(lang,{
      startAt:'2026-12-20T22:59:50Z',currentExecuted:true,priorPending:true
    });
    assert.match(app.innerHTML,/<h2>(Wybrany tydzień|Selected week): 2026-W51<\/h2>/);
    assert.match(spxCard(app),/data-executed-state="open"/);
    await refresh('2026-12-20T23:00:10Z');
    assert.match(app.innerHTML,/<h2>(Wybrany tydzień|Selected week): 2026-W52<\/h2>/);
    assert.match(spxCard(app),/data-executed-state="open"/);
    assert.match(spxCard(app),/2026-W51/);
    assert.equal(detail().instruments[1].entry_price,7200);
    assert.ok(fetched.includes('/data/investments/weekly/2026-W51.json'));
    Object.assign(current.instruments[1],{trade_status:'closed',exit_price:7100,exit_captured_at:'2026-12-21T00:01:00+01:00'});
    await refresh('2026-12-20T23:02:00Z');
    assert.match(spxCard(app),/data-executed-state="flat"/);
    assert.match(tradeHistory(app),/<td>2026-W51<\/td><td>S&amp;P 500 futures<\/td>/);
    assert.equal((tradeHistory(app).match(/S&amp;P 500 futures/g)||[]).length,1);
  }
});

test('missing new-week ledger leaves carried ticket visible; real ledger and slot recover without copying execution',async()=>{
  const {app,current,future,fixtures,refresh,detail}=await rolloverFixture('pl',{
    startAt:'2026-12-20T22:59:50Z',currentExecuted:true,priorPending:true,omitFuture:true
  });
  await refresh('2026-12-20T23:00:10Z');
  assert.match(app.innerHTML,/<h2>Wybrany tydzień: 2026-W52<\/h2>/);
  assert.match(app.innerHTML,/Dane bieżącego tygodnia są chwilowo niedostępne/);
  assert.match(spxCard(app),/data-executed-state="open"/);
  assert.equal(detail().instruments[0].entry_price,7200);
  fixtures['/data/investments/weekly/2026-W52.json']=future;
  await refresh('2026-12-20T23:02:00Z');
  assert.doesNotMatch(app.innerHTML,/Dane bieżącego tygodnia są chwilowo niedostępne/);
  assert.match(spxCard(app),/data-executed-state="open"/);
  assert.equal(future.instruments[1].entry_price,null);
  assert.equal(current.instruments[1].entry_price,7200);
});

test('current week missing the instrument slot still projects the authentic carried leg',async()=>{
  const {app,detail}=await rolloverFixture('pl',{omitCurrentSp:true});
  assert.match(spxCard(app),/data-executed-state="open"/);
  assert.equal(detail().instruments.find(x=>x.instrument_id==='sp500_futures').entry_price,7257);
});

test('missing carry source is unknown, not flat; retry same source and restore canonical data',async()=>{
  const {app,prior,fixtures,refresh,fetched}=await rolloverFixture('en',{omitPrior:true});
  assert.match(spxCard(app),/data-executed-state="unavailable"/);
  assert.match(spxCard(app),/Position status pending verification/);
  assert.doesNotMatch(spxCard(app),/No open position|data-executed-state="open"/);
  fixtures['/data/investments/weekly/2026-W50.json']=prior;
  await refresh();
  assert.ok(fetched.includes('/data/investments/weekly/2026-W50.json'));
  assert.match(spxCard(app),/data-executed-state="open"/);
});

test('source outage retains last confirmed carry; price outage never blocks actual closure refresh',async()=>{
  const {app,prior,fixtures,settle,refresh}=await rolloverFixture('pl');
  delete fixtures['/data/investments/weekly/2026-W50.json'];
  await refresh();
  assert.match(spxCard(app),/data-executed-state="open"/);
  assert.match(spxCard(app),/ostatni potwierdzony zapis/);
  delete fixtures['/data/investments/live_prices.json'];
  settle();
  fixtures['/data/investments/weekly/2026-W50.json']=prior;
  await refresh();
  assert.match(spxCard(app),/data-executed-state="flat"/);
  assert.equal((tradeHistory(app).match(/S&amp;P 500 futures/g)||[]).length,1);
});

test('explicit historical selection is not changed by the unattended rollover',async()=>{
  const {app,window,refresh}=await rolloverFixture('pl',{
    startAt:'2026-12-20T22:59:50Z',currentExecuted:true
  });
  window.BR_WEEKLY_SELECT('2026-W50');
  await refresh('2026-12-20T23:00:10Z');
  assert.match(app.innerHTML,/<h2>Wybrany tydzień: 2026-W50<\/h2>/);
  window.BR_WEEKLY_SELECT('2026-W52');
  assert.match(app.innerHTML,/<h2>Wybrany tydzień: 2026-W52<\/h2>/);
  assert.match(spxCard(app),/data-executed-state="open"/);
});

test('Warsaw ISO year W53 -> W01 carries an authentic trade through the year boundary',async()=>{
  const {app,refresh,detail,fetched,current}=await rolloverFixture('en',{
    startAt:'2027-01-03T22:59:50Z',priorId:'2026-W52', currentId:'2026-W53',futureId:'2027-W01',
    currentExecuted:true,priorPending:true
  });
  current.instruments[1].entry_captured_at='2026-12-31T12:00:00+01:00';
  assert.match(app.innerHTML,/<h2>Selected week: 2026-W53<\/h2>/);
  await refresh('2027-01-03T23:00:10Z');
  assert.match(app.innerHTML,/<h2>Selected week: 2027-W01<\/h2>/);
  assert.match(spxCard(app),/data-executed-state="open"/);
  assert.match(spxCard(app),/position from 2026-W53/);
  assert.equal(detail().instruments[1].entry_price,7200);
  assert.ok(fetched.includes('/data/investments/weekly/2026-W53.json'));
});


test('direct Monday load without current ledger renders confirmed carried exposure, not a planned future slot',async()=>{
  for (const lang of ['pl','en']) {
    const {app,detail}=await rolloverFixture(lang,{omitCurrent:true});
    assert.match(app.innerHTML,/<h2>(Wybrany tydzień|Selected week): 2026-W51<\/h2>/);
    assert.match(spxCard(app),/data-executed-state="open"/);
    assert.equal(detail().instruments[0].entry_price,7257);
    assert.doesNotMatch(tradeHistory(app),/S&amp;P/);
  }
});

test('rollover can display all three carried instruments from their original ledger',async()=>{
  const {app,current,refresh,detail}=await rolloverFixture('pl',{
    startAt:'2026-12-20T22:59:50Z',currentExecuted:true,priorPending:true
  });
  const executed=(instrument_id,label,price,sl,tp)=>({
    instrument_id,label_pl:label,label_en:label,direction:'short',trade_status:'open',
    entry_price:price,exit_price:null,entry_captured_at:'2026-12-18T12:00:00+01:00',
    risk_plan:{direction:'short',stop_loss_price:sl,take_profit_price:tp,reward_to_risk:2}
  });
  current.instruments[0]=executed('eurusd','EUR/USD',1.08,1.09,1.06);
  current.instruments[2]=executed('btcusd','BTC/USD',48000,50000,44000);
  await refresh('2026-12-20T23:00:10Z');
  assert.match(app.innerHTML,/<h2>Wybrany tydzień: 2026-W52<\/h2>/);
  assert.equal((app.innerHTML.match(/data-executed-state="open"/g)||[]).length,3);
  assert.equal(detail().instruments.filter(x=>x.trade_status==='open').length,3);
  assert.doesNotMatch(tradeHistory(app),/S&amp;P|EUR\/USD|BTC\/USD/);
});

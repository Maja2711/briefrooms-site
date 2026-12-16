(function () {
  'use strict';

  const CFG = window.BR_WEEKLY || {};
  const L = CFG.lang === 'en' ? 'en' : 'pl';
  const T = {
    pl: {
      updated: 'Aktualizacja', summary: 'Podsumowanie', current: 'Wybrany tydzień',
      open: 'Cena otwarcia', entryTarget: 'Cena docelowa wejścia', close: 'Cena zamknięcia', price: 'Cena teraz', lastPrice: 'Ostatni dostępny kurs', priceTime: 'Stan na',
      status: 'Status', pnl: 'Wynik', notional: 'Nominał', sl: 'Stop Loss', tp: 'Take Profit',
      rr: 'Risk/Reward', closed: 'zamknięta', active: 'otwarta pozycja', neutral: 'bez pozycji', flat: 'Brak otwartej pozycji',
      planned: 'oczekuje na otwarcie', history: 'Historia pozycji', week: 'Tydzień',
      instrument: 'Instrument', position: 'Pozycja', result: 'Wynik', points: 'pkt',
      stale: 'Dane rynkowe są opóźnione. Pokazujemy ostatnią zapisaną cenę wraz z godziną jej aktualizacji.',
      loadError: 'Nie udało się pobrać aktualnych danych. Ostatnio zapisany widok pozostaje dostępny.',
      no: '—', audit: 'DANE W AUDYCIE', withheld: 'Wynik wstrzymany',
      correctedNoTrade: 'NO TRADE', correctedResult: 'Wynik rozliczenia nieważny',
      auditText: 'Rekord nie przeszedł kontroli spójności.', previousResult: 'Poprzedni wynik',
      total: 'Łączny wynik zamkniętych pozycji', wins: 'Zyskowne / stratne',
      next: 'następny tydzień', settled: 'wynik historyczny', carriedFrom: 'pozycja z', ledgerPending: 'Dane bieżącego tygodnia są chwilowo niedostępne — pokazujemy ostatnie potwierdzone pozycje.', sourcePending: 'Stan pozycji do potwierdzenia', sourcePendingText: 'Silnik wskazuje pozycję z poprzedniego tygodnia. Oczekujemy na jej rekord źródłowy.', lastRecorded: 'ostatni potwierdzony zapis',
      legal: 'Treści mają charakter edukacyjny i analityczny. To nie jest rekomendacja inwestycyjna ani porada finansowa.'
    },
    en: {
      updated: 'Updated', summary: 'Summary', current: 'Selected week',
      open: 'Open price', entryTarget: 'Entry target', close: 'Close price', price: 'Price now', lastPrice: 'Last available quote', priceTime: 'As of',
      status: 'Status', pnl: 'Result', notional: 'Notional', sl: 'Stop Loss', tp: 'Take Profit',
      rr: 'Risk/Reward', closed: 'closed', active: 'open position', neutral: 'no position', flat: 'No open position',
      planned: 'waiting for entry', history: 'Position history', week: 'Week',
      instrument: 'Instrument', position: 'Position', result: 'Result', points: 'pts',
      stale: 'Market data is delayed. The last stored price is shown together with its update time.',
      loadError: 'Current data could not be loaded. The last stored view remains available.',
      no: '—', audit: 'DATA UNDER AUDIT', withheld: 'Result withheld',
      correctedNoTrade: 'NO TRADE', correctedResult: 'Invalid settlement result',
      auditText: 'The record failed the consistency check.', previousResult: 'Previous result',
      total: 'Total closed result', wins: 'Profitable / losing',
      next: 'next week', settled: 'historical result', carriedFrom: 'position from', ledgerPending: 'Current-week data is temporarily unavailable — showing the last confirmed positions.', sourcePending: 'Position status pending verification', sourcePendingText: 'The engine reports a prior-week position. Waiting for its source record.', lastRecorded: 'last confirmed record',
      legal: 'Content is educational and analytical. It is not investment advice or financial advice.'
    }
  }[L];

  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
  const n = (value) => {
    const result = Number(value);
    return Number.isFinite(result) ? result : null;
  };
  const good = (value) => {
    const result = n(value);
    return result !== null && result > 0 ? result : null;
  };
  const parseTime = (value) => {
    if (!value) return null;
    const date = new Date(String(value));
    return Number.isNaN(date.getTime()) ? null : date;
  };
  const closeEnough = (a, b, tolerance) => a !== null && b !== null && Math.abs(a - b) <= tolerance;
  const label = (item) => item[L === 'pl' ? 'label_pl' : 'label_en'] || item.symbol || item.instrument_id;
  const tradeStatus = (item) => String(item?.trade_status || '').trim().toLowerCase().replace(/\s+/g, '_');
  const dir = (item) => {
    const state = tradeStatus(item);
    const pendingDirection = String(item?.pending_entry_decision?.decision?.direction || '').toLowerCase();
    if (['planned', 'pending'].includes(state) && ['long', 'short'].includes(pendingDirection)) return pendingDirection;
    return item.direction === 'short' ? 'short' : item.direction === 'long' ? 'long' : 'neutral';
  };
  const dirText = (item) => dir(item) === 'neutral' ? (L === 'pl' ? 'NEUTRALNIE' : 'NEUTRAL') : dir(item).toUpperCase();
  const executedDir = (item) => {
    const entry = Number(item?.entry_price);
    const planDirection = String(item?.risk_plan?.direction || '').toLowerCase();
    if (Number.isFinite(entry) && entry > 0 && ['long', 'short'].includes(planDirection)) return planDirection;
    if (Number.isFinite(entry) && entry > 0 && ['long', 'short'].includes(String(item?.direction || '').toLowerCase())) {
      return String(item.direction).toLowerCase();
    }
    return dir(item);
  };
  const executedDirText = (item) => executedDir(item) === 'neutral'
    ? (L === 'pl' ? 'NEUTRALNIE' : 'NEUTRAL')
    : executedDir(item).toUpperCase();
  const noEntryLifecycleStates = new Set(['planned', 'pending', 'no_trade', 'not_opened', 'expired_no_entry']);

  function fmt(value, instrumentId) {
    const result = good(value);
    if (result === null) return T.no;
    const digits = instrumentId === 'eurusd' ? 5 : 2;
    return result.toLocaleString(L === 'pl' ? 'pl-PL' : 'en-US', {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    });
  }
  function money(value) {
    const result = n(value);
    return result === null ? T.no : `${result >= 0 ? '+' : ''}${result.toLocaleString(L === 'pl' ? 'pl-PL' : 'en-US', {
      minimumFractionDigits: 2, maximumFractionDigits: 2,
    })} USD`;
  }
  function signed(value, digits = 2) {
    const result = n(value);
    return result === null ? T.no : `${result >= 0 ? '+' : ''}${result.toLocaleString(L === 'pl' ? 'pl-PL' : 'en-US', {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    })}`;
  }
  function notional(item) {
    return good(item.instrument_id === 'eurusd' ? item.notional_eur : item.notional_usd) || 10000;
  }
  function notionalText(item) {
    const currency = item.instrument_id === 'eurusd' ? 'EUR' : 'USD';
    return `${notional(item).toLocaleString(L === 'pl' ? 'pl-PL' : 'en-US', { maximumFractionDigits: 0 })} ${currency}`;
  }
  function riskPlan(item) {
    const plan = item && typeof item.risk_plan === 'object' && item.risk_plan ? item.risk_plan : {};
    return {
      sl: good(plan.stop_loss_price ?? item.stop_loss_price),
      tp: good(plan.take_profit_price ?? item.take_profit_price),
      rr: n(plan.reward_to_risk ?? item.risk_distance?.reward_to_risk),
    };
  }
  function rrText(value) {
    const result = n(value);
    return result === null || result <= 0 ? T.no : `1:${result.toLocaleString(L === 'pl' ? 'pl-PL' : 'en-US', {
      minimumFractionDigits: 2, maximumFractionDigits: 2,
    })}`;
  }
  function majorVersion(value) {
    const parsed = Number.parseInt(String(value || '0').split('.', 1)[0], 10);
    return Number.isFinite(parsed) ? parsed : 0;
  }
  function calculatedMetrics(item, mark, methodVersion = null) {
    const entry = good(item.entry_price);
    const market = good(mark);
    const side = executedDir(item);
    if (side === 'neutral' || entry === null || market === null) return null;
    const move = side === 'long' ? market - entry : entry - market;
    const percent = move / entry * 100;
    const value = item.instrument_id === 'eurusd' ? move * notional(item) : move / entry * notional(item);
    const legacyBtcPriceUnits = item.instrument_id === 'btcusd'
      && methodVersion !== null
      && (majorVersion(methodVersion) < 2 || String(methodVersion).includes('reconstructed'));
    const units = item.instrument_id === 'eurusd'
      ? move / 0.0001
      : item.instrument_id === 'btcusd' && !legacyBtcPriceUnits
        ? percent
        : move;
    return { value, units, percent };
  }
  function metrics(item, mark) {
    const calculated = calculatedMetrics(item, mark);
    if (good(item.exit_price) === null) return calculated;
    return {
      value: n(item.result_value) ?? calculated?.value ?? null,
      units: n(item.result_units) ?? calculated?.units ?? null,
      percent: n(item.result_percent) ?? calculated?.percent ?? null,
    };
  }
  function resultText(item, mark) {
    const result = metrics(item, mark);
    if (!result || result.value === null) return T.no;
    const parts = [money(result.value)];
    if (item.instrument_id === 'eurusd' && result.units !== null) parts.push(`${signed(result.units, 1)} pips`);
    if (item.instrument_id === 'sp500_futures' && result.units !== null) parts.push(`${signed(result.units, 2)} ${T.points}`);
    if (result.percent !== null) parts.push(`${signed(result.percent, 2)}%`);
    return parts.join(' · ');
  }
  function tone(value) {
    const result = n(value);
    return result === null || Math.abs(result) < 0.000001 ? 'neutral' : result > 0 ? 'positive' : 'negative';
  }
  function hasClose(item) {
    return executedDir(item) !== 'neutral' && good(item.entry_price) !== null && good(item.exit_price) !== null;
  }
  function hasOpen(item) {
    return tradeStatus(item) === 'open' && good(item.entry_price) !== null
      && good(item.exit_price) === null && parseTime(item.entry_captured_at) !== null
      && executedDir(item) !== 'neutral';
  }
  function status(item) {
    const state = tradeStatus(item);
    if (state === 'planned' || state === 'pending' || item.forecast_status === 'scheduled') return T.planned;
    if (state === 'no_trade' || state === 'not_opened' || state === 'expired_no_entry') return T.neutral;
    if (dir(item) === 'neutral') return T.neutral;
    if (state === 'closed' || hasClose(item)) return T.closed;
    return T.active;
  }
  // Use the same calendar as the WES backend regardless of the browser's
  // timezone. Offset calendar dates in UTC so DST and ISO-year rollover agree.
  function isoWeek(date, offsetWeeks = 0) {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Europe/Warsaw', year: 'numeric', month: '2-digit', day: '2-digit'
    }).formatToParts(date);
    const p = Object.fromEntries(parts.map(part => [part.type, part.value]));
    const x = new Date(Date.UTC(Number(p.year), Number(p.month) - 1, Number(p.day) + 7 * offsetWeeks));
    const day = x.getUTCDay() || 7;
    x.setUTCDate(x.getUTCDate() + 4 - day);
    const year = new Date(Date.UTC(x.getUTCFullYear(), 0, 1));
    const week = Math.ceil((((x - year) / 86400000) + 1) / 7);
    return `${x.getUTCFullYear()}-W${String(week).padStart(2, '0')}`;
  }
  async function json(url) {
    const response = await fetch(`${url}?v=${Date.now()}`, { cache: 'no-store' });
    if (!response.ok) throw new Error(url);
    return response.json();
  }
  async function readWeek(id) {
    const week = await json(`/data/investments/weekly/${id}.json`);
    if (week?.week_id !== id || !Array.isArray(week.instruments)) throw new Error(`Invalid weekly ledger: ${id}`);
    return week;
  }
  async function loadWeeks(now) {
    const ids = Array.from({length: 27}, (_, i) => isoWeek(now, 1 - i));
    const out = [];
    await Promise.all(ids.map(id => readWeek(id).then(week => out.push(week)).catch(() => {})));
    return out.sort((a, b) => b.week_id.localeCompare(a.week_id));
  }
  async function loadQuarantine() {
    try { return await json('/data/investments/public_quarantine.json'); }
    catch (_) { return { records: [] }; }
  }
  function quarantineMap(data) {
    const map = new Map();
    for (const row of Array.isArray(data?.records) ? data.records : []) {
      if (!['withheld', 'no_trade_invalid_settlement'].includes(row?.public_status)) continue;
      map.set(`${row.week_id}/${row.instrument_id}`, row);
    }
    return map;
  }
  function pendingEntryContractIssues(item) {
    const pending = item?.pending_entry_decision;
    const state = tradeStatus(item);
    if (pending == null) return state === 'pending' ? ['pending_missing_decision'] : [];
    if (typeof pending !== 'object' || !pending.decision || typeof pending.decision !== 'object') return ['invalid_pending_entry_contract'];
    const pendingDirection = String(pending.decision.direction || '').toLowerCase();
    const decidedAt = parseTime(pending.decided_at);
    const entryNotBefore = parseTime(pending.entry_not_before);
    const issues = [];
    if (!['long', 'short'].includes(pendingDirection)) issues.push('pending_missing_direction');
    if (!decidedAt || !entryNotBefore) issues.push('pending_missing_timestamp');
    else if (entryNotBefore < decidedAt) issues.push('pending_entry_before_decision');
    return issues;
  }
  function plannedEntryIsValid(week, item, now = new Date()) {
    if (!week || dir(item) === 'neutral' || good(item.entry_price) !== null) return false;
    const state = tradeStatus(item);
    if (!['planned', 'pending'].includes(state)) return false;
    const deadline = parseTime(week?.market_window?.exit_target_local);
    if (!deadline || now >= deadline) return false;
    return pendingEntryContractIssues(item).length === 0;
  }
  function integrityIssues(item, methodVersion = null, week = null) {
    const issues = [];
    const entry = good(item.entry_price);
    const exit = good(item.exit_price);
    const side = entry !== null ? executedDir(item) : dir(item);
    const entryAt = parseTime(item.entry_captured_at);
    const exitAt = parseTime(item.exit_captured_at);
    const plan = riskPlan(item);
    const state = tradeStatus(item);
    const pendingIssues = pendingEntryContractIssues(item);

    if (side !== 'neutral' && entry === null) {
      const executionFree = exit === null && noEntryLifecycleStates.has(state);
      if (!executionFree || (['planned', 'pending'].includes(state) && !plannedEntryIsValid(week, item))) {
        issues.push('directional_missing_entry');
      }
    }
    issues.push(...pendingIssues);
    if (entry !== null && !entryAt) issues.push('missing_entry_timestamp');
    if (exit !== null && !exitAt) issues.push('missing_exit_timestamp');
    if (entryAt && exitAt && exitAt < entryAt) issues.push('exit_before_entry');
    if (state === 'open' && exit !== null) issues.push('open_has_exit');
    if (state === 'closed' && exit === null) issues.push('closed_missing_exit');

    if (entry !== null && plan.sl !== null && plan.tp !== null) {
      if (side === 'long' && !(plan.sl < entry && entry < plan.tp)) issues.push('invalid_long_risk_order');
      if (side === 'short' && !(plan.tp < entry && entry < plan.sl)) issues.push('invalid_short_risk_order');
    }
    if (entry !== null && exit !== null && side !== 'neutral') {
      const expected = calculatedMetrics(item, exit, methodVersion);
      const unitTolerance = item.instrument_id === 'eurusd' ? 0.15 : 0.05;
      if (n(item.result_units) !== null && !closeEnough(n(item.result_units), expected.units, unitTolerance)) issues.push('result_units_mismatch');
      if (n(item.result_percent) !== null && !closeEnough(n(item.result_percent), expected.percent, 0.02)) issues.push('result_percent_mismatch');
      if (n(item.result_value) !== null && !closeEnough(n(item.result_value), expected.value, 0.05)) issues.push('result_value_mismatch');
    }
    return issues;
  }
  function approvedItem(item, row) {
    if (!row?.manual_public_result) return item;
    return {
      ...item,
      entry_price: row.entry_price ?? item.entry_price,
      exit_price: row.exit_price ?? item.exit_price,
      result_value: row.result_value ?? item.result_value,
      result_units: row.result_units ?? item.result_units,
      result_percent: row.result_percent ?? item.result_percent,
      trade_status: 'closed',
    };
  }
  function auditState(week, item, quarantine) {
    const explicit = quarantine.get(`${week.week_id}/${item.instrument_id}`) || null;
    if (explicit?.manual_public_result) return { withheld: false, reason: '', issues: [], item: approvedItem(item, explicit) };
    const issues = integrityIssues(item, week.method_version || null, week);
    // Historical economic records (and their seals) are immutable. This
    // publication-only correction is allowed only for a real chronology
    // violation, never to relabel a valid executed trade as NO TRADE.
    if (explicit?.public_status === 'no_trade_invalid_settlement'
        && explicit.reason_code === 'exit_before_entry'
        && issues.includes('exit_before_entry')) {
      return { withheld: true, correctedNoTrade: true, reason:
        L === 'pl' ? explicit.reason_pl : explicit.reason_en, issues, item };
    }
    if (explicit || issues.length) {
      return { withheld: true, reason: explicit?.reason || `${T.auditText} [${issues.join(', ')}]`, issues, item };
    }
    return { withheld: false, reason: '', issues: [], item };
  }
  function liveRecord(live, id) {
    return (((live || {}).prices || {})[id] || {});
  }
  function livePrice(live, id) {
    return good(liveRecord(live, id).price);
  }
  function liveTimestamp(live, id) {
    const record = liveRecord(live, id);
    return record.current_price_updated_at || record.timestamp || '';
  }
  function fmtTime(value) {
    if (!value) return '';
    const date = new Date(String(value));
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString(L === 'pl' ? 'pl-PL' : 'en-GB', {
      timeZone: 'Europe/Warsaw', day: '2-digit', month: '2-digit', year: 'numeric',
      hour: '2-digit', minute: '2-digit',
    });
  }
  function liveIsStale(live) {
    const date = new Date(String((live || {}).updated_at || ''));
    return Number.isNaN(date.getTime()) || Date.now() - date.getTime() > 45 * 60 * 1000;
  }
  function card(item, live, state, sourceWeekId = null) {
    const currentRecord = liveRecord(live, item.instrument_id);
    const current = livePrice(live, item.instrument_id);
    const currentTime = fmtTime(liveTimestamp(live, item.instrument_id));
    const currentSource = String(currentRecord.source || '').toLowerCase();
    const currentLabel = item.instrument_id === 'eurusd' && (currentRecord.fresh !== true || currentSource.includes('fxapi'))
      ? T.lastPrice
      : T.price;
    if (state.sourceUnavailable) {
      const sourceLabel = sourceWeekId ? `${label(item)} · ${T.carriedFrom} ${sourceWeekId}` : label(item);
      return `<article class="card neutral integrity-withheld" data-executed-state="unavailable"><div class="head"><div><p>${esc(sourceLabel)}</p><h3>${esc(T.sourcePending)}</h3></div></div><p>${esc(T.sourcePendingText)}</p></article>`;
    }
    if (state.correctedNoTrade) {
      return `<article class="card neutral integrity-corrected"><div class="head"><div><p>${esc(label(item))}</p><h3>${esc(T.correctedNoTrade)}</h3></div></div><dl class="grid"><div class="cell big"><dt>${esc(T.pnl)}</dt><dd class="neutral">${esc(T.no)}</dd></div><div class="cell"><dt>${esc(T.status)}</dt><dd>${esc(T.correctedNoTrade)}</dd></div><div class="cell big"><dt>${esc(T.correctedResult)}</dt><dd>${esc(state.reason)}</dd></div></dl></article>`;
    }
    if (state.withheld) {
      return `<article class="card ${esc(dir(item))} integrity-withheld"><div class="head"><div><p>${esc(label(item))}</p><h3>${esc(dirText(item))}</h3></div></div><dl class="grid"><div class="cell big"><dt>${T.pnl}</dt><dd class="neutral">${esc(T.withheld)}</dd></div><div class="cell"><dt>${T.status}</dt><dd>${esc(T.audit)}</dd></div><div class="cell big"><dt>${T.audit}</dt><dd>${esc(state.reason)}</dd></div></dl></article>`;
    }
    item = state.item;
    // Public tickets report executions, never internal plans or pending re-entries.
    // Preserve a verified closed leg even if the engine is considering another entry.
    const closed = hasClose(item);
    const open = hasOpen(item);
    const quote = `<div class="now"><span>${currentLabel}</span><strong>${esc(fmt(current, item.instrument_id))}</strong><small>${currentTime ? esc(`${T.priceTime}: ${currentTime}`) : T.no}</small></div>`;
    if (!closed && !open) {
      // No entry price, direction, nominal, risk, status or plan on an empty ticket.
      // The live quote remains independent of the trade lifecycle.
      return `<article class="card neutral" data-executed-state="flat"><div class="head"><div><p>${esc(label(item))}</p><h3>${esc(T.flat)}</h3></div></div>${quote}</article>`;
    }
    const cardDirection = executedDir(item);
    const cardDirectionText = executedDirText(item);
    const mark = closed ? item.exit_price : current;
    const result = metrics(item, mark);
    const value = result?.value ?? null;
    const risk = riskPlan(item);
    const closeValue = closed ? esc(fmt(item.exit_price, item.instrument_id)) : T.no;
    const sourceLabel = sourceWeekId ? `${label(item)} · ${T.carriedFrom} ${sourceWeekId}` : label(item);
    const displayedLabel = state.lastKnown ? `${sourceLabel} · ${T.lastRecorded}` : sourceLabel;
    return `<article class="card ${esc(cardDirection)}" data-executed-state="${closed ? 'closed' : 'open'}"><div class="head"><div><p>${esc(displayedLabel)}</p><h3>${esc(cardDirectionText)}</h3></div></div>${quote}<dl class="grid"><div class="cell"><dt>${T.open}</dt><dd>${esc(fmt(item.entry_price, item.instrument_id))}</dd></div><div class="cell"><dt>${T.close}</dt><dd>${closeValue}</dd></div><div class="cell"><dt>${T.notional}</dt><dd>${esc(notionalText(item))}</dd></div><div class="cell"><dt>${T.status}</dt><dd>${esc(closed ? T.closed : T.active)}</dd></div><div class="cell"><dt>${T.sl}</dt><dd>${esc(fmt(risk.sl, item.instrument_id))}</dd></div><div class="cell"><dt>${T.tp}</dt><dd>${esc(fmt(risk.tp, item.instrument_id))}</dd></div><div class="cell big"><dt>${T.rr}</dt><dd>${esc(rrText(risk.rr))}</dd></div><div class="cell big"><dt>${T.pnl}</dt><dd class="${tone(value)}">${esc(resultText(item, mark))}</dd></div></dl></article>`;
  }

  let weeksCache = [];
  let quarantineCache = new Map();
  let liveCache = {};
  let exposureCache = {};
  let selectedWeekId = null;
  let followCurrentWeek = true;
  let liveRefreshInFlight = false;
  let lastContractRefresh = 0;
  let lastContractWeek = null;
  const unavailableWeeks = new Set();

  function carryHints(exposure, currentWeek) {
    const actions = exposure?.week_id === currentWeek && Array.isArray(exposure.actions) ? exposure.actions : [];
    return actions.filter(action => action.action === 'keep_prior_week_position'
      && ['eurusd', 'sp500_futures', 'btcusd'].includes(action.instrument_id)
      && /^\d{4}-W\d{2}$/.test(action.prior_week_id)
      && action.prior_week_id < currentWeek);
  }

  function earlierWeeks(weeks, currentWeek) {
    const hinted = new Set(carryHints(exposureCache, currentWeek).map(action => action.prior_week_id));
    return weeks.filter(week => week.week_id < currentWeek)
      .sort((a, b) => b.week_id.localeCompare(a.week_id))
      .filter((week, index) => index < 7 || hinted.has(week.week_id) || week.instruments.some(hasOpen));
  }

  function upsertWeek(week) {
    const index = weeksCache.findIndex(existing => existing.week_id === week.week_id);
    if (index >= 0) weeksCache[index] = week;
    else weeksCache.push(week);
    weeksCache.sort((a, b) => b.week_id.localeCompare(a.week_id));
    unavailableWeeks.delete(week.week_id);
  }

  async function refreshWeek(id) {
    try { upsertWeek(await readWeek(id)); }
    catch (_) { unavailableWeeks.add(id); } // Keep the last confirmed canonical record, if any.
  }

  async function recoverHintedSources(currentWeek, alreadyRequested = new Set()) {
    const ids = new Set(carryHints(exposureCache, currentWeek)
      .map(action => action.prior_week_id)
      .filter(id => !alreadyRequested.has(id) && (unavailableWeeks.has(id) || !weeksCache.some(week => week.week_id === id))));
    await Promise.all(Array.from(ids, refreshWeek));
  }

  function currentView(currentWeek) {
    const actual = weeksCache.find(week => week.week_id === currentWeek);
    if (actual) return actual;
    const carries = earlierWeeks(weeksCache, currentWeek).some(week => week.instruments.some(hasOpen));
    // A view-only shell is permitted only to keep confirmed exposure or an
    // explicit carry hint visible when the new weekly ledger has not loaded.
    if (carries || carryHints(exposureCache, currentWeek).length) {
      return { week_id: currentWeek, instruments: [], ledgerUnavailable: true };
    }
    return null;
  }

  function updateLiveStatus(live, loadFailed = false) {
    const updated = $('updated');
    if (!updated) return;
    if (loadFailed) {
      updated.textContent = T.loadError;
      updated.classList.add('stale');
      updated.setAttribute('role', 'status');
      return;
    }
    const stale = liveIsStale(live);
    updated.textContent = stale ? '' : `${T.updated}: ${fmtTime(live.updated_at || '')}`;
    updated.classList.toggle('stale', stale);
    updated.setAttribute('role', 'status');
  }

  // A weekly file is the original execution ledger, not the current exposure
  // boundary. Project a carried open leg from its own source week only into the
  // current week's unexecuted slot. Never copy it into history or alter a ledger.
  function displayRows(selected, weeks, quarantine, currentWeek) {
    const isCurrent = selected.week_id === currentWeek;
    const earlier = earlierWeeks(weeks, currentWeek);
    const hints = carryHints(exposureCache, currentWeek);
    const carry = new Map();
    const missing = new Map();
    if (isCurrent) {
      // Only a canonical OPEN record can create an OPEN card. A report merely
      // identifies which source to fetch; it never creates execution facts.
      for (const source of earlier) {
        for (const item of source.instruments || []) {
          if (!hasOpen(item) || carry.has(item.instrument_id)) continue;
          carry.set(item.instrument_id, {
            item, state: {...auditState(source, item, quarantine), lastKnown: unavailableWeeks.has(source.week_id)},
            sourceWeekId: source.week_id
          });
        }
      }
      for (const hint of hints) {
        if (carry.has(hint.instrument_id)) continue;
        const source = weeks.find(week => week.week_id === hint.prior_week_id);
        // A confirmed source closure or unexecuted row takes precedence over
        // a stale hint. Missing/malformed execution evidence remains unknown.
        if (source?.instruments.some(item => item.instrument_id === hint.instrument_id &&
            (hasClose(item) || (noEntryLifecycleStates.has(tradeStatus(item)) && good(item.entry_price) === null)))) continue;
        const labels = { eurusd: 'EUR/USD', sp500_futures: 'S&P 500 futures', btcusd: 'BTC/USD' };
        const item = selected.instruments.find(row => row.instrument_id === hint.instrument_id)
          || { instrument_id: hint.instrument_id, label_pl: labels[hint.instrument_id], label_en: labels[hint.instrument_id] };
        missing.set(hint.instrument_id, { item, state: { sourceUnavailable: true }, sourceWeekId: hint.prior_week_id });
      }
    }
    const seen = new Set();
    const rows = selected.instruments.map(item => {
      seen.add(item.instrument_id);
      if (isCurrent && noEntryLifecycleStates.has(tradeStatus(item))
          && good(item.entry_price) === null && good(item.exit_price) === null) {
        const projected = carry.get(item.instrument_id) || missing.get(item.instrument_id);
        if (projected) return projected;
      }
      return { item, state: {...auditState(selected, item, quarantine), lastKnown: unavailableWeeks.has(selected.week_id)}, sourceWeekId: null };
    });
    // The new-week ledger may have no row for a carried instrument (or may
    // not yet exist). Append only canonical carried records or explicit
    // unverified hints, never a manufactured flat/closed instrument.
    for (const [id, row] of [...carry, ...missing]) {
      if (!seen.has(id)) rows.push(row);
      seen.add(id);
    }
    return rows;
  }

  function render() {
    const currentWeek = isoWeek(new Date());
    const liveView = currentView(currentWeek);
    const available = liveView?.ledgerUnavailable
      ? [liveView, ...weeksCache].sort((a, b) => b.week_id.localeCompare(a.week_id))
      : weeksCache;
    const selected = (followCurrentWeek ? liveView : available.find(week => week.week_id === selectedWeekId))
      || available.find(week => week.week_id < currentWeek) || available[0];
    if (!selected) return;
    selectedWeekId = selected.week_id;

    let total = 0, wins = 0, losses = 0, closed = 0;
    const rows = [];
    for (const week of weeksCache) {
      for (const original of (week.instruments || [])) {
        const state = auditState(week, original, quarantineCache);
        if (state.withheld) continue;
        const item = state.item;
        if (!hasClose(item)) continue;
        const value = metrics(item, item.exit_price)?.value ?? null;
        if (value === null) continue;
        total += value; closed += 1;
        if (value > 0) wins += 1;
        if (value < 0) losses += 1;
        rows.push(`<tr><td>${esc(week.week_id)}</td><td>${esc(label(item))}</td><td>${esc(executedDirText(item))}</td><td>${esc(fmt(item.entry_price, item.instrument_id))}</td><td>${esc(fmt(item.exit_price, item.instrument_id))}</td><td class="${tone(value)}">${esc(resultText(item, item.exit_price))}</td></tr>`);
      }
    }

    const tabs = available.slice(0, 8).map((week, index) => {
      const active = week.week_id === selected.week_id;
      const suffix = index === 0 && week.forecast_status === 'scheduled' ? ` · ${T.next}` : '';
      return `<button type="button" class="week-tab ${active ? 'active' : ''}" aria-pressed="${active}" onclick="window.BR_WEEKLY_SELECT('${esc(week.week_id)}')">${esc(week.week_id + suffix)}</button>`;
    }).join('');

    const displayed = displayRows(selected, weeksCache, quarantineCache, currentWeek);
    const cards = displayed.map(({ item, state, sourceWeekId }) =>
      card(item, liveCache, state, sourceWeekId)).join('');

    const ledgerNotice = selected.ledgerUnavailable || unavailableWeeks.has(selected.week_id)
      ? `<p role="status">${esc(T.ledgerPending)}</p>` : '';
    $('app').innerHTML = `<section class="panel weekly-week-selector"><div class="week-tabs">${tabs}</div></section><section class="panel weekly-positions"><h2>${T.current}: ${esc(selected.week_id)}</h2>${ledgerNotice}<div class="cards">${cards}</div></section><section class="panel weekly-performance"><h2>${T.summary}</h2><div class="summary-top"><div class="kpi"><span>${T.total}</span><strong class="${tone(total)}">${esc(money(total))}</strong></div><div class="kpi"><span>${T.wins}</span><strong>${wins} / ${losses}</strong><small>${closed ? Math.round(wins / closed * 100) : 0}%</small></div></div><details class="history"><summary>${T.history}</summary><table><thead><tr><th>${T.week}</th><th>${T.instrument}</th><th>${T.position}</th><th>${T.open}</th><th>${T.close}</th><th>${T.result}</th></tr></thead><tbody>${rows.join('') || `<tr><td colspan="6">${T.no}</td></tr>`}</tbody></table></details></section><p class="legal">${T.legal}</p>`;
    // Downstream live-price and execution-time decorators must read the same
    // canonical item as the rendered ticket, not the empty current-week slot.
    document.dispatchEvent(new CustomEvent('br:weekly-rendered', {
      detail: { ...selected, instruments: displayed.map(({ item, state }) => state.item || item) }
    }));
  }

  window.BR_WEEKLY_SELECT = (weekId) => {
    const currentWeek = isoWeek(new Date());
    if (weeksCache.some(week => week.week_id === weekId) || (weekId === currentWeek && currentView(currentWeek))) {
      followCurrentWeek = weekId === currentWeek;
      selectedWeekId = weekId;
      render();
    }
  };
  window.BR_WEEKLY_INTEGRITY = { integrityIssues, auditState, plannedEntryIsValid, pendingEntryContractIssues, executedDir };

  async function refreshContracts(now) {
    const currentWeek = isoWeek(now);
    lastContractRefresh = Date.now();
    lastContractWeek = currentWeek;
    // The immediate predecessor is always re-read, even if its cached slot
    // was still flat just before midnight. Existing carried ledgers are also
    // polled until a genuine close is visible in the original source.
    const ids = new Set([currentWeek, isoWeek(now, -1)]);
    for (const week of earlierWeeks(weeksCache, currentWeek)) {
      if (week.instruments.some(hasOpen)) ids.add(week.week_id);
    }
    for (const action of carryHints(exposureCache, currentWeek)) ids.add(action.prior_week_id);
    await Promise.all([
      ...Array.from(ids, refreshWeek),
      json('/data/investments/multi_instrument_exposure_report_v5.json')
        .then(exposure => { exposureCache = exposure; }).catch(() => {}),
      json('/data/investments/public_quarantine.json')
        .then(quarantine => { quarantineCache = quarantineMap(quarantine); }).catch(() => {}),
    ]);
    // On the same cycle, recover a source identified by the newest report.
    await recoverHintedSources(currentWeek, ids);
  }

  async function refreshLive() {
    if (liveRefreshInFlight || document.hidden) return;
    liveRefreshInFlight = true;
    try {
      const now = new Date();
      const contractDue = isoWeek(now) !== lastContractWeek || Date.now() - lastContractRefresh > 60_000;
      let priceFailed = false;
      await Promise.all([
        json('/data/investments/live_prices.json')
          .then(live => { liveCache = live; }).catch(() => { priceFailed = true; }),
        contractDue ? refreshContracts(now) : Promise.resolve()
      ]);
      updateLiveStatus(liveCache, priceFailed);
      render();
    } catch (_) {
      updateLiveStatus(liveCache, true);
    } finally {
      liveRefreshInFlight = false;
    }
  }

  async function main() {
    try {
      const now = new Date();
      const currentWeek = isoWeek(now);
      let priceFailed = false;
      const [live, weeks, quarantine, exposure] = await Promise.all([
        json('/data/investments/live_prices.json').catch(() => { priceFailed = true; return {}; }),
        loadWeeks(now),
        loadQuarantine(),
        json('/data/investments/multi_instrument_exposure_report_v5.json').catch(() => ({})),
      ]);
      liveCache = live;
      exposureCache = exposure;
      lastContractRefresh = Date.now();
      lastContractWeek = currentWeek;
      weeksCache = weeks;
      quarantineCache = quarantineMap(quarantine);
      await recoverHintedSources(currentWeek);
      updateLiveStatus(live, priceFailed);
      render();
    } catch (_) {
      updateLiveStatus(liveCache, true);
    }
  }

  main();
  setInterval(refreshLive, 30 * 1000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshLive(); });
}());
'use strict';

import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const script = fs.readFileSync(new URL('../scripts/home-intelligence-layout.js', import.meta.url), 'utf8');

function element(tag) {
  return {
    tag, className: '', children: [], parentNode: null, textContent: '',
    setAttribute() {},
    append(...items) {
      for (const item of items) {
        item.parentNode = this;
        this.children.push(item);
      }
    },
    appendChild(item) { this.append(item); return item; },
    remove() {
      if (!this.parentNode) return;
      const siblings = this.parentNode.children;
      const index = siblings.indexOf(this);
      if (index >= 0) siblings.splice(index, 1);
      this.parentNode = null;
    },
    querySelector(selector) {
      if (selector.includes(' ')) {
        const [parentSelector, childTag] = selector.split(/\s+/);
        const parent = this.querySelector(parentSelector);
        return parent?.children.find(child => child.tag === childTag) ?? null;
      }
      if (selector === 'h1') return this.children.find(child => child.tag === 'h1') ?? null;
      if (!selector.startsWith('.')) return null;
      const className = selector.slice(1);
      const descendants = [...this.children];
      while (descendants.length) {
        const child = descendants.shift();
        if (child.className?.split(' ').includes(className)) return child;
        descendants.push(...child.children);
      }
      return null;
    }
  };
}

function run(fetcher, lang = 'pl') {
  const head = element('main');
  const box = element('div');
  const heading = element('h1');
  heading.textContent = lang === 'pl' ? 'Najnowsze briefy' : 'Latest briefs';
  const oldEyebrow = element('span');
  oldEyebrow.className = 'home-intelligence-eyebrow';
  box.append(heading, oldEyebrow);
  const styles = element('head');
  const document = {
    documentElement: { lang },
    body: element('body'),
    head: styles,
    getElementById() { return null; },
    querySelector(selector) { return selector === '.main-head' ? head : selector === '.main-head .section-head > div' ? box : null; },
    createElement: element
  };
  const calls = [];
  vm.runInNewContext(script, {
    document, window: {},
    Date, Intl, console,
    fetch: (...args) => {
      calls.push(args[0]);
      return fetcher(...args);
    }
  });
  return { head, calls, heading, box, styles };
}

const today = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Europe/Warsaw',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit'
}).format(new Date());

const valid = {
  date: today,
  author: 'AXIOM',
  brand: 'BriefRooms',
  pl: '„Nowa, potwierdzona myśl opublikowana dzisiaj.”',
  en: '“A new, verified thought published today.”'
};

const flush = () => new Promise(resolve => setImmediate(resolve));

test('an explicitly marked archival quote is always visible while fresh data loads', () => {
  const { head, calls } = run(() => new Promise(() => {}));
  const card = head.querySelector('.axiom-thought');
  assert.ok(card);
  assert.equal(card.querySelector('.axiom-thought__signature').children[1].textContent, 'BriefRooms · Archiwum 2026-09-24');
  assert.equal(calls.length, 1);
});

test('renders canonical AXIOM data only for the Warsaw publication date', async () => {
  const { head, calls } = run(async () => ({ ok: true, json: async () => valid }));
  await flush();
  const card = head.querySelector('.axiom-thought');
  assert.ok(card);
  assert.equal(card.querySelector('.axiom-thought__quote').textContent, valid.pl);
  assert.equal(calls.length, 1);
});

test('stale canonical data is labeled archival, never presented as fresh', async () => {
  const stale = { ...valid, date: '2026-09-15' };
  const { head, calls } = run(async () => ({ ok: true, json: async () => stale }));
  await flush();
  const card = head.querySelector('.axiom-thought');
  assert.ok(card);
  assert.equal(card.querySelector('.axiom-thought__quote').textContent, stale.pl);
  assert.equal(card.querySelector('.axiom-thought__signature').children[1].textContent, 'BriefRooms · Archiwum 2026-09-15');
  assert.equal(calls.length, 1);
  assert.ok(!calls[0].includes('reserve'));
});

test('unavailable feed retains only an explicitly dated archival edition', async () => {
  const { head } = run(async () => { throw Error('offline'); });
  await flush();
  assert.equal(head.querySelector('.axiom-thought__signature').children[1].textContent, 'BriefRooms · Archiwum 2026-09-24');
});

test('partial response never disguises a historical sentence as current', async () => {
  const { head } = run(async () => ({ ok: true, json: async () => ({ ...valid, en: '' }) }));
  await flush();
  assert.equal(head.querySelector('.axiom-thought__signature').children[1].textContent, 'BriefRooms · Archiwum 2026-09-24');
});

for (const [lang, title] of [['pl', 'Najnowsze briefy'], ['en', 'Latest briefs']]) {
  test(`uses one concise homepage heading and an in-flow AXIOM quote (${lang})`, async () => {
    const { head, heading, box, styles } = run(async () => ({ok:true,json:async()=>valid}), lang);
    await flush();
    assert.equal(heading.textContent,title);
    assert.equal(box.querySelector('.home-intelligence-eyebrow'),null);
    assert.ok(head.querySelector('.axiom-thought'));
    const css = styles.children[0].textContent;
    assert.match(css,/grid-row:1\/span 2;position:static/);
    assert.match(css,/@media\(max-width:1100px\)/);
    assert.doesNotMatch(css,/\.axiom-thought\{position:absolute/);
  });
}

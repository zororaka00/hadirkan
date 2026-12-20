import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../src/static/js/app.js', import.meta.url), 'utf8');

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    contains: name => set.has(name),
    toggle: (name, force) => {
      const next = force === undefined ? !set.has(name) : Boolean(force);
      if (next) set.add(name);
      else set.delete(name);
      return next;
    }
  };
}

function makeEl(tag, opts = {}) {
  const attrs = new Map(Object.entries(opts.attrs || {}));
  const el = {
    tagName: tag.toUpperCase(),
    type: opts.type || '',
    value: opts.value ?? '',
    hidden: Boolean(opts.hidden),
    disabled: Boolean(opts.disabled),
    textContent: opts.textContent || '',
    className: opts.className || '',
    dataset: { ...(opts.dataset || {}) },
    classList: makeClassList(opts.classes || []),
    children: [],
    parent: null,
    append(...nodes) {
      for (const n of nodes) {
        n.parent = el;
        el.children.push(n);
      }
    },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    matches(sel) {
      if (sel === 'button') return el.tagName === 'BUTTON';
      if (sel === 'input') return el.tagName === 'INPUT';
      if (sel === '.secret-field') return el.classList.contains('secret-field');
      if (sel === '.shell') return el.classList.contains('shell');
      if (sel === '.nav-backdrop') return el.classList.contains('nav-backdrop');
      if (sel === '[data-nav-toggle]') return 'navToggle' in el.dataset;
      if (sel === '[data-nav-close]') return 'navClose' in el.dataset;
      if (sel === '[data-toggle-secret]') return 'toggleSecret' in el.dataset;
      if (sel === '[data-table]') return 'table' in el.dataset;
      if (sel === '[data-table-search]') return 'tableSearch' in el.dataset;
      if (sel === '[data-table-filter]') return 'tableFilter' in el.dataset;
      if (sel === '[data-table-size]') return 'tableSize' in el.dataset;
      if (sel === '[data-table-reset]') return 'tableReset' in el.dataset;
      if (sel === '[data-table-info]') return 'tableInfo' in el.dataset;
      if (sel === '[data-table-pages]') return 'tablePages' in el.dataset;
      if (sel === '[data-empty-filtered]') return 'emptyFiltered' in el.dataset;
      if (sel === 'tbody tr[data-row]') return el.tagName === 'TR' && 'row' in el.dataset;
      return false;
    },
    closest(sel) {
      let cur = el;
      while (cur) {
        if (cur.matches(sel)) return cur;
        cur = cur.parent;
      }
      return null;
    },
    querySelectorAll(sel) {
      const out = [];
      const walk = node => {
        for (const child of node.children) {
          if (child.matches(sel)) out.push(child);
          walk(child);
        }
      };
      walk(el);
      return out;
    },
    querySelector(sel) { return el.querySelectorAll(sel)[0] || null; },
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === el) return true;
        cur = cur.parent;
      }
      return false;
    }
  };
  return el;
}

function mountApp(root, pathname = '/admin/employees') {
  const listeners = new Map();
  const doc = {
    body: root,
    activeElement: null,
    addEventListener(name, fn) {
      if (!listeners.has(name)) listeners.set(name, []);
      listeners.get(name).push(fn);
    },
    querySelector: sel => root.querySelector(sel),
    querySelectorAll: sel => root.querySelectorAll(sel),
    createElement: tag => makeEl(tag)
  };
  runInNewContext(source, {
    URLSearchParams,
    location: { pathname, search: '', replace() {}, reload() {} },
    history: { replaceState() {} },
    window: { addEventListener() {} },
    document: doc,
    FormData: class { *[Symbol.iterator]() {} },
    setTimeout() {},
    clearTimeout() {},
    fetch: async () => ({ ok: true, json: async () => ({}) })
  });
  return {
    emit(name, event) {
      for (const fn of listeners.get(name) || []) fn(event);
    }
  };
}

test('password and PIN eye toggle switches visibility and aria attributes', () => {
  const root = makeEl('body');
  const wrap = makeEl('span', { classes: ['secret-field'] });
  const input = makeEl('input', { type: 'password' });
  const btn = makeEl('button', {
    dataset: { toggleSecret: '' },
    attrs: { 'aria-label': 'Show PIN', 'aria-pressed': 'false' }
  });
  wrap.append(input, btn);
  root.append(wrap);

  const app = mountApp(root, '/login');
  app.emit('click', { target: btn });
  assert.equal(input.type, 'text');
  assert.equal(btn.getAttribute('aria-pressed'), 'true');
  assert.equal(btn.getAttribute('aria-label'), 'Hide PIN');

  app.emit('click', { target: btn });
  assert.equal(input.type, 'password');
  assert.equal(btn.getAttribute('aria-pressed'), 'false');
  assert.equal(btn.getAttribute('aria-label'), 'Show PIN');
});

test('mobile hamburger menu opens and closes via toggle, backdrop, and Escape', () => {
  const root = makeEl('body');
  const shell = makeEl('div', { classes: ['shell'] });
  const toggle = makeEl('button', {
    dataset: { navToggle: '' },
    attrs: { 'aria-expanded': 'false', 'aria-label': 'Open menu' }
  });
  const backdrop = makeEl('div', {
    classes: ['nav-backdrop'],
    dataset: { navClose: '' },
    hidden: true
  });
  const closeBtn = makeEl('button', { dataset: { navClose: '' } });
  shell.append(toggle, backdrop, closeBtn);
  root.append(shell);

  const app = mountApp(root, '/admin/dashboard');
  app.emit('click', { target: toggle });
  assert.equal(shell.classList.contains('nav-open'), true);
  assert.equal(backdrop.hidden, false);
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');

  app.emit('click', { target: backdrop });
  assert.equal(shell.classList.contains('nav-open'), false);
  assert.equal(backdrop.hidden, true);
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');

  app.emit('click', { target: toggle });
  assert.equal(shell.classList.contains('nav-open'), true);
  app.emit('keydown', { key: 'Escape' });
  assert.equal(shell.classList.contains('nav-open'), false);
});

test('data table paginates by default 10, supports 10/25/50/100, filters, resets, and survives HTMX swap', () => {
  function buildTable(count) {
    const box = makeEl('div', { dataset: { table: 'employees', defaultSize: '10' } });
    const search = makeEl('input', { dataset: { tableSearch: '' }, value: '' });
    const statusFilter = makeEl('select', { dataset: { tableFilter: 'status' }, value: '' });
    const reset = makeEl('button', { dataset: { tableReset: '' }, hidden: true });
    const size = makeEl('select', { dataset: { tableSize: '' }, value: '10' });
    const info = makeEl('span', { dataset: { tableInfo: '' } });
    const pages = makeEl('div', { dataset: { tablePages: '' } });
    const tbody = makeEl('tbody');
    const rows = [];
    for (let i = 1; i <= count; i++) {
      const active = i % 2 === 1 ? 'Active' : 'Inactive';
      const row = makeEl('tr', {
        dataset: {
          row: '',
          search: `staff ${i} 0855000${i}`,
          status: active
        }
      });
      rows.push(row);
      tbody.append(row);
    }
    const emptyFiltered = makeEl('tr', { dataset: { emptyFiltered: '' }, hidden: true });
    tbody.append(emptyFiltered);
    box.append(search, statusFilter, reset, tbody, size, info, pages);
    return { box, search, statusFilter, reset, size, info, pages, rows, emptyFiltered };
  }

  const root = makeEl('body');
  const first = buildTable(30);
  root.append(first.box);

  const app = mountApp(root, '/admin/employees');

  // Default 10 per page
  assert.equal(first.rows.filter(r => !r.hidden).length, 10);
  assert.equal(first.info.textContent, 'Showing 1 to 10 of 30');
  assert.equal(first.info.textContent.includes('-'), false);

  // Move to page 2 via Next
  const nextBtn = first.pages.children.find(c => c.dataset.tablePage === 'next');
  app.emit('click', { target: nextBtn });
  assert.equal(first.rows[0].hidden, true);
  assert.equal(first.rows[10].hidden, false);
  assert.equal(first.info.textContent, 'Showing 11 to 20 of 30');

  // Switch page size to 25
  first.size.value = '25';
  app.emit('change', { target: first.size });
  assert.equal(first.rows.filter(r => !r.hidden).length, 25);
  assert.equal(first.info.textContent, 'Showing 1 to 25 of 30');

  // Switch page size to 50 and 100
  first.size.value = '50';
  app.emit('change', { target: first.size });
  assert.equal(first.rows.filter(r => !r.hidden).length, 30);
  first.size.value = '100';
  app.emit('change', { target: first.size });
  assert.equal(first.rows.filter(r => !r.hidden).length, 30);

  // Back to 10 and filter by status=Active (15 matches)
  first.size.value = '10';
  app.emit('change', { target: first.size });
  first.statusFilter.value = 'Active';
  app.emit('change', { target: first.statusFilter });
  assert.equal(first.reset.hidden, false);
  assert.equal(first.info.textContent, 'Showing 1 to 10 of 15');

  // Search narrows further (odd rows containing '2': 21, 23, 25, 27, 29 -> 5 rows)
  first.search.value = 'staff 2';
  app.emit('input', { target: first.search });
  assert.equal(first.rows.filter(r => !r.hidden).length, 5);

  // HTMX swap preserves search/filter/size state on fresh DOM
  root.children = [];
  const swapped = buildTable(30);
  root.append(swapped.box);
  app.emit('htmx:afterSwap', { target: root });
  assert.equal(swapped.search.value, 'staff 2');
  assert.equal(swapped.statusFilter.value, 'Active');
  assert.equal(swapped.rows.filter(r => !r.hidden).length, 5);

  // Non-matching search displays emptyFiltered row
  swapped.search.value = 'nobody-here';
  app.emit('input', { target: swapped.search });
  assert.equal(swapped.emptyFiltered.hidden, false);
  assert.equal(swapped.info.textContent, 'Showing 0 of 0');

  // Reset restores all rows on page 1
  app.emit('click', { target: swapped.reset });
  assert.equal(swapped.reset.hidden, true);
  assert.equal(swapped.emptyFiltered.hidden, true);
  assert.equal(swapped.info.textContent, 'Showing 1 to 10 of 30');
});

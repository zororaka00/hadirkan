import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const source = ['core','admin'].map(file => readFileSync(new URL('../src/static/js/' + file + '.js', import.meta.url), 'utf8')).join('\n');

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (...names) => { for (const n of names) set.add(n); },
    remove: (...names) => { for (const n of names) set.delete(n); },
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
  const listeners = new Map();
  const el = {
    tagName: tag.toUpperCase(),
    id: opts.id || '',
    type: opts.type || '',
    name: opts.name || '',
    value: opts.value ?? '',
    hidden: Boolean(opts.hidden),
    disabled: Boolean(opts.disabled),
    open: Boolean(opts.open),
    textContent: opts.textContent || '',
    innerHTML: '',
    className: opts.className || '',
    dataset: { ...(opts.dataset || {}) },
    classList: makeClassList(opts.classes || (opts.className ? opts.className.split(/\s+/) : [])),
    style: { vars: {}, setProperty(k, v) { this.vars[k] = v; } },
    children: [],
    parent: null,
    get parentNode() { return el.parent; },
    append(...nodes) {
      for (const n of nodes) {
        if (n.parent && n.parent !== el) {
          const i = n.parent.children.indexOf(n);
          if (i >= 0) n.parent.children.splice(i, 1);
        }
        n.parent = el;
        if (!el.children.includes(n)) el.children.push(n);
      }
    },
    replaceChildren(...nodes) {
      for (const child of el.children) child.parent = null;
      el.children = [];
      el.append(...nodes);
    },
    remove() {
      if (!el.parent) return;
      const i = el.parent.children.indexOf(el);
      if (i >= 0) el.parent.children.splice(i, 1);
      el.parent = null;
    },
    addEventListener(name, fn) {
      if (!listeners.has(name)) listeners.set(name, []);
      listeners.get(name).push(fn);
    },
    removeEventListener(name, fn) {
      if (!listeners.has(name)) return;
      listeners.set(name, listeners.get(name).filter(f => f !== fn));
    },
    dispatch(name, event = {}) {
      for (const fn of [...(listeners.get(name) || [])]) fn(event);
    },
    showModal() { el.open = true; },
    close() {
      if (!el.open) return;
      el.open = false;
      el.dispatch('close', {});
    },
    hasAttribute(k) { return attrs.has(k); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    matches(sel) {
      if (sel === 'button') return el.tagName === 'BUTTON';
      if (sel === 'label') return el.tagName === 'LABEL';
      if (sel === '[type=checkbox]') return el.type === 'checkbox';
      if (sel === '[data-all-branches]') return 'allBranches' in el.dataset;
      if (sel === '[data-all-label]') return 'allLabel' in el.dataset;
      if (sel === '[data-branch-search]') return 'branchSearch' in el.dataset;
      if (sel === '[data-branch-empty]') return 'branchEmpty' in el.dataset;
      if (sel === '[data-branch-count]') return 'branchCount' in el.dataset;
      if (sel === 'input') return el.tagName === 'INPUT';
      if (sel === 'dialog') return el.tagName === 'DIALOG';
      if (sel === 'dialog[open]') return el.tagName === 'DIALOG' && el.open;
      if (sel === '#notice') return el.id === 'notice';
      if (sel === '#confirm-dialog') return el.id === 'confirm-dialog';
      if (sel === '#confirm-title') return el.id === 'confirm-title';
      if (sel === '#credentials') return el.id === 'credentials';
      if (sel === '[name=setup_bundle]') return el.name === 'setup_bundle';
      if (sel === '[name=device_code]') return el.name === 'device_code';
      if (sel === '[name=secret_key]') return el.name === 'secret_key';
      if (sel === '.toast') return el.classList.contains('toast') || el.className.split(/\s+/).includes('toast');
      if (sel === '.secret-field') return el.classList.contains('secret-field');
      if (sel === '.shell') return el.classList.contains('shell');
      if (sel === '[data-branch-picker]') return 'branchPicker' in el.dataset;
      if (sel === '.nav-backdrop') return el.classList.contains('nav-backdrop');
      if (sel === '[data-nav-toggle]') return 'navToggle' in el.dataset;
      if (sel === '[data-nav-close]') return 'navClose' in el.dataset;
      if (sel === '#admin-drawer [data-nav-close]') return 'navClose' in el.dataset;
      if (sel === '[data-toggle-secret]') return 'toggleSecret' in el.dataset;
      if (sel === '[data-table]') return 'table' in el.dataset;
      if (sel === '[data-table-search]') return 'tableSearch' in el.dataset;
      if (sel === '[data-table-filter]') return 'tableFilter' in el.dataset;
      if (sel === '[data-table-size]') return 'tableSize' in el.dataset;
      if (sel === '[data-table-reset]') return 'tableReset' in el.dataset;
      if (sel === '[data-table-info]') return 'tableInfo' in el.dataset;
      if (sel === '[data-table-pages]') return 'tablePages' in el.dataset;
      if (sel === '[data-empty-filtered]') return 'emptyFiltered' in el.dataset;
      if (sel === '[data-confirm-message]') return 'confirmMessage' in el.dataset;
      if (sel === '[data-confirm-ok]') return 'confirmOk' in el.dataset;
      if (sel === '[data-confirm-cancel]') return 'confirmCancel' in el.dataset;
      if (sel === '[data-dialog-title]') return 'dialogTitle' in el.dataset;
      if (sel === '[data-zone-search]') return 'zoneSearch' in el.dataset;
      if (sel === '[data-shift-duration]') return 'shiftDuration' in el.dataset;
      if (sel === 'select[name="timezone"]') return el.tagName === 'SELECT' && el.name === 'timezone';
      if (sel === '#correction') return el.id === 'correction';
      if (sel === '#correction-title') return el.id === 'correction-title';
      if (sel === '[data-now-option]') return 'nowOption' in el.dataset;
      if (sel === 'form') return el.tagName === 'FORM';
      if (sel === 'p') return el.tagName === 'P';
      if (sel === 'tbody tr[data-row]') return el.tagName === 'TR' && 'row' in el.dataset;
      const nameMatch = sel.match(/^\[name="([^"]+)"\]$/);
      if (nameMatch) return el.name === nameMatch[1];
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

function mountApp(root, pathname = '/admin/employees', extras = {}) {
  const listeners = new Map();
  const timers = [];
  const store = new Map(Object.entries(extras.storage || {}));
  const copied = [];
  const requests = [];
  let reloads = 0;
  const doc = {
    body: root,
    activeElement: null,
    addEventListener(name, fn) {
      if (!listeners.has(name)) listeners.set(name, []);
      listeners.get(name).push(fn);
    },
    querySelector: sel => root.querySelector(sel),
    querySelectorAll: sel => root.querySelectorAll(sel),
    getElementById: id => root.querySelectorAll('*').find(n => n.id === id) || null,
    createElement: tag => makeEl(tag)
  };
  const ctx = {
    URLSearchParams, AbortController,
    location: { pathname, search: '', replace() {}, reload() { reloads++; } },
    history: { replaceState() {} },
    window: { addEventListener() {} },
    document: doc,
    navigator: { clipboard: { writeText: async text => { copied.push(text); } } },
    sessionStorage: {
      getItem: k => store.has(k) ? store.get(k) : null,
      setItem: (k, v) => { store.set(k, String(v)); },
      removeItem: k => { store.delete(k); }
    },
    FormData: class { *[Symbol.iterator]() {} },
    setTimeout(fn, ms) {
      const id = timers.length + 1;
      timers.push({ id, fn, ms, cleared: false });
      return id;
    },
    clearTimeout(id) {
      const t = timers.find(item => item.id === id);
      if (t) t.cleared = true;
    },
    fetch: extras.fetch || (async (url, opts) => {
      requests.push({ url, method: opts && opts.method });
      return { ok: true, json: async () => ({}) };
    })
  };
  runInNewContext(source, ctx);
  return {
    ctx,
    timers,
    store,
    copied,
    requests,
    get reloads() { return reloads; },
    flushTimers() {
      let ran = true;
      while (ran) {
        ran = false;
        for (const t of [...timers]) {
          if (!t.cleared) {
            t.cleared = true;
            ran = true;
            t.fn();
          }
        }
      }
    },
    emit(name, event) {
      const out = [];
      for (const fn of listeners.get(name) || []) out.push(fn(event));
      return Promise.all(out);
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

test('data table paginates by default 10, supports 10/25/50/100, filters, resets, and survives dashboard refresh', () => {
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

  // dashboard refresh preserves search/filter/size state on fresh DOM
  root.children = [];
  const swapped = buildTable(30);
  root.append(swapped.box);
  app.ctx.restoreFocus(root);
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

test('CSS build quotes Tailwind content glob and includes utilities across all templates', () => {
  const pkg = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
  assert.match(pkg.scripts.build, /--content\s+["']src\/templates\/\*\*\/\*\.html["']/);

  const css = readFileSync(new URL('../src/static/css/app.css', import.meta.url), 'utf8');
  for (const file of ['favicon.png', 'apple-touch-icon.png', 'logo-mark.png', 'logo-mark-dark.png', 'logo-light.png', 'logo-dark.png']) {
    const bytes = readFileSync(new URL('../src/static/img/' + file, import.meta.url));
    assert.deepEqual([...bytes.subarray(0, 8)], [137, 80, 78, 71, 13, 10, 26, 10], `Expected valid PNG header in ${file}`);
  }

  for (const token of [
    '.brand-mark',
    '.toast-stack',
    '.toast-success',
    '.toast-error',
    '.dialog-head',
    '.copy-field',
    '.report-toolbar',
    '.report-summary',
    '.table-controls',
    '.table-filters',
    '.shift-top',
    '.login-branch',
    '.cell-actions-grid',
    '.max-w-sm{',
    '.w-full{',
    '.py-4{',
    '.mt-3{',
    '.lg\\:grid-cols-2{'
  ]) {
    assert.equal(css.includes(token), true, `Expected compiled CSS to contain ${token}`);
  }
});

test('custom top-center toast renders variants, caps stack, dismisses, and restores flash notices', async () => {
  const root = makeEl('body');
  const host = makeEl('div', { id: 'notice', classes: ['toast-stack'], hidden: true });
  root.append(host);

  const app = mountApp(root, '/admin/settings', {
    storage: { hadirkan_toast: JSON.stringify({ text: 'Setting saved.', type: 'success' }) }
  });

  // Flash toast consumed automatically on mount
  assert.equal(app.store.has('hadirkan_toast'), false);
  assert.equal(host.hidden, false);
  assert.equal(host.children.length, 1);
  assert.equal(host.children[0].className, 'toast toast-success');
  assert.equal(host.children[0].getAttribute('role'), 'status');

  // Error toast uses alert role and caps stack at 3 items
  app.ctx.notice('First warning', 'warning');
  app.ctx.notice('Network failed', 'error');
  app.ctx.notice('Newest info', 'info');
  assert.equal(host.children.length, 3);
  assert.equal(host.children[1].className, 'toast toast-error');
  assert.equal(host.children[1].getAttribute('role'), 'alert');
  assert.equal(host.children[1].getAttribute('aria-live'), 'assertive');

  // Manual dismiss removes toast and hides host once empty
  const dismissBtn = host.children[0].children.find(c => 'toastDismiss' in c.dataset);
  await app.emit('click', { target: dismissBtn });
  app.flushTimers();
  assert.equal(host.children.length, 0);
  assert.equal(host.hidden, true);
});

test('custom confirm dialog replaces native confirm for delete and flashes toast on completion', async () => {
  const root = makeEl('body');
  const host = makeEl('div', { id: 'notice', classes: ['toast-stack'], hidden: true });
  const confirmDialog = makeEl('dialog', { id: 'confirm-dialog' });
  const title = makeEl('h2', { id: 'confirm-title' });
  const msg = makeEl('p', { dataset: { confirmMessage: '' } });
  const cancelBtn = makeEl('button', { dataset: { confirmCancel: '' } });
  const okBtn = makeEl('button', { dataset: { confirmOk: '' } });
  confirmDialog.append(title, msg, cancelBtn, okBtn);
  const delBtn = makeEl('button', { dataset: { delete: '/api/admin/employees/e1', deleteName: 'Siti' } });
  root.append(host, confirmDialog, delBtn);

  const app = mountApp(root, '/admin/employees');
  const focused = [];
  cancelBtn.focus = () => focused.push('cancel');
  okBtn.focus = () => focused.push('ok');
  const pending = app.emit('click', { target: delBtn });
  assert.equal(confirmDialog.open, true);
  assert.match(msg.textContent, /Siti/);
  assert.equal(okBtn.className, 'danger-solid');
  assert.deepEqual(focused, ['cancel']);

  okBtn.dispatch('click', {});
  await pending;
  assert.equal(confirmDialog.open, false);
  assert.deepEqual(app.requests, [{ url: '/api/admin/employees/e1', method: 'DELETE' }]);
  assert.equal(app.reloads, 1);
  assert.match(app.store.get('hadirkan_toast') || '', /Record deleted/);

  // Non-destructive confirmation still focuses the confirm button.
  focused.length = 0;
  const nonDanger = app.ctx.confirmAction({ title: 'Rotate', message: 'Continue?', danger: false });
  assert.deepEqual(focused, ['ok']);
  cancelBtn.dispatch('click', {});
  assert.equal(await nonDanger, false);
});

test('Copy Setup fills the ESP32 portal without a branch field', async () => {
  const root = makeEl('body');
  const dialog = makeEl('dialog', {id:'credentials',dataset:{branchCode:'main-street'}});
  const copy = makeEl('button', {dataset:{copyField:'setup_bundle',copyLabel:'Setup'}});
  dialog.append(...['setup_bundle','device_code','secret_key'].map(name => makeEl('input',{name})), copy);
  root.append(dialog);
  const app = mountApp(root,'/admin/devices');
  const server = 'https://attendance.example.test:8443';
  const code = 'Device-1';
  const secret = 'a'.repeat(32);
  app.ctx.location.origin = server;
  app.ctx.credentials({device_code:code,secret_key:secret});
  await app.emit('click',{target:copy});
  assert.deepEqual(app.copied,[[server,code,secret,'main-street'].join('|')]);
  const portal = readFileSync(new URL('../../firmware/src/setup_html.h',import.meta.url),'utf8');
  const elements = {server:{},code:{},secret:{},password:{type:'password'}};
  const showPw = {checked:false};
  const fields = {bundle:{form:{elements}},manual:makeEl('details'),status:makeEl('small'),'show-pw':showPw};
  runInNewContext(portal.split('<script>')[1].split('</script>')[0],{
    document:{getElementById:key=>fields[key]}
  });
  fields.bundle.value=app.copied[0];
  fields.bundle.oninput();
  assert.equal(elements.server.value,server);
  assert.equal(elements.code.value,code);
  assert.equal(elements.secret.value,secret);
  assert.equal(fields.manual.open,false);
  assert.equal(fields.status.className,'ok');
  assert.match(fields.status.textContent,/main-street/);
  assert.ok(!fields.status.textContent.includes(secret));
  fields.bundle.value='invalid';
  fields.bundle.oninput();
  assert.equal(fields.manual.open,true);
  assert.equal(fields.status.className,'err');
  assert.equal(elements.secret.value,'');
  showPw.checked=true;
  showPw.onchange();
  assert.equal(elements.password.type,'text');
  showPw.checked=false;
  showPw.onchange();
  assert.equal(elements.password.type,'password');
});

test('assisted checkout submits either an actual time or a server time request with a reason', async () => {
  const form=makeEl('form',{dataset:{api:'/api/admin/history/check-in/checkout'}});
  const useNow=makeEl('input',{type:'checkbox',name:'use_now'});
  form.append(useNow);
  const sent=[];
  const app=mountApp(form,'/admin/history',{fetch:async(url,opts)=>{
    sent.push(JSON.parse(opts.body));
    return {ok:true,json:async()=>({manual_entry:true})};
  }});
  app.ctx.FormData=class {
    *[Symbol.iterator]() {
      yield ['reason','Confirmed by supervisor'];
      if (!useNow.checked) yield ['checkout','2026-12-19T17:32'];
    }
  };
  for (const checked of [true,false]) {
    useNow.checked=checked;
    await app.emit('submit',{target:form,preventDefault(){}});
  }
  assert.deepEqual(sent,['now','2026-12-19T17:32'].map(checkout=>({checkout,reason:'Confirmed by supervisor'})));
});

test('copy field button writes secret to clipboard and triggers top-center success toast', async () => {
  const root = makeEl('body');
  const host = makeEl('div', { id: 'notice', classes: ['toast-stack'], hidden: true });
  const dlg = makeEl('dialog', { id: 'credentials', open: true });
  const input = makeEl('input', { name: 'secret_key', value: 'TOPSECRET123' });
  const copyBtn = makeEl('button', { textContent: 'Copy', dataset: { copyField: 'secret_key', copyLabel: 'Secret key' } });
  dlg.append(input, copyBtn);
  root.append(host, dlg);

  const app = mountApp(root, '/admin/devices');
  await app.emit('click', { target: copyBtn });
  assert.deepEqual(app.copied, ['TOPSECRET123']);
  assert.equal(copyBtn.textContent, 'Copied');
  assert.equal(host.hidden, false);
  assert.equal(host.children[0].className, 'toast toast-success');
});

test('switching branch keeps the report period and scopes writes to the rendered tab', async () => {
  const root = makeEl('body');
  const shell = makeEl('div', { classes: ['shell'], dataset: { branch: 'main' } });
  const picker = makeEl('select', { dataset: { branchPicker: '' }, value: 'east' });
  shell.append(picker);
  root.append(shell);
  const app = mountApp(root, '/admin/reports');
  app.ctx.location.search = '?branch=main&month=2026-12';
  const paths = [];
  app.ctx.location.assign = url => paths.push(url);
  await app.emit('change', { target: picker });
  assert.deepEqual(paths, ['/admin/reports?branch=east&month=2026-12']);
  assert.equal(app.ctx.branchUrl('/api/admin/selfies/one'), '/api/admin/selfies/one?branch=main');
  assert.equal(app.ctx.branchUrl('/api/admin/devices/id/qr.svg'), '/api/admin/devices/id/qr.svg?branch=main');
  await app.ctx.send('/api/admin/settings', 'PATCH');
  await app.ctx.send('/api/admin/employees/one', 'DELETE');
  await app.ctx.send('/api/auth/logout');
  assert.deepEqual(app.requests, [
    { url: '/api/admin/settings?branch=main', method: 'PATCH' },
    { url: '/api/admin/employees/one?branch=main', method: 'DELETE' },
    { url: '/api/auth/logout', method: 'POST' }
  ]);
});

test('creating a branch opens its dashboard only after a successful response', async () => {
  const root = makeEl('body');
  root.append(makeEl('div', { classes: ['shell'], dataset: { branch: 'main' } }));
  const form = makeEl('form', { dataset: { api: '/api/admin/branches' } });
  const app = mountApp(root, '/admin/branches');
  const paths = [];
  app.ctx.location.assign = url => paths.push(url);
  for (const ok of [false, true]) {
    app.ctx.fetch = async (url, options) => {
      assert.equal(url, '/api/admin/branches?branch=main');
      assert.equal(options.method, 'POST');
      return { ok, status: ok ? 201 : 409, json: async () => ok ? {id: 'east'} : {error: 'Code in use.'} };
    };
    await app.emit('submit', { target: form, preventDefault() {} });
    assert.deepEqual(paths, ok ? ['/admin/dashboard?branch=east'] : []);
  }
  assert.equal(app.reloads, 0);
});

test('selecting filtered branches keeps earlier selections and supports clearing the filter', async () => {
  const form = makeEl('form');
  const toggle = makeEl('input', { dataset: { allBranches: '' }, type: 'checkbox' });
  const search = makeEl('input', { dataset: { branchSearch: '' } });
  const count = makeEl('span', { dataset: { branchCount: '' } });
  const empty = makeEl('p', { dataset: { branchEmpty: '' } });
  toggle.form = search.form = form;
  form.append(toggle, search, count, empty, makeEl('span', { dataset: { allLabel: '' } }));
  const boxes = ['Jakarta', 'East Bandung', 'East Surabaya'].map(textContent => {
    const label = makeEl('label', { textContent });
    const box = makeEl('input', { type: 'checkbox', name: 'branch_ids' });
    box.form = form;
    box.checked = false;
    label.append(box);
    form.append(label);
    return box;
  });
  const app = mountApp(form, '/admin/admins');
  boxes[0].checked = true;
  await app.emit('change', {target: boxes[0]});
  assert.equal(toggle.indeterminate, true);
  search.value = 'east';
  await app.emit('input', {target: search});
  assert.equal(toggle.indeterminate, false);
  assert.equal(boxes[0].parent.hidden, true);
  toggle.checked = true;
  await app.emit('change', {target: toggle});
  assert.deepEqual(boxes.map(box => box.checked), [true,true,true]);
  assert.equal(count.textContent, '3 of 3 selected');
  toggle.checked = false;
  await app.emit('change', {target: toggle});
  assert.deepEqual(boxes.map(box => box.checked), [true,false,false]);
  search.value = 'no match';
  await app.emit('input', {target: search});
  assert.equal(empty.hidden, false);
  assert.equal(toggle.disabled, true);
  search.value = '';
  await app.emit('input', {target: search});
  assert.equal(empty.hidden, true);
  assert.equal(toggle.indeterminate, true);
  assert.equal(boxes[0].parent.hidden, false);
});

test('editing an admin sends every selected branch and omits unchanged passwords', async () => {
  const form = makeEl('form', {dataset:{api:'/api/admin/admins',id:'one'}});
  const active = makeEl('input', {type:'checkbox',name:'is_active'});
  active.checked = false;
  form.append(active, makeEl('input', {type:'checkbox', name:'branch_ids'}));
  const sent = [];
  const app = mountApp(form, '/admin/admins', {fetch: async (url,opts) => {
    sent.push([url,opts.method,JSON.parse(opts.body)]);
    return {ok:true,json:async()=>({id:'one'})};
  }});
  const ids = [];
  app.ctx.FormData = class {
    *[Symbol.iterator]() {
      yield ['password',''];
      yield ['confirm_password',''];
      for (const id of ids) yield ['branch_ids',id];
    }
    getAll(name) { assert.equal(name,'branch_ids'); return ids; }
  };
  await app.emit('submit', {target:form,preventDefault(){}});
  assert.equal(sent.length, 0);
  ids.push('east','west');
  await app.emit('submit', {target:form,preventDefault(){}});
  assert.deepEqual(sent, [['/api/admin/admins/one','PATCH',{branch_ids:ids,is_active:false}]]);
  assert.equal(app.reloads,1);
});

test('commas stay in a single value and only declared multi filters split', async () => {
  const root = makeEl('body');
  const box = makeEl('div', {dataset:{table:'example',filterMulti:'status'}});
  const device = makeEl('select', {dataset:{tableFilter:'counter'}});
  const status = makeEl('select', {dataset:{tableFilter:'status'}});
  const row = makeEl('tr',{dataset:{row:'',counter:'Front Desk, Floor 1',status:'present,late'}});
  box.append(device,status,row);
  root.append(box);
  const app = mountApp(root);
  device.value = row.dataset.counter;
  await app.emit('change',{target:device});
  status.value = 'late';
  await app.emit('change',{target:status});
  assert.equal(row.hidden,false);
  device.value = 'Front Desk';
  await app.emit('change',{target:device});
  assert.equal(row.hidden,true);
});

test('search, filter, size and page survive refresh only for the same branch and admin', async () => {
  function table(branch,account,storage) {
    const root = makeEl('body');
    const shell = makeEl('div',{classes:['shell'],dataset:{branch,account}});
    const box = makeEl('div',{dataset:{table:'activity'}});
    const size = makeEl('select',{dataset:{tableSize:''}});
    const search = makeEl('input',{dataset:{tableSearch:''}});
    const filter = makeEl('select',{dataset:{tableFilter:'status'}});
    const next = makeEl('button',{dataset:{tablePage:'next'}});
    const info = makeEl('span',{dataset:{tableInfo:''}});
    box.append(size,search,filter,info,next);
    for (let i=0;i<30;i++) box.append(makeEl('tr',{dataset:{row:'',search:'employee',status:'late'}}));
    shell.append(box);
    root.append(shell);
    return {app:mountApp(root,'/admin/dashboard',{storage}),size,search,filter,next,info};
  }
  const a=table('main','owner');
  a.size.value='25';
  await a.app.emit('change',{target:a.size});
  a.search.value='empl';
  await a.app.emit('input',{target:a.search});
  a.filter.value='late';
  await a.app.emit('change',{target:a.filter});
  await a.app.emit('click',{target:a.next});
  const stored=Object.fromEntries(a.app.store);
  const b=table('main','owner',stored);
  assert.equal(b.info.textContent,'Showing 26 to 30 of 30');
  assert.equal(b.search.value,'empl');
  assert.equal(b.filter.value,'late');
  assert.equal(table('east','owner',stored).search.value,'');
  assert.equal(table('main','manager',stored).search.value,'');
});

test('HTML upstream failures, session expiry and timeouts give actionable feedback', async () => {
  const {ctx,timers} = mountApp(makeEl('body'),'/admin/dashboard');
  ctx.fetch = async () => ({ok:false,status:502,json(){throw new SyntaxError('HTML');}});
  await assert.rejects(ctx.send('/api/admin/settings'), /Service unavailable/);
  let redirected;
  ctx.location.replace = value => { redirected=value; };
  ctx.fetch = async () => ({ok:false,status:401,json: async () => ({error:'Sign in'})});
  await assert.rejects(ctx.send('/api/admin/settings'), /Sign in/);
  assert.match(redirected,/^\/admin\/login\?next=/);
  ctx.fetch = (_,options) => new Promise((resolve,reject) => {
    options.signal.addEventListener('abort', () => reject(new Error('aborted')));
  });
  const result = ctx.send('/api/admin/settings');
  timers.at(-1).fn();
  await assert.rejects(result,/timed out/);
});

test('disabled checkboxes are omitted when submitting admin settings forms', async () => {
  const form = makeEl('form', { dataset: { api: '/api/admin/settings', method: 'PATCH' } });
  const enabled = makeEl('input', { type: 'checkbox', name: 'telegram_notify_enabled' });
  enabled.checked = true;
  const disabled = makeEl('input', { type: 'checkbox', name: 'telegram_send_selfie', disabled: true });
  disabled.checked = true;
  form.append(enabled, disabled);
  const sent = [];
  const app = mountApp(form, '/admin/settings', {
    fetch: async (url, opts) => {
      sent.push([url, opts.method, JSON.parse(opts.body)]);
      return { ok: true, json: async () => ({ ok: true }) };
    }
  });
  await app.emit('submit', { target: form, preventDefault() {} });
  assert.deepEqual(sent, [['/api/admin/settings', 'PATCH', { telegram_notify_enabled: true }]]);
});

test('correction dialog sets dynamic heading and max attribute, shift duration preview updates, and time zone search filters', async () => {
  const root = makeEl('body');
  const dialog = makeEl('dialog', { id: 'correction' });
  const title = makeEl('h2', { id: 'correction-title', textContent: 'Add Clock Out' });
  const summary = makeEl('p');
  const form = makeEl('form');
  const nowOpt = makeEl('label', { dataset: { nowOption: '' } });
  const useNow = makeEl('input', { type: 'checkbox', name: 'use_now' });
  const checkout = makeEl('input', { name: 'checkout' });
  form.reset = () => {};
  form.elements = { checkout, use_now: useNow };
  form.append(nowOpt, useNow, checkout);
  dialog.append(title, summary, form);
  const helpBtn = makeEl('button', {
    dataset: { checkout: 'c1', active: 'yes', start: '2026-12-20T08:00', max: '2026-12-20T17:00', summary: 'Alex' }
  });
  const addBtn = makeEl('button', {
    dataset: { checkout: 'c2', active: 'no', start: '2026-12-19T08:00', max: '2026-12-20T00:00', summary: 'Alex' }
  });

  const shiftForm = makeEl('form');
  const startIn = makeEl('input', { name: 'start_time', value: '08:00' });
  const endIn = makeEl('input', { name: 'end_time', value: '16:00' });
  const durEl = makeEl('p', { dataset: { shiftDuration: '' }, hidden: true });
  startIn.form = endIn.form = shiftForm;
  shiftForm.elements = { start_time: startIn, end_time: endIn };
  shiftForm.append(startIn, endIn, durEl);

  const tzLabel = makeEl('label');
  const tzSearch = makeEl('input', { dataset: { zoneSearch: '' }, value: '' });
  const tzSelect = makeEl('select', { name: 'timezone', value: 'UTC' });
  for (const z of ['Asia/Jakarta', 'Asia/Makassar', 'UTC']) {
    tzSelect.append(makeEl('option', { value: z, textContent: z }));
  }
  tzLabel.append(tzSearch, tzSelect);
  root.append(dialog, helpBtn, addBtn, shiftForm, tzLabel);

  const app = mountApp(root, '/admin/history');
  await app.emit('click', { target: helpBtn });
  assert.equal(title.textContent, 'Help Clock Out');
  assert.equal(checkout.min, '2026-12-20T08:00');
  assert.equal(checkout.max, '2026-12-20T17:00');
  await app.emit('click', { target: addBtn });
  assert.equal(title.textContent, 'Add Clock Out');
  assert.equal(checkout.max, '2026-12-20T00:00');

  await app.emit('input', { target: endIn });
  assert.equal(durEl.hidden, false);
  assert.equal(durEl.textContent, 'Duration: 8h 00m');
  startIn.value = '22:00';
  endIn.value = '06:00';
  await app.emit('input', { target: endIn });
  assert.equal(durEl.textContent, 'Duration: 8h 00m · Overnight');
  startIn.value = '07:00';
  endIn.value = '22:00';
  await app.emit('input', { target: endIn });
  assert.match(durEl.textContent, /Exceeds 14 hour maximum/);
  assert.equal(durEl.classList.contains('shift-duration-warn'), true);

  tzSearch.value = 'jakarta';
  await app.emit('input', { target: tzSearch });
  assert.deepEqual(tzSelect.children.map(o => o.value), ['Asia/Jakarta']);
  assert.equal(tzSelect.value, 'Asia/Jakarta');
  tzSearch.value = '';
  await app.emit('input', { target: tzSearch });
  assert.equal(tzSelect.children.length, 3);
});

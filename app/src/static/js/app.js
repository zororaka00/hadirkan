'use strict';
const find = selector => document.querySelector(selector);
const loginPage = ['/login', '/admin/login'].includes(location.pathname);
const pendingDestination = loginPage ? new URLSearchParams(location.search).get('next') || '' : '';
if (loginPage) history.replaceState(null, '', location.pathname);
window.addEventListener('pageshow', event => {
  if (event.persisted && location.pathname.startsWith('/admin/')) location.reload();
});

const PAGE_SIZES = [10, 25, 50, 100];
const tableState = new Map();
let savedFocus = null;

function notice(text) {
  const area = find('#notice');
  (find('dialog[open]') || document.body).append(area);
  area.textContent = text;
  area.hidden = false;
  clearTimeout(notice.timer);
  notice.timer = setTimeout(() => area.hidden = true, 6500);
}

async function send(url, method = 'POST', data = {}) {
  const response = await fetch(url, {
    method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || 'Unable to save. Try again.');
    error.status = response.status;
    throw error;
  }
  return result;
}

async function finishSignIn(role) {
  const admin = location.pathname === '/admin/login' || location.pathname === '/setup';
  const response = await fetch('/api/auth/session', {
    credentials: 'same-origin', cache: 'no-store', redirect: 'error'
  });
  if (!response.ok && response.status !== 401) {
    throw new Error('Could not verify your session. Please try again.');
  }
  if (response.status === 401 || role !== (admin ? 'ADMIN' : 'EMPLOYEE') ||
      (await response.json()).role !== role) {
    notice('Your browser rejected the session cookie. Open the site over HTTPS or http://localhost.');
    return;
  }
  const allowed = admin ? /^\/admin\/(dashboard|devices|reports|employees|settings)$/ :
    /^\/attendance(?:\?t=[0-9]{6})?$/;
  location.replace(allowed.test(pendingDestination) ? pendingDestination :
    admin ? '/admin/dashboard' : '/attendance');
}

function credentials(data) {
  const dialog = find('#credentials');
  for (const key of ['device_code', 'secret_key']) {
    dialog.querySelector('[name=' + key + ']').value = data[key];
  }
  dialog.showModal();
  dialog.onclose = () => location.reload();
}

function toggleSecret(button) {
  const field = button.closest && button.closest('.secret-field');
  const input = field && field.querySelector('input');
  if (!input) return;
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  button.setAttribute('aria-pressed', String(show));
  const label = button.getAttribute('aria-label') || 'Show value';
  button.setAttribute(
    'aria-label',
    show ? label.replace(/^Show\b/i, 'Hide') : label.replace(/^Hide\b/i, 'Show')
  );
}

function resetSecretFields(container) {
  if (!container || typeof container.querySelectorAll !== 'function') return;
  for (const button of container.querySelectorAll('[data-toggle-secret]')) {
    const field = button.closest && button.closest('.secret-field');
    const input = field && field.querySelector('input');
    if (input) input.type = 'password';
    button.setAttribute('aria-pressed', 'false');
    const label = button.getAttribute('aria-label') || 'Show value';
    button.setAttribute('aria-label', label.replace(/^Hide\b/i, 'Show'));
  }
}

function setNavOpen(open) {
  const shell = find('.shell');
  if (!shell) return;
  shell.classList.toggle('nav-open', open);
  const backdrop = find('.nav-backdrop');
  if (backdrop) backdrop.hidden = !open;
  const toggle = find('[data-nav-toggle]');
  if (toggle) {
    toggle.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
  }
}

function pageList(current, total) {
  if (total <= 7) return Array.from({length: total}, (_, idx) => idx + 1);
  const pages = [1];
  const left = Math.max(2, current - 1);
  const right = Math.min(total - 1, current + 1);
  if (left > 2) pages.push('gap');
  for (let p = left; p <= right; p++) pages.push(p);
  if (right < total - 1) pages.push('gap');
  pages.push(total);
  return pages;
}

function stateFor(box) {
  const key = box.dataset.table || 'default';
  if (!tableState.has(key)) {
    const fallback = Number(box.dataset.defaultSize);
    tableState.set(key, {
      search: '',
      filters: {},
      size: PAGE_SIZES.includes(fallback) ? fallback : 10,
      page: 1
    });
  }
  return tableState.get(key);
}

function renderTable(box) {
  const state = stateFor(box);
  const searchInput = box.querySelector('[data-table-search]');
  if (searchInput && searchInput.value !== state.search) searchInput.value = state.search;
  const filterSelects = box.querySelectorAll('[data-table-filter]');
  for (const select of filterSelects) {
    const key = select.dataset.tableFilter;
    const wanted = state.filters[key] || '';
    if (select.value !== wanted) select.value = wanted;
    if (select.value !== wanted) state.filters[key] = select.value;
  }
  const sizeSelect = box.querySelector('[data-table-size]');
  if (sizeSelect) sizeSelect.value = String(state.size);

  const rows = Array.from(box.querySelectorAll('tbody tr[data-row]'));
  const terms = state.search.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const activeFilters = Object.entries(state.filters).filter(([, v]) => Boolean(v));
  const matched = rows.filter(row => {
    const haystack = (row.dataset.search || row.textContent || '').toLowerCase();
    for (const term of terms) {
      if (!haystack.includes(term)) return false;
    }
    for (const [key, expected] of activeFilters) {
      const raw = row.dataset[key] || '';
      const values = raw.split(',').map(item => item.trim());
      if (!values.includes(expected)) return false;
    }
    return true;
  });

  const resetBtn = box.querySelector('[data-table-reset]');
  if (resetBtn) resetBtn.hidden = terms.length === 0 && activeFilters.length === 0;

  const total = matched.length;
  const totalPages = Math.max(1, Math.ceil(total / state.size));
  state.page = Math.min(Math.max(1, state.page), totalPages);
  const start = (state.page - 1) * state.size;
  const end = Math.min(start + state.size, total);
  const visible = new Set(matched.slice(start, end));

  for (const row of rows) row.hidden = !visible.has(row);
  const emptyFiltered = box.querySelector('[data-empty-filtered]');
  if (emptyFiltered) emptyFiltered.hidden = !(rows.length > 0 && total === 0);

  const info = box.querySelector('[data-table-info]');
  if (info) {
    info.textContent = total
      ? 'Showing ' + (start + 1) + ' to ' + end + ' of ' + total
      : 'Showing 0 of 0';
  }

  const nav = box.querySelector('[data-table-pages]');
  if (nav && typeof document.createElement === 'function') {
    nav.textContent = '';
    const addButton = (label, value, disabled, current) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'page-btn';
      btn.dataset.tablePage = String(value);
      btn.textContent = label;
      btn.disabled = disabled;
      if (current) btn.setAttribute('aria-current', 'page');
      nav.append(btn);
    };
    addButton('Prev', 'prev', state.page <= 1, false);
    for (const item of pageList(state.page, totalPages)) {
      if (item === 'gap') {
        const gap = document.createElement('span');
        gap.className = 'pager-gap';
        gap.setAttribute('aria-hidden', 'true');
        gap.textContent = '…';
        nav.append(gap);
      } else {
        addButton(String(item), item, false, item === state.page);
      }
    }
    addButton('Next', 'next', state.page >= totalPages, false);
  }
}

function initTables(root) {
  if (!root || typeof root.querySelectorAll !== 'function') return;
  for (const box of root.querySelectorAll('[data-table]')) renderTable(box);
}

document.addEventListener('DOMContentLoaded', () => initTables(document));
if (typeof document.querySelectorAll === 'function') initTables(document);

document.addEventListener('htmx:beforeSwap', event => {
  const active = document.activeElement;
  const target = event.target;
  if (!active || !target || typeof target.contains !== 'function' || !target.contains(active)) {
    savedFocus = null;
    return;
  }
  const box = active.closest && active.closest('[data-table]');
  if (!box) {
    savedFocus = null;
    return;
  }
  savedFocus = {
    table: box.dataset.table,
    search: active.matches && active.matches('[data-table-search]'),
    filter: active.dataset ? active.dataset.tableFilter : '',
    size: active.matches && active.matches('[data-table-size]'),
    start: typeof active.selectionStart === 'number' ? active.selectionStart : null,
    end: typeof active.selectionEnd === 'number' ? active.selectionEnd : null
  };
});

document.addEventListener('htmx:afterSwap', event => {
  initTables(event.target);
  if (!savedFocus || typeof document.querySelector !== 'function') return;
  const box = document.querySelector('[data-table="' + savedFocus.table + '"]');
  if (box) {
    let el = null;
    if (savedFocus.search) el = box.querySelector('[data-table-search]');
    else if (savedFocus.filter) el = box.querySelector('[data-table-filter="' + savedFocus.filter + '"]');
    else if (savedFocus.size) el = box.querySelector('[data-table-size]');
    if (el && typeof el.focus === 'function') {
      el.focus();
      if (savedFocus.start !== null && typeof el.setSelectionRange === 'function') {
        el.setSelectionRange(savedFocus.start, savedFocus.end);
      }
    }
  }
  savedFocus = null;
});

document.addEventListener('input', event => {
  const input = event.target;
  if (!input || !input.matches || !input.matches('[data-table-search]')) return;
  const box = input.closest('[data-table]');
  if (!box) return;
  const state = stateFor(box);
  state.search = input.value;
  state.page = 1;
  renderTable(box);
});

document.addEventListener('change', event => {
  const target = event.target;
  if (!target || !target.matches) return;
  if (target.matches('[data-table-filter]')) {
    const box = target.closest('[data-table]');
    if (!box) return;
    const state = stateFor(box);
    state.filters[target.dataset.tableFilter] = target.value;
    state.page = 1;
    renderTable(box);
  } else if (target.matches('[data-table-size]')) {
    const box = target.closest('[data-table]');
    if (!box) return;
    const value = Number(target.value);
    if (!PAGE_SIZES.includes(value)) return;
    const state = stateFor(box);
    state.size = value;
    state.page = 1;
    renderTable(box);
  }
});

document.addEventListener('keydown', event => {
  if (event.key === 'Escape') setNavOpen(false);
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!form.dataset.api) return;
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  for (const box of form.querySelectorAll('[type=checkbox]')) data[box.name] = box.checked;
  if (!data.pin) delete data.pin;
  if (!data.telegram_bot_token) delete data.telegram_bot_token;
  const id = form.dataset.id;
  const button = event.submitter;
  if (button) button.disabled = true;
  try {
    const result = await send(form.dataset.api + (id ? '/' + id : ''),
      id ? 'PATCH' : form.dataset.method || 'POST', data);
    if (result.role) {
      if (location.pathname === '/setup') {
        form.reset();
        form.hidden = true;
        find('#setup-complete').hidden = false;
      }
      await finishSignIn(result.role);
    } else if (result.secret_key) {
      form.closest('dialog').close();
      credentials(result);
    } else location.reload();
  } catch (error) {
    notice(error.message);
  } finally {
    if (button) button.disabled = false;
  }
});

document.addEventListener('click', async event => {
  const button = event.target && event.target.closest ? event.target.closest('button') : null;
  if (!button) {
    if (event.target && event.target.closest && event.target.closest('[data-nav-close]')) {
      setNavOpen(false);
    }
    return;
  }
  const opt = button.dataset;
  try {
    if ('toggleSecret' in opt) {
      toggleSecret(button);
      return;
    }
    if ('navToggle' in opt) {
      const shell = find('.shell');
      setNavOpen(!(shell && shell.classList.contains('nav-open')));
      return;
    }
    if ('navClose' in opt) {
      setNavOpen(false);
      return;
    }
    if ('tableReset' in opt) {
      const box = button.closest('[data-table]');
      if (box) {
        const state = stateFor(box);
        state.search = '';
        state.filters = {};
        state.page = 1;
        renderTable(box);
      }
      return;
    }
    if ('tablePage' in opt) {
      const box = button.closest('[data-table]');
      if (box) {
        const state = stateFor(box);
        if (opt.tablePage === 'prev') state.page = Math.max(1, state.page - 1);
        else if (opt.tablePage === 'next') state.page += 1;
        else state.page = Number(opt.tablePage) || 1;
        renderTable(box);
      }
      return;
    }
    if ('close' in opt) button.closest('dialog').close();
    if ('refresh' in opt) location.reload();
    if ('print' in opt) window.print();
    if ('logout' in opt) {
      await send('/api/auth/logout');
      location.replace(location.pathname.startsWith('/admin/') ? '/admin/login' : '/login');
    }
    if ('test' in opt) {
      await send('/api/admin/settings/telegram/test');
      notice('Test alert delivered.');
    }
    if (opt.delete && confirm('Delete this record? This cannot be undone.')) {
      await send(opt.delete, 'DELETE');
      location.reload();
    }
    if (opt.rotate && confirm('The old key will stop working. Set up the counter again after rotation. Continue?')) {
      credentials(await send('/api/admin/devices/' + opt.rotate + '/rotate-secret'));
    }
    if (opt.photo) {
      find('#preview img').src = '/api/admin/selfies/' + opt.photo;
      find('#preview').showModal();
    }
    if (opt.qr) {
      find('#sticker img').src = '/api/admin/devices/' + opt.qr + '/qr.svg';
      find('#sticker strong').textContent = opt.name + ' · ' + opt.ip;
      find('#sticker').showModal();
    }
    if (opt.open) {
      const dialog = document.getElementById(opt.open);
      const form = dialog.querySelector('form');
      const row = JSON.parse(opt.record || '{}');
      form.reset();
      resetSecretFields(form);
      form.dataset.id = row.id || '';
      for (const input of form.elements) {
        if (input.name === 'device_code') input.disabled = !!row.id;
        if (input.name === 'pin') input.required = !row.id;
        if (!Object.hasOwn(row, input.name)) continue;
        if (input.type === 'checkbox') input.checked = row[input.name];
        else input.value = row[input.name] ?? '';
      }
      dialog.showModal();
    }
  } catch (error) {
    notice(error.message);
  }
});

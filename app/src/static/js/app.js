'use strict';
const find = selector => document.querySelector(selector);
const loginPage = ['/login', '/admin/login'].includes(location.pathname);
const pendingDestination = loginPage ? new URLSearchParams(location.search).get('next') || '' : '';
if (loginPage) history.replaceState(null, '', location.pathname);
window.addEventListener('pageshow', event => {
  if (event.persisted && location.pathname.startsWith('/admin/')) location.reload();
});

const PAGE_SIZES = [10, 25, 50, 100];
const FLASH_KEY = 'hadirkan_toast';
const TOAST_MAX = 3;
const TOAST_DURATIONS = { success: 3800, info: 3800, warning: 4600, error: 5500 };
const TOAST_ICONS = {
  success: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m9 12 2 2 4-4"/></svg>',
  error: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v4m0 4h.01"/></svg>',
  warning: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4m0 4h.01"/></svg>',
  info: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 16v-4m0-4h.01"/></svg>'
};
const tableState = new Map();
let savedFocus = null;

function mountToastHost(host) {
  if (!host) return;
  if (typeof host.showPopover === 'function') {
    if (!host.hasAttribute('popover')) host.setAttribute('popover', 'manual');
    if (host.parentNode !== document.body && document.body && typeof document.body.append === 'function') {
      document.body.append(host);
    }
    host.hidden = false;
    try { host.hidePopover(); } catch {}
    try { host.showPopover(); } catch {}
    return;
  }
  const target = find('dialog[open]') || document.body;
  if (target && host.parentNode !== target && typeof target.append === 'function') {
    target.append(host);
  }
  host.hidden = false;
}

function hideToastHostIfEmpty(host) {
  if (!host) return;
  const remaining = host.children ? host.children.length : 0;
  if (remaining > 0) return;
  if (typeof host.hidePopover === 'function') {
    try { host.hidePopover(); } catch {}
  }
  host.hidden = true;
}

function dismissToast(item, host) {
  if (!item || item.dataset.closing === 'true') return;
  item.dataset.closing = 'true';
  clearTimeout(item._timer);
  if (item.classList) item.classList.add('toast-leaving');
  const finish = () => {
    if (typeof item.remove === 'function') item.remove();
    else if (host && Array.isArray(host.children)) {
      const idx = host.children.indexOf(item);
      if (idx >= 0) host.children.splice(idx, 1);
    }
    hideToastHostIfEmpty(host);
  };
  setTimeout(finish, 180);
}

function notice(text, type = 'info', duration) {
  const host = find('#notice');
  if (!host) return;
  const kind = TOAST_DURATIONS[type] ? type : 'info';
  const ttl = typeof duration === 'number' && duration > 0 ? duration : TOAST_DURATIONS[kind];

  // Minimal DOM fallback for unit-test stubs without createElement
  if (typeof document.createElement !== 'function') {
    (find('dialog[open]') || document.body).append(host);
    host.textContent = text;
    host.hidden = false;
    clearTimeout(notice.timer);
    notice.timer = setTimeout(() => { host.hidden = true; }, ttl);
    return;
  }

  mountToastHost(host);
  while (host.children.length >= TOAST_MAX) {
    const oldest = host.children[0];
    clearTimeout(oldest._timer);
    if (typeof oldest.remove === 'function') oldest.remove();
    else host.children.shift();
  }

  const toast = document.createElement('div');
  toast.className = 'toast toast-' + kind;
  toast.setAttribute('role', kind === 'error' ? 'alert' : 'status');
  toast.setAttribute('aria-live', kind === 'error' ? 'assertive' : 'polite');
  if (toast.style && typeof toast.style.setProperty === 'function') {
    toast.style.setProperty('--toast-duration', ttl + 'ms');
  }

  const icon = document.createElement('span');
  icon.className = 'toast-icon';
  icon.innerHTML = TOAST_ICONS[kind];

  const body = document.createElement('span');
  body.className = 'toast-text';
  body.textContent = text;

  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'toast-close';
  close.setAttribute('aria-label', 'Dismiss notification');
  close.dataset.toastDismiss = '';
  close.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';

  const bar = document.createElement('span');
  bar.className = 'toast-progress';
  bar.setAttribute('aria-hidden', 'true');

  toast.append(icon, body, close, bar);
  host.append(toast);

  let remaining = ttl;
  let startedAt = Date.now();
  const schedule = () => {
    startedAt = Date.now();
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => dismissToast(toast, host), remaining);
  };
  const pause = () => {
    clearTimeout(toast._timer);
    remaining = Math.max(400, remaining - (Date.now() - startedAt));
    if (toast.classList) toast.classList.add('toast-paused');
  };
  const resume = () => {
    if (toast.dataset.closing === 'true') return;
    if (toast.classList) toast.classList.remove('toast-paused');
    schedule();
  };

  if (typeof toast.addEventListener === 'function') {
    toast.addEventListener('mouseenter', pause);
    toast.addEventListener('mouseleave', resume);
    toast.addEventListener('focusin', pause);
    toast.addEventListener('focusout', resume);
  }
  schedule();
  return toast;
}

function flashNotice(text, type = 'success') {
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.setItem(FLASH_KEY, JSON.stringify({ text, type }));
    }
  } catch {}
}

function consumeFlashNotice() {
  try {
    if (typeof sessionStorage === 'undefined') return;
    const raw = sessionStorage.getItem(FLASH_KEY);
    if (!raw) return;
    sessionStorage.removeItem(FLASH_KEY);
    const parsed = JSON.parse(raw);
    if (parsed && parsed.text) notice(parsed.text, parsed.type || 'success');
  } catch {}
}

function confirmAction({ title = 'Confirm Action', message = 'Continue with this action?', confirmLabel = 'Confirm', danger = false } = {}) {
  const dialog = find('#confirm-dialog');
  if (!dialog || typeof dialog.showModal !== 'function') {
    return Promise.resolve(typeof confirm === 'function' ? confirm(message) : true);
  }
  const heading = dialog.querySelector('#confirm-title');
  const body = dialog.querySelector('[data-confirm-message]');
  const ok = dialog.querySelector('[data-confirm-ok]');
  const cancel = dialog.querySelector('[data-confirm-cancel]');
  if (heading) heading.textContent = title;
  if (body) body.textContent = message;
  if (ok) {
    ok.textContent = confirmLabel;
    ok.className = danger ? 'danger-solid' : 'primary';
  }
  return new Promise(resolve => {
    let settled = false;
    const done = value => {
      if (settled) return;
      settled = true;
      cleanup();
      if (dialog.open) dialog.close();
      resolve(value);
    };
    const onOk = () => done(true);
    const onCancel = () => done(false);
    const onClose = () => done(false);
    const cleanup = () => {
      ok && ok.removeEventListener('click', onOk);
      cancel && cancel.removeEventListener('click', onCancel);
      dialog.removeEventListener('close', onClose);
    };
    ok && ok.addEventListener('click', onOk);
    cancel && cancel.addEventListener('click', onCancel);
    dialog.addEventListener('close', onClose);
    dialog.showModal();
    if (ok && typeof ok.focus === 'function') ok.focus();
  });
}

function saveMessageFor(api, isEdit) {
  if (api === '/api/admin/admins') return isEdit ? 'Admin updated.' : 'Admin added.';
  if (api.includes('/employees')) return isEdit ? 'Employee updated.' : 'Employee added.';
  if (api.includes('/devices')) return isEdit ? 'Device updated.' : 'Device added.';
  if (api.includes('/shifts')) return isEdit ? 'Shift updated.' : 'Shift added.';
  if (api.includes('/settings')) return 'Settings saved.';
  return 'Changes saved.';
}

async function copyFieldValue(button) {
  const dialog = button.closest && button.closest('dialog');
  const fieldName = button.dataset.copyField;
  const input = dialog && fieldName ? dialog.querySelector('[name="' + fieldName + '"]') : null;
  if (!input || !input.value) return;
  const label = button.dataset.copyLabel || 'Value';
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(input.value);
    } else {
      input.select();
      document.execCommand('copy');
    }
    const prev = button.textContent;
    button.textContent = 'Copied';
    setTimeout(() => { button.textContent = prev; }, 1600);
    notice(label + ' copied to clipboard.', 'success', 2800);
  } catch {
    notice('Could not copy automatically. Select and copy manually.', 'warning');
  }
}

// Use the branch of the rendered page, even when another tab changes branch.
function branchUrl(url) {
  const branch = find('.shell')?.dataset.branch;
  if (!branch || !url.startsWith('/api/admin/')) return url;
  return url + (url.includes('?') ? '&' : '?') + 'branch=' + encodeURIComponent(branch);
}

async function send(url, method = 'POST', data = {}) {
  const response = await fetch(branchUrl(url), {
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
  const validRole = admin ? ['ADMIN', 'SUPER_ADMIN'].includes(role) : role === 'EMPLOYEE';
  if (response.status === 401 || !validRole ||
      (await response.json()).role !== role) {
    notice('Your browser rejected the session cookie. Open the site over HTTPS or http://localhost.', 'error');
    return;
  }
  const allowed = admin ? /^\/admin\/(dashboard|branches|admins|devices|reports|employees|settings)(?:\?branch=[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})?$/ :
    /^\/attendance(?:\?t=[0-9]{6})?$/;
  const ownerOnly = pendingDestination.startsWith('/admin/admins') && role !== 'SUPER_ADMIN';
  location.replace(!ownerOnly && allowed.test(pendingDestination) ? pendingDestination :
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

function refreshAccess(form, selectVisible) {
  const search = form.querySelector('[data-branch-search]')?.value.trim().toLowerCase() || '';
  const boxes = form.querySelectorAll('[name="branch_ids"]');
  let selected = 0, visible = 0, marked = 0;
  for (const box of boxes) {
    const label = box.closest('label');
    label.hidden = !label.textContent.toLowerCase().includes(search);
    if (!label.hidden) {
      visible++;
      if (selectVisible !== undefined) box.checked = selectVisible;
      if (box.checked) marked++;
    }
    if (box.checked) selected++;
  }
  const all = form.querySelector('[data-all-branches]');
  all.disabled = visible === 0;
  all.checked = visible > 0 && marked === visible;
  all.indeterminate = marked > 0 && marked < visible;
  form.querySelector('[data-all-label]').textContent = search ? 'Select results' : 'Select all';
  form.querySelector('[data-branch-empty]').hidden = visible > 0;
  form.querySelector('[data-branch-count]').textContent = selected + ' of ' + boxes.length + ' selected';
}

function initAdminForm(form, row) {
  const editing = Boolean(row.id);
  for (const input of form.querySelectorAll('[name="branch_ids"]')) {
    input.checked = (row.branch_ids || []).includes(input.value);
  }
  for (const name of ['password', 'confirm_password']) {
    const input = form.elements.namedItem(name);
    input.value = '';
    input.required = !editing;
  }
  form.querySelector('[data-password-hint]').textContent = editing
    ? 'Leave both fields blank to keep the password. Use at least 12 characters for a new one.'
    : 'Use at least 12 characters.';
  form.querySelector('[data-edit-hint]').hidden = !editing;
  refreshAccess(form);
}

function setNavOpen(open) {
  const shell = find('.shell');
  if (!shell) return;
  const wasOpen = shell.classList.contains('nav-open');
  shell.classList.toggle('nav-open', open);
  if (document.body && document.body.classList) {
    document.body.classList.toggle('nav-locked', open);
  }
  const backdrop = find('.nav-backdrop');
  if (backdrop) backdrop.hidden = !open;
  const toggle = find('[data-nav-toggle]');
  if (toggle) {
    toggle.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
    if (!open && wasOpen && typeof toggle.focus === 'function') toggle.focus();
  }
  if (open) {
    const closeBtn = find('#admin-drawer [data-nav-close]');
    if (closeBtn && typeof closeBtn.focus === 'function') closeBtn.focus();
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

document.addEventListener('DOMContentLoaded', () => {
  initTables(document);
  consumeFlashNotice();
});
if (typeof document.querySelectorAll === 'function') {
  initTables(document);
  consumeFlashNotice();
}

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
  if (input?.matches?.('[data-branch-search]')) return refreshAccess(input.form);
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
  if (target.matches('[data-all-branches]')) return refreshAccess(target.form, target.checked);
  if (target.name === 'branch_ids') return refreshAccess(target.form);
  if (target.matches('[data-branch-picker]')) {
    const query = new URLSearchParams(location.search);
    query.set('branch', target.value);
    location.assign(location.pathname + '?' + query.toString());
  } else if (target.matches('[data-table-filter]')) {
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
  const fields = new FormData(form);
  const data = Object.fromEntries(fields);
  for (const box of form.querySelectorAll('[type=checkbox]')) {
    if (box.name && box.name !== 'branch_ids') data[box.name] = box.checked;
  }
  if (form.dataset.api === '/api/admin/admins') {
    data.branch_ids = fields.getAll('branch_ids');
    if (!data.branch_ids.length) {
      notice('Select at least one branch.', 'error');
      return;
    }
    if (form.dataset.id && !data.password && !data.confirm_password) {
      delete data.password;
      delete data.confirm_password;
    }
  }
  if ('confirm_password' in data && data.password !== data.confirm_password) {
    notice('Passwords do not match. Check both fields and try again.', 'error');
    return;
  }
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
    } else if (form.dataset.api === '/api/admin/branches') {
      flashNotice('Branch created. Add your team and devices here.', 'success');
      location.assign('/admin/dashboard?branch=' + encodeURIComponent(result.id));
    } else if (result.secret_key) {
      form.closest('dialog').close();
      credentials(result);
      notice('Device created. Save the secret key before closing.', 'success');
    } else {
      flashNotice(saveMessageFor(form.dataset.api, Boolean(id)), 'success');
      location.reload();
    }
  } catch (error) {
    notice(error.message, 'error');
  } finally {
    if (button) button.disabled = false;
  }
});

document.addEventListener('click', async event => {
  const target = event.target;
  // Close non-locked native <dialog> when clicking its backdrop
  if (target && target.tagName === 'DIALOG' && target.open && !('lockBackdrop' in target.dataset)) {
    const rect = typeof target.getBoundingClientRect === 'function' ? target.getBoundingClientRect() : null;
    if (rect && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)) {
      target.close();
      return;
    }
  }

  const button = target && target.closest ? target.closest('button') : null;
  if (!button) {
    if (target && target.closest && target.closest('[data-nav-close]')) {
      setNavOpen(false);
    }
    return;
  }
  const opt = button.dataset;
  try {
    if ('toastDismiss' in opt) {
      dismissToast(button.closest('.toast'), find('#notice'));
      return;
    }
    if ('toggleSecret' in opt) {
      toggleSecret(button);
      return;
    }
    if ('copyField' in opt) {
      await copyFieldValue(button);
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
      const prev = button.textContent;
      button.disabled = true;
      button.textContent = 'Testing…';
      try {
        await send('/api/admin/settings/telegram/test');
        notice('Test alert delivered.', 'success');
      } finally {
        button.disabled = false;
        button.textContent = prev;
      }
      return;
    }
    if (opt.delete) {
      const name = opt.deleteName ? ' "' + opt.deleteName + '"' : ' this record';
      const ok = await confirmAction({
        title: 'Delete Record',
        message: 'Delete' + name + '? This action cannot be undone.',
        confirmLabel: 'Delete',
        danger: true
      });
      if (ok) {
        await send(opt.delete, 'DELETE');
        flashNotice('Record deleted.', 'success');
        location.reload();
      }
      return;
    }
    if (opt.rotate) {
      const ok = await confirmAction({
        title: 'Rotate Secret Key',
        message: 'The old key will stop working immediately. Set up the counter again after rotation.',
        confirmLabel: 'Rotate Secret',
        danger: false
      });
      if (ok) {
        credentials(await send('/api/admin/devices/' + opt.rotate + '/rotate-secret'));
        notice('Secret rotated. Save the new key now.', 'warning');
      }
      return;
    }
    if (opt.photo) {
      const dialog = find('#preview');
      const img = dialog.querySelector('img');
      const titleEl = dialog.querySelector('[data-preview-title]');
      const metaEl = dialog.querySelector('[data-preview-meta]');
      const statusEl = dialog.querySelector('[data-preview-status]');
      if (titleEl) titleEl.textContent = opt.photoName || 'Attendance Selfie';
      if (metaEl) metaEl.textContent = opt.photoMeta || '';
      if (statusEl) {
        statusEl.textContent = 'Loading photo…';
        statusEl.hidden = false;
      }
      img.hidden = true;
      img.onload = () => {
        img.hidden = false;
        if (statusEl) statusEl.hidden = true;
      };
      img.onerror = () => {
        if (statusEl) {
          statusEl.textContent = 'Could not load attendance photo.';
          statusEl.hidden = false;
        }
      };
      img.src = branchUrl('/api/admin/selfies/' + opt.photo);
      dialog.showModal();
      return;
    }
    if (opt.qr) {
      const dialog = find('#sticker');
      const qrUrl = branchUrl('/api/admin/devices/' + opt.qr + '/qr.svg');
      dialog.querySelector('img').src = qrUrl;
      dialog.querySelector('strong').textContent = opt.name + ' · ' + opt.ip;
      const download = dialog.querySelector('[data-qr-download]');
      if (download) {
        download.href = qrUrl;
        download.download = (opt.name || 'counter').toLowerCase().replace(/[^a-z0-9]+/g, '_') + '_qr.svg';
      }
      dialog.showModal();
      return;
    }
    if (opt.open) {
      const dialog = document.getElementById(opt.open);
      const form = dialog.querySelector('form');
      const row = JSON.parse(opt.record || '{}');
      form.reset();
      resetSecretFields(form);
      form.dataset.id = row.id || '';
      const heading = dialog.querySelector('[data-dialog-title]');
      if (heading) {
        heading.textContent = row.id
          ? (dialog.dataset.titleEdit || heading.textContent)
          : (dialog.dataset.titleAdd || heading.textContent);
      }
      for (const input of form.elements) {
        if (input.name === 'device_code') input.disabled = !!row.id;
        if (input.name === 'pin') input.required = !row.id;
        if (input.name === 'branch_ids') continue;
        if (!Object.hasOwn(row, input.name)) continue;
        if (input.type === 'checkbox') input.checked = row[input.name];
        else input.value = row[input.name] ?? '';
      }
      if (opt.open === 'admin-account') {
        initAdminForm(form, row);
        dialog.onclose = () => { form.reset(); resetSecretFields(form); };
      }
      dialog.showModal();
    }
  } catch (error) {
    notice(error.message, 'error');
  }
});

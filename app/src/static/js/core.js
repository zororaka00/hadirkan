'use strict';
const find = selector => document.querySelector(selector);
const loginPage = ['/login', '/admin/login'].includes(location.pathname);
const pendingDestination = location.pathname === '/admin/login' ? new URLSearchParams(location.search).get('next') || '' : '';
if (loginPage) history.replaceState(null, '', location.pathname);
function serverClock(now) {
  const offset = Date.parse(now) - Date.now();
  return () => Date.now() + offset;
}
const loginExpiry = find('#login-expiry');
if (loginExpiry) {
  const now = serverClock(loginExpiry.dataset.now);
  function showExpiry() {
    const seconds = Math.ceil((Date.parse(loginExpiry.dataset.expires) - now()) / 1000);
    if (seconds <= 0) {
      find('form').hidden = true;
      loginExpiry.textContent = 'Scan expired. Scan the counter QR again to sign in.';
      return;
    }
    const left = seconds >= 60
      ? Math.floor(seconds / 60) + 'm ' + String(seconds % 60).padStart(2, '0') + 's'
      : seconds + 's';
    const nextStep = loginExpiry.dataset.selfieRequired === 'true'
      ? 'Sign in and take your selfie.'
      : 'Sign in and confirm attendance.';
    loginExpiry.textContent = 'QR scan expires in ' + left + '. ' + nextStep;
    setTimeout(showExpiry, 1000);
  }
  showExpiry();
}
window.addEventListener('pageshow', event => {
  if (event.persisted && (loginPage || location.pathname.startsWith('/admin/'))) location.reload();
});

const FLASH_KEY = 'hadirkan_toast';
const TOAST_MAX = 3;
const TOAST_DURATIONS = { success: 3800, info: 3800, warning: 4600, error: 5500 };
const TOAST_ICONS = {
  success: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m9 12 2 2 4-4"/></svg>',
  error: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v4m0 4h.01"/></svg>',
  warning: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4m0 4h.01"/></svg>',
  info: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 16v-4m0-4h.01"/></svg>'
};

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

// Without popovers a notice must live inside the topmost native dialog.
// Move it back before that dialog can hide pending feedback.
document.addEventListener('close', event => {
  const host = find('#notice');
  if (host && host.parentNode === event.target && typeof document.body?.append === 'function') {
    document.body.append(host);
  }
}, true);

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

// Use the branch of the rendered page, even when another tab changes branch.
function branchUrl(url) {
  const branch = find('.shell')?.dataset.branch;
  if (!branch || !url.startsWith('/api/admin/')) return url;
  return url + (url.includes('?') ? '&' : '?') + 'branch=' + encodeURIComponent(branch);
}

async function requestWithTimeout(url, options, read) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(url, {...options, signal: controller.signal});
    return await read(response);
  } catch (error) {
    if (controller.signal.aborted) throw new Error('Request timed out. Check your connection and refresh before trying again.');
    if (error instanceof TypeError) throw new Error('Connection failed. Check your network and try again.');
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

function adminSignIn() {
  location.replace('/admin/login?next=' + encodeURIComponent(location.pathname + location.search));
}

async function readJSON(response) {
  if (response.status === 401 && location.pathname.startsWith('/admin/') && !loginPage) adminSignIn();
  let result;
  try { result = await response.json(); } catch {}
  if (!response.ok || !result || typeof result !== 'object') {
    const error = new Error(result?.error || 'Service unavailable. Please try again.');
    error.status = response.status;
    if (result && typeof result === 'object') error.data = result;
    throw error;
  }
  return result;
}

async function send(url, method = 'POST', data = {}) {
  return requestWithTimeout(branchUrl(url), {
    method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
  }, readJSON);
}

async function finishSignIn(role, scan) {
  const admin = location.pathname === '/admin/login' || location.pathname === '/setup';
  const session = await requestWithTimeout('/api/auth/session', {
    credentials: 'same-origin', cache: 'no-store', redirect: 'error'
  }, response => response.status === 401 ? null : readJSON(response));
  const validRole = admin ? ['ADMIN', 'SUPER_ADMIN'].includes(role) : role === 'EMPLOYEE';
  if (!session || !validRole || session.role !== role) {
    notice('Your browser rejected the session cookie. Open the site over HTTPS or http://localhost.', 'error');
    return;
  }
  if (!admin) {
    location.replace(/^[a-f0-9]{32}$/.test(scan) ? '/attendance?scan=' + scan : '/');
    return;
  }
  const allowed = /^\/admin\/(dashboard|branches|admins|devices|reports|employees|settings|account|audit|history)(?:\?branch=[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})?$/;
  const ownerOnly = /^\/admin\/(admins|audit)/.test(pendingDestination) && role !== 'SUPER_ADMIN';
  location.replace(!ownerOnly && allowed.test(pendingDestination) ? pendingDestination : '/admin/dashboard');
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

function normalizePhone(data) {
  if (data.phone) data.phone = data.phone.replace(/[\s-]/g, '');
}

function filterTimeZones(input) {
  const label = input && input.closest ? input.closest('label') : null;
  const select = label && label.querySelector ? label.querySelector('select[name="timezone"]') : null;
  if (!select || typeof document.createElement !== 'function') return;
  if (!select._allZones) {
    select._allZones = Array.from(select.options || select.children || []).map(o => ({
      value: o.value,
      text: o.textContent
    }));
  }
  const query = (input.value || '').trim().toLowerCase();
  const current = select.value;
  const matched = query
    ? select._allZones.filter(z => z.text.toLowerCase().includes(query))
    : select._allZones;
  const items = matched.length ? matched : select._allZones.filter(z => z.value === current);
  const nodes = items.map(item => {
    const opt = document.createElement('option');
    opt.value = item.value;
    opt.textContent = item.text;
    if (item.value === current) opt.selected = true;
    return opt;
  });
  if (typeof select.replaceChildren === 'function') select.replaceChildren(...nodes);
  else {
    select.textContent = '';
    select.append(...nodes);
  }
  if (items.length && !items.some(z => z.value === current)) {
    select.value = items[0].value;
  }
}

document.addEventListener('input', event => {
  if (event.target?.matches?.('[data-zone-search]')) filterTimeZones(event.target);
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!form.dataset.api || form.dataset.api.startsWith('/api/admin/')) return;
  event.preventDefault();
  if (form.dataset.submitting) return;
  const data = Object.fromEntries(new FormData(form));
  normalizePhone(data);
  if ('confirm_password' in data && data.password !== data.confirm_password) {
    return notice('Password does not match. Check both and try again.', 'error');
  }
  const button = event.submitter;
  form.dataset.submitting = 'true';
  if (button) button.disabled = true;
  try {
    const result = await send(form.dataset.api, 'POST', data);
    if (result.registration && form.id === 'employee-login') {
      form.reset();
      form.dispatchEvent(new CustomEvent('enroll', {detail: result.registration}));
      return;
    }
    if (location.pathname === '/setup') {
      form.reset();
      form.hidden = true;
      find('#setup-complete').hidden = false;
    }
    await finishSignIn(result.role, data.scan);
  } catch (error) {
    notice(error.message, 'error');
  } finally {
    delete form.dataset.submitting;
    if (button) button.disabled = false;
  }
});

document.addEventListener('click', async event => {
  const button = event.target?.closest?.('button');
  if (!button) return;
  const opt = button.dataset;
  if ('toastDismiss' in opt) dismissToast(button.closest('.toast'), find('#notice'));
  if ('toggleSecret' in opt) toggleSecret(button);
  if ('refresh' in opt) location.reload();
  if ('logout' in opt) {
    try {
      await send('/api/auth/logout');
      location.replace(location.pathname.startsWith('/admin/') ? '/admin/login' : '/');
    } catch (error) { notice(error.message, 'error'); }
  }
});
consumeFlashNotice();

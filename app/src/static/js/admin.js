'use strict';
const PAGE_SIZES = [10, 25, 50, 100];
const tableState = new Map();
let savedFocus = null;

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
    const focusTarget = danger ? (cancel || ok) : (ok || cancel);
    if (focusTarget && typeof focusTarget.focus === 'function') focusTarget.focus();
  });
}

function saveMessageFor(api, isEdit) {
  if (api === '/api/admin/admins') return isEdit ? 'Admin updated.' : 'Admin added.';
  if (api.includes('/employees')) return isEdit ? 'Employee updated.' : 'Employee added.';
  if (api.includes('/devices')) return isEdit ? 'Device updated.' : 'Device added.';
  if (api.includes('/shifts')) return isEdit ? 'Shift updated.' : 'Shift added.';
  if (api.endsWith('/checkout')) return 'Manual clock out saved.';
  if (api.endsWith('/void')) return 'Shift voided.';
  if (api.includes('/settings')) return 'Setting saved.';
  return 'Saved.';
}

function updateShiftDuration(form) {
  const preview = form && form.querySelector ? form.querySelector('[data-shift-duration]') : null;
  if (!preview) return;
  const start = form.elements?.start_time?.value;
  const end = form.elements?.end_time?.value;
  if (!start || !end) {
    preview.hidden = true;
    preview.textContent = '';
    preview.classList?.remove('shift-duration-warn');
    return;
  }
  const parseMin = val => {
    const parts = val.split(':').map(Number);
    return parts.length >= 2 && Number.isFinite(parts[0]) && Number.isFinite(parts[1])
      ? parts[0] * 60 + parts[1]
      : NaN;
  };
  const sMin = parseMin(start), eMin = parseMin(end);
  if (!Number.isFinite(sMin) || !Number.isFinite(eMin)) return;
  const mins = (eMin - sMin + 1440) % 1440;
  preview.hidden = false;
  if (mins === 0) {
    preview.textContent = 'Start and end time must be different.';
    preview.classList?.add('shift-duration-warn');
    return;
  }
  const h = Math.floor(mins / 60), m = mins % 60;
  const dur = h + 'h ' + String(m).padStart(2, '0') + 'm';
  if (mins > 840) {
    preview.textContent = 'Duration: ' + dur + ' · Exceeds 14 hour maximum.';
    preview.classList?.add('shift-duration-warn');
    return;
  }
  preview.classList?.remove('shift-duration-warn');
  preview.textContent = 'Duration: ' + dur + (eMin < sMin ? ' · Overnight' : '');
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

function credentials(data) {
  const dialog = find('#credentials');
  dialog.querySelector('[name=setup_bundle]').value = [
    location.origin, data.device_code, data.secret_key, dialog.dataset.branchCode
  ].join('|');
  for (const key of ['device_code', 'secret_key']) {
    dialog.querySelector('[name=' + key + ']').value = data[key];
  }
  dialog.showModal();
  dialog.onclose = () => location.reload();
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
    if (box.disabled) continue;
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
  form.querySelector('[data-all-label]').textContent = search ? 'Select result' : 'Select all';
  form.querySelector('[data-branch-empty]').hidden = visible > 0;
  form.querySelector('[data-branch-count]').textContent = selected + ' of ' + Array.from(boxes).filter(b => !b.disabled).length + ' selected';
}

function initAdminForm(form, row) {
  const editing = Boolean(row.id);
  for (const input of form.querySelectorAll('[name="branch_ids"]')) {
    input.checked = (row.branch_ids || []).includes(input.value);
    const archived = input.closest('[data-archived-access]');
    if (archived) {
      input.disabled = !input.checked;
      archived.hidden = input.disabled;
    }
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
  for (const selector of ['main', '.rail-top', '.skip-link']) {
    const section = find(selector);
    if (section) section.inert = open;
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

function storageKey(box) {
  const shell = find('.shell')?.dataset;
  return ['hadirkan', shell?.account, location.pathname, shell?.branch, box.dataset.table].join(':');
}

function stateFor(box) {
  const key = box.dataset.table || 'default';
  if (!tableState.has(key)) {
    const fallback = Number(box.dataset.defaultSize);
    try {
      const stored = JSON.parse(sessionStorage.getItem(storageKey(box)));
      if (stored && typeof stored.search === 'string' && stored.filters && typeof stored.filters === 'object'
          && PAGE_SIZES.includes(stored.size) && Number.isInteger(stored.page)) tableState.set(key, stored);
    } catch {}
    if (!tableState.has(key)) tableState.set(key, {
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
  const multi = (box.dataset.filterMulti || '').split(',');
  const matched = rows.filter(row => {
    const haystack = (row.dataset.search || row.textContent || '').toLowerCase();
    for (const term of terms) {
      if (!haystack.includes(term)) return false;
    }
    for (const [key, expected] of activeFilters) {
      const raw = row.dataset[key] || '';
      const values = multi.includes(key) ? raw.split(',') : [raw];
      if (!values.includes(expected)) return false;
    }
    return true;
  });

  const resetBtn = box.querySelector('[data-table-reset]');
  if (resetBtn) resetBtn.hidden = terms.length === 0 && activeFilters.length === 0;

  const total = matched.length;
  const totalPages = Math.max(1, Math.ceil(total / state.size));
  state.page = Math.min(Math.max(1, state.page), totalPages);
  try { sessionStorage.setItem(storageKey(box), JSON.stringify(state)); } catch {}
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

function initAdmin() {
  initTables(document);
  find('#credentials')?.addEventListener('cancel', event => event.preventDefault());
  window.matchMedia?.('(max-width: 800px)').addEventListener('change', () => setNavOpen(false));
  const panel = find('[data-dashboard]');
  if (panel) startRefresh(panel);
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initAdmin, {once:true});
else initAdmin();

function startRefresh(panel) {
  let busy = false;
  const warning = find('[data-refresh-error]');
  async function refresh() {
    if (busy || document.hidden || find('dialog[open]')) return;
    busy = true;
    try {
      const html = await requestWithTimeout(panel.dataset.dashboard, {
        cache: 'no-store', redirect: 'manual', headers: {'X-Dashboard':'1'}
      }, response => {
        if ([401,403].includes(response.status) || response.type === 'opaqueredirect') {
          adminSignIn();
          return null;
        }
        if (!response.ok) throw new Error();
        return response.text();
      });
      if (!html || document.hidden || find('dialog[open]')) return;
      const fragment = document.createElement('template');
      fragment.innerHTML = html;
      if (!fragment.content.querySelector('[data-table="activity"]') || fragment.content.querySelector('main')) throw new Error();
      rememberFocus(panel);
      panel.replaceChildren(fragment.content);
      restoreFocus(panel);
      warning.hidden = true;
    } catch {
      warning.hidden = false;
    } finally {
      busy = false;
    }
  }
  setInterval(refresh, 30000);
  document.addEventListener('visibilitychange', refresh);
}

function rememberFocus(target) {
  const active = document.activeElement;
  if (!active || !target || typeof target.contains !== 'function' || !target.contains(active)) {
    savedFocus = null;
    return;
  }
  const box = active.closest && active.closest('[data-table]');
  savedFocus = {
    table: box ? box.dataset.table : '',
    search: Boolean(active.matches && active.matches('[data-table-search]')),
    filter: active.dataset ? active.dataset.tableFilter : '',
    size: Boolean(active.matches && active.matches('[data-table-size]')),
    reset: Boolean(active.matches && active.matches('[data-table-reset]')),
    page: active.dataset ? active.dataset.tablePage : '',
    photo: active.dataset ? active.dataset.photo : '',
    href: active.tagName === 'A' && typeof active.getAttribute === 'function' ? active.getAttribute('href') : '',
    start: typeof active.selectionStart === 'number' ? active.selectionStart : null,
    end: typeof active.selectionEnd === 'number' ? active.selectionEnd : null
  };
}

function restoreFocus(target) {
  initTables(target);
  if (!savedFocus || typeof document.querySelector !== 'function') return;
  let el = null;
  const box = savedFocus.table ? document.querySelector('[data-table="' + savedFocus.table + '"]') : null;
  if (box) {
    if (savedFocus.search) el = box.querySelector('[data-table-search]');
    else if (savedFocus.filter) el = box.querySelector('[data-table-filter="' + savedFocus.filter + '"]');
    else if (savedFocus.size) el = box.querySelector('[data-table-size]');
    else if (savedFocus.reset) el = box.querySelector('[data-table-reset]');
    else if (savedFocus.page) el = box.querySelector('[data-table-page="' + savedFocus.page + '"]');
    else if (savedFocus.photo) el = box.querySelector('[data-photo="' + savedFocus.photo + '"]');
  } else if (savedFocus.href && target && typeof target.querySelectorAll === 'function') {
    for (const link of target.querySelectorAll('a')) {
      if (typeof link.getAttribute === 'function' && link.getAttribute('href') === savedFocus.href) {
        el = link;
        break;
      }
    }
  }
  if (el && !el.hidden && !el.disabled && typeof el.focus === 'function') {
    el.focus();
    if (savedFocus.start !== null && typeof el.setSelectionRange === 'function') {
      el.setSelectionRange(savedFocus.start, savedFocus.end);
    }
  }
  savedFocus = null;
}

document.addEventListener('input', event => {
  const input = event.target;
  if (input?.matches?.('[data-branch-search]')) return refreshAccess(input.form);
  if (input && (input.name === 'start_time' || input.name === 'end_time')) return updateShiftDuration(input.form);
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
  if (target.name === 'start_time' || target.name === 'end_time') return updateShiftDuration(target.form);
  if (target.matches('[data-all-branches]')) return refreshAccess(target.form, target.checked);
  if (target.name === 'branch_ids') return refreshAccess(target.form);
  if (target.matches('[data-branch-picker]')) {
    const query = new URLSearchParams(location.search);
    for (const key of ['page','employee','device','search','action']) query.delete(key);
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
  if (!form.dataset.api?.startsWith('/api/admin/')) return;
  event.preventDefault();
  const fields = new FormData(form);
  const data = Object.fromEntries(fields);
  normalizePhone(data);
  for (const box of form.querySelectorAll('[type=checkbox]')) {
    if (box.name && box.name !== 'branch_ids' && !box.disabled) data[box.name] = box.checked;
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
    notice('Password does not match. Check both and try again.', 'error');
    return;
  }
  if (form.dataset.api.endsWith('/checkout')) {
    if (data.use_now) data.checkout = 'now';
    delete data.use_now;
  }
  if (!data.pin) delete data.pin;
  if (!data.telegram_bot_token) delete data.telegram_bot_token;
  const id = form.dataset.id;
  const button = event.submitter;
  if (button) button.disabled = true;
  try {
    const result = await send(form.dataset.api + (id ? '/' + id : ''),
      id ? 'PATCH' : form.dataset.method || 'POST', data);
    if (form.dataset.api === '/api/admin/branches') {
      flashNotice('Branch created. Add your team and counter here.', 'success');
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
    if ('print' in opt) window.print();
    if (opt.archive || opt.restore) {
      const close = !!opt.archive;
      if (await confirmAction({
        title: close ? 'Archive Branch' : 'Restore Branch',
        message: close ? 'Pause access and attendance at ' + opt.name + '? Existing data will be kept.'
          : 'Reopen ' + opt.name + ' and resume access for assigned staff?',
        confirmLabel: close ? 'Archive' : 'Restore', danger: close
      })) {
        await send('/api/admin/branches/' + (opt.archive || opt.restore), 'PATCH', {archived:close});
        flashNotice(close ? 'Branch archived.' : 'Branch restored.');
        location.assign('/admin/branches');
      }
      return;
    }
    if ('removeToken' in opt) {
      if (await confirmAction({title:'Remove Token', message:'Remove the saved bot token and turn off alert delivery?', confirmLabel:'Remove', danger:true})) {
        await send('/api/admin/settings','PATCH',{telegram_bot_token:null, telegram_notify_enabled:false});
        flashNotice('Token removed. Alert disabled.');
        location.reload();
      }
      return;
    }
    if (opt.void) {
      const dialog = find('#void-shift');
      if (dialog) {
        const form = dialog.querySelector('form');
        form.reset();
        form.dataset.api = '/api/admin/history/' + opt.void + '/void';
        const msg = dialog.querySelector('[data-void-message]');
        if (msg) msg.textContent = opt.voidSummary || '';
        dialog.showModal();
        const cancel = dialog.querySelector('.dialog-foot [data-close]');
        if (cancel && typeof cancel.focus === 'function') cancel.focus();
        return;
      }
      const ok = await confirmAction({
        title: 'Void Shift',
        message: 'Remove this clock in and any paired clock out for ' + (opt.voidSummary || 'this employee')
          + '? The employee will be able to record attendance again for that shift day. This action cannot be undone.',
        confirmLabel: 'Void Shift',
        danger: true
      });
      if (ok) {
        await send('/api/admin/history/' + opt.void + '/void', 'POST', {});
        flashNotice('Shift voided.', 'success');
        location.reload();
      }
      return;
    }
    if (opt.checkout) {
      const dialog = find('#correction');
      const form = dialog.querySelector('form');
      form.reset();
      form.dataset.api = '/api/admin/history/' + opt.checkout + '/checkout';
      const heading = dialog.querySelector('#correction-title');
      if (heading) heading.textContent = opt.active === 'yes' ? 'Help Clock Out' : 'Add Clock Out';
      form.elements.checkout.min = opt.start;
      if (opt.max) form.elements.checkout.max = opt.max;
      else if (typeof form.elements.checkout.removeAttribute === 'function') form.elements.checkout.removeAttribute('max');
      const useNow = form.elements.use_now;
      dialog.querySelector('[data-now-option]').hidden = opt.active !== 'yes';
      useNow.checked = false;
      form.elements.checkout.disabled = false;
      useNow.onchange = () => { form.elements.checkout.disabled = useNow.checked; };
      dialog.querySelector('p').textContent = opt.summary;
      dialog.showModal();
      return;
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
      const pinHint = form.querySelector('[data-pin-hint]');
      if (pinHint) pinHint.hidden = !row.id;
      const resetPasskey = form.querySelector('[data-reset-passkey]');
      if (resetPasskey) {
        resetPasskey.hidden = !row.has_passkey;
        const box = form.elements.reset_passkey;
        box.onchange = () => {
          form.elements.pin.required = box.checked;
          pinHint.hidden = box.checked;
        };
      }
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
        else if (input.type === 'time') input.value = row[input.name].slice(0, 5);
        else input.value = row[input.name] ?? '';
      }
      if (opt.open === 'admin-account') {
        initAdminForm(form, row);
        dialog.onclose = () => { form.reset(); resetSecretFields(form); };
      }
      if (opt.open === 'shift') updateShiftDuration(form);
      const zoneSearch = form.querySelector && form.querySelector('[data-zone-search]');
      if (zoneSearch && typeof filterTimeZones === 'function') filterTimeZones(zoneSearch);
      dialog.showModal();
    }
  } catch (error) {
    notice(error.message, 'error');
  }
});

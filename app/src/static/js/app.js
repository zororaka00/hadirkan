'use strict';
const find = selector => document.querySelector(selector);
const loginPage = ['/login', '/admin/login'].includes(location.pathname);
const pendingDestination = loginPage ? new URLSearchParams(location.search).get('next') || '' : '';
if (loginPage) history.replaceState(null, '', location.pathname);
window.addEventListener('pageshow', event => {
  if (event.persisted && location.pathname.startsWith('/admin/')) location.reload();
});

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
  const button = event.target.closest('button');
  if (!button) return;
  const opt = button.dataset;
  try {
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

'use strict';
// Loaded only on the employee sign-in page, after core.js.
(() => {
  const form = find('#employee-login');
  const login = find('#passkey');
  const create = find('#create-passkey');
  const pin = find('#pin-access');
  const status = find('#passkey-status');
  const scan = form.elements.scan.value;
  const now = serverClock(loginExpiry.dataset.now);
  const deadline = Date.parse(loginExpiry.dataset.expires);
  const supported = Boolean(window.isSecureContext && window.PublicKeyCredential &&
    navigator.credentials?.get && navigator.credentials?.create);
  const help = 'Passkey is unavailable in this browser. Scan again in Safari on iPhone or Chrome on Android with screen lock and iCloud Keychain or Google Password Manager enabled, or ask your workplace for PIN access.';
  let available = supported;
  let registration;
  let busy = false;

  function message(text) {
    status.textContent = text;
    status.hidden = false;
  }

  function showUnavailable() {
    available = false;
    login.hidden = true;
    create.hidden = true;
    if (!registration) {
      pin.hidden = false;
      pin.open = true;
    }
    message(help);
  }

  // Also support browsers without PublicKeyCredential.toJSON / parse*FromJSON.
  function decode(text) {
    const base64 = text.replace(/-/g, '+').replace(/_/g, '/');
    return Uint8Array.from(atob(base64), c => c.charCodeAt(0));
  }

  function encode(buffer) {
    const binary = String.fromCharCode(...new Uint8Array(buffer));
    return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }

  function serialize(key, enrolling) {
    const response = {clientDataJSON: encode(key.response.clientDataJSON)};
    if (enrolling) {
      response.attestationObject = encode(key.response.attestationObject);
    } else {
      response.authenticatorData = encode(key.response.authenticatorData);
      response.signature = encode(key.response.signature);
      response.userHandle = encode(key.response.userHandle);
    }
    return {id: key.id, rawId: encode(key.rawId), type: key.type, response};
  }

  function pending(value) {
    busy = value;
    login.disabled = create.disabled = form.querySelector('[type=submit]').disabled = value;
  }

  async function usePasskey(enrolling) {
    if (!available || busy || form.hidden || form.dataset.submitting || now() >= deadline) return;
    pending(true);
    let sent = false;
    let created = false;
    let refreshed = false;
    try {
      const options = enrolling ? registration : JSON.parse(login.dataset.options);
      const publicKey = {...options, challenge: decode(options.challenge), timeout: Math.max(1000, deadline - now())};
      if (enrolling) publicKey.user = {...options.user, id: decode(options.user.id)};
      const key = enrolling
        ? await navigator.credentials.create({publicKey})
        : await navigator.credentials.get({publicKey});
      if (!key) return message(enrolling
        ? 'Passkey setup canceled. Try again on your own phone before this scan expires.'
        : 'Passkey canceled. Try again before this scan expires.');
      created = enrolling;
      if (form.hidden || now() >= deadline) {
        if (enrolling) {
          message('Your phone created a passkey, but this scan expired before Hadirkan could save it. Scan the counter QR again and open First sign in or PIN access to finish setup.');
        } else {
          message('Scan expired before login finished. Scan the counter QR again.');
        }
        return;
      }
      const credential = serialize(key, enrolling);
      sent = true;
      const path = '/api/auth/employee/passkey/' + (enrolling ? 'register' : 'login');
      const result = await send(path, 'POST', {scan, credential});
      await finishSignIn(result.role, scan);
    } catch (error) {
      if (sent) {
        if (created) {
          message('Passkey was not saved to Hadirkan. ' + error.message + ' Scan the counter QR again and open First sign in or PIN access to finish setup.');
        } else if (error.status === 401 && !form.hidden && now() < deadline) {
          try {
            const fresh = await send('/api/auth/employee/passkey/options', 'POST', {scan});
            if (fresh && fresh.options) {
              login.dataset.options = JSON.stringify(fresh.options);
              refreshed = true;
              message(error.message);
            } else {
              message(error.message);
            }
          } catch {
            message(error.message);
          }
        } else {
          message(error.status === 401 || error.status === 403 ? error.message :
            error.message + ' Scan the counter QR again.');
        }
      } else if (error.name === 'NotAllowedError' || error.name === 'AbortError') {
        message(enrolling
          ? 'Passkey setup did not finish. Enable screen lock and iCloud Keychain or Google Password Manager, open this page in Safari or Chrome, try again, or ask your workplace for PIN access.'
          : 'Passkey canceled or unavailable. Try again, or open First sign in or PIN access if you have not set one up or have approved PIN access.');
      } else {
        message(help);
      }
    } finally {
      pending(false);
      // The server consumes a submitted challenge even when verification fails.
      if (sent && !refreshed) (enrolling ? create : login).hidden = true;
    }
  }

  if (supported) {
    login.hidden = false;
    pin.open = false;
    login.addEventListener('click', () => usePasskey(false));
    create.addEventListener('click', () => usePasskey(true));
    if (typeof window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable === 'function') {
      Promise.resolve(window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable())
        .then(ready => {
          if (!ready && !busy) showUnavailable();
        })
        .catch(() => {
          if (!busy) showUnavailable();
        });
    }
  } else {
    showUnavailable();
  }
  form.addEventListener('enroll', event => {
    login.hidden = true;
    pin.hidden = true;
    if (!available) return message(help);
    registration = event.detail;
    const next = loginExpiry.dataset.selfieRequired === 'true' ? 'take a selfie' : 'confirm attendance';
    message('Set up ' + registration.user.name + ' on your own phone. Confirm with your screen lock, then ' + next + '.');
    create.hidden = false;
    create.focus();
  });
  form.addEventListener('submit', event => {
    if (busy || form.hidden || pin.hidden) {
      event.preventDefault();
      event.stopPropagation();
    }
  });
})();

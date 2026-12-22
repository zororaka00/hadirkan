import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../src/static/js/core.js', import.meta.url), 'utf8');

function page(pathname, role, next = '', session = role, scan = '') {
  const trace = {requests: [], redirects: [], notice: {}, done: {hidden:true}};
  const listeners = {};
  const form = {
    dataset: {api: pathname === '/setup' ? '/api/setup' :
      '/api/auth/' + (pathname === '/admin/login' ? 'admin' : 'employee') + '/login'},
    querySelectorAll: () => [],
    reset: () => { trace.cleared = true; }
  };
  const location = {
    pathname, search: '?next=' + encodeURIComponent(next),
    replace: dest => trace.redirects.push(dest)
  };
  runInNewContext(source, {
    URLSearchParams, AbortController, location,
    history: {replaceState: (_, __, url) => { trace.path = url; }},
    window: {addEventListener() {}},
    document: {
      addEventListener: (name, fn) => { listeners[name] = fn; },
      querySelector: key => ({'#notice':trace.notice, '#setup-complete':trace.done})[key],
      body: {append() {}}
    },
    FormData: class { *[Symbol.iterator]() {yield ['scan',scan];} },
    setTimeout() {}, clearTimeout() {},
    fetch: async (uri, options) => {
      trace.requests.push(uri);
      if (uri === '/api/auth/session') {
        assert.equal(options.cache, 'no-store');
        assert.equal(options.credentials, 'same-origin');
        return {ok: !!session, status: session ? 200 : 401, json: async () => ({role:session})};
      }
      return {ok: true, json: async () => ({role})};
    }
  });
  return {
    trace, form,
    submit: () => listeners.submit({target:form, preventDefault() {}}),
    logout: () => listeners.click({target:{closest: () => ({dataset:{logout:''}})}})
  };
}

test('missing or stale cookies display a notice without navigating', async () => {
  for (const session of [null, 'EMPLOYEE']) {
    const p = page('/admin/login','ADMIN','/admin/devices',session);
    await p.submit();
    assert.deepEqual(p.trace.requests, ['/api/auth/admin/login','/api/auth/session']);
    assert.deepEqual(p.trace.redirects, []);
    assert.match(p.trace.notice.textContent, /session cookie.*HTTPS.*http:\/\/localhost/);
  }
});

test('employee sign-in ignores next and admin destinations stay on the allow list', async () => {
  const branch = '/admin/branches?branch=981bcbef-aae9-48ee-851c-486207948e57';
  for (const [path,role,next,target] of [
    ['/login','EMPLOYEE','/attendance?t=012345','/'],
    ['/login','EMPLOYEE','/attendance?t=1234567','/'],
    ['/login','EMPLOYEE','/admin/settings','/'],
    ['/admin/login','ADMIN','/admin/devices','/admin/devices'],
    ['/admin/login','SUPER_ADMIN','/admin/admins','/admin/admins'],
    ['/admin/login','ADMIN','/admin/admins','/admin/dashboard'],
    ['/setup','SUPER_ADMIN','','/admin/dashboard'],
    ['/admin/login','SUPER_ADMIN',branch,branch],
    ['/admin/login','ADMIN',branch,branch],
    ['/admin/login','ADMIN',branch + '&next=//other.test','/admin/dashboard'],
    ['/login','EMPLOYEE',branch,'/'],
    ['/admin/login','ADMIN','/attendance?t=123456','/admin/dashboard'],
    ['/admin/login','ADMIN','//other.test/admin/dashboard','/admin/dashboard'],
    ['/admin/login','ADMIN','/admin/login','/admin/dashboard'],
    ['/setup','ADMIN','/admin/settings','/admin/dashboard']
  ]) {
    const p = page(path,role,next);
    await p.submit();
    assert.deepEqual(p.trace.redirects,[target]);
    if (path !== '/setup') assert.equal(p.trace.path,path);
  }
});

test('only a well formed scan reference follows employee sign-in', async()=>{
  const scan='0'.repeat(32);
  for (const ref of [scan,scan+'&next=//example.com']) {
    const p=page('/login','EMPLOYEE','//example.com','EMPLOYEE',ref);
    await p.submit();
    assert.deepEqual(p.trace.redirects,[ref===scan?'/attendance?scan='+scan:'/']);
  }
});

test('a completed setup cannot be resubmitted if cookies are blocked', async () => {
  const p = page('/setup','ADMIN','',null);
  await p.submit();
  assert.equal(p.trace.cleared,true);
  assert.equal(p.form.hidden,true);
  assert.equal(p.trace.done.hidden,false);
  assert.deepEqual(p.trace.redirects,[]);
  assert.match(p.trace.notice.textContent,/session cookie/);
});

test('sign-out returns to the appropriate form', async () => {
  for (const [path,target] of [['/attendance','/'],['/admin/reports','/admin/login']]) {
    const p = page(path,'ADMIN');
    await p.logout();
    assert.deepEqual(p.trace.requests,['/api/auth/logout']);
    assert.deepEqual(p.trace.redirects,[target]);
  }
});

const passkeys = readFileSync(new URL('../src/static/js/passkeys.js', import.meta.url), 'utf8');

function phone({
  supported = true,
  platformAvailable = true,
  platformReject = false,
  canceled = false,
  expired = false,
  expireDuringCreate = false,
  failed = false,
  retryOptions = null,
  selfieRequired = false
} = {}) {
  const events = {};
  const calls = [];
  const scan = 'a'.repeat(32);
  let clock = 1000;
  const element = name => ({
    hidden: true, dataset: {}, focus() {},
    addEventListener(type, action) { events[name + ':' + type] = action; }
  });
  const login = element('login'), create = element('create'), pin = element('pin');
  const status = element('status'), submit = element('submit');
  const form = {...element('form'), hidden: false, elements: {scan: {value: scan}},
    querySelector: () => submit};
  const challenge = '-_8';
  login.dataset.options = JSON.stringify({challenge, rpId: 'example.org', userVerification: 'required'});
  pin.open = true;
  pin.hidden = false;
  const dom = {'#employee-login': form, '#passkey': login, '#create-passkey': create,
    '#pin-access': pin, '#passkey-status': status};
  const PublicKeyCredential = supported
    ? {
        isUserVerifyingPlatformAuthenticatorAvailable: () =>
          platformReject ? Promise.reject(new Error('blocked')) : Promise.resolve(platformAvailable)
      }
    : undefined;
  function operation(method) {
    return async ({publicKey}) => {
      calls.push([method,publicKey]);
      if (canceled) throw Object.assign(new Error(), {name: 'NotAllowedError'});
      if (method === 'create' && expireDuringCreate) {
        clock = 25000;
        form.hidden = true;
      }
      const raw = Uint8Array.of(251,255).buffer;
      return {id: challenge, type: 'public-key', rawId: raw, response: {
        clientDataJSON: raw, attestationObject: raw, userHandle: raw,
        authenticatorData: raw, signature: raw
      }};
    };
  }
  runInNewContext(passkeys, {
    atob, btoa, find: sel => dom[sel],
    serverClock: () => () => clock,
    loginExpiry: {dataset:{expires:new Date(expired ? 500 : 22000).toISOString(), selfieRequired: String(selfieRequired)}},
    window: {isSecureContext:true, PublicKeyCredential},
    navigator: {credentials:{get:operation('get'), create:operation('create')}},
    send: async (path,method,body) => {
      calls.push([path,method,body]);
      if (path === '/api/auth/employee/passkey/options') {
        if (retryOptions) return {options: retryOptions};
        throw Object.assign(new Error('Scan again.'), {status:403});
      }
      if (failed && (typeof failed === 'function' ? failed(calls.length) : true)) {
        throw Object.assign(new Error('Scan again.'), {status:401});
      }
      return {role:'EMPLOYEE'};
    },
    finishSignIn: (role,nonce) => calls.push([role,nonce])
  });
  return {login, create, pin, status, form, calls, scan,
    signIn: events['login:click'],
    enroll: () => events['form:enroll']({detail:{challenge,user:{id:challenge,name:'Alex'}}}),
    confirm: events['create:click']
  };
}

test('passkey sign-in uses binary challenge, no phone or PIN, then checks the session', async () => {
  const p = phone();
  assert.equal(p.login.hidden, false);
  assert.equal(p.pin.open, false);
  await Promise.all([p.signIn(),p.signIn()]);
  assert.equal(p.calls.length,3);
  const [[kind,key], [path,method,data], session] = p.calls;
  assert.equal(kind,'get');
  assert.equal(key.userVerification,'required');
  assert.deepEqual([...key.challenge],[251,255]);
  assert.equal(key.timeout,21000);
  assert.equal(path,'/api/auth/employee/passkey/login');
  assert.equal(method,'POST');
  assert.deepEqual(Object.keys(data),['scan','credential']);
  assert.equal(data.credential.response.signature,'-_8');
  assert.equal(data.credential.response.userHandle,'-_8');
  assert.equal(data.credential.response.attestationObject,undefined);
  assert.deepEqual(session,['EMPLOYEE',p.scan]);
});

test('PIN setup requires another tap to create the platform passkey', async () => {
  const p = phone();
  p.enroll();
  assert.equal(p.calls.length,0);
  assert.ok(p.pin.hidden && p.login.hidden && !p.create.hidden);
  await p.confirm();
  assert.equal(p.calls[0][0], 'create');
  assert.deepEqual([...p.calls[0][1].user.id],[251,255]);
  assert.equal(p.calls[1][0], '/api/auth/employee/passkey/register');
  assert.equal(p.calls[1][2].credential.response.attestationObject,'-_8');
  assert.equal(p.calls[1][2].credential.response.signature,undefined);
  assert.deepEqual(p.calls[2],['EMPLOYEE',p.scan]);
});

test('unavailable, canceled, failed and expired passkeys never silently sign in', async () => {
  const old = phone({supported:false});
  assert.ok(old.login.hidden && old.pin.open && !old.pin.hidden);
  assert.match(old.status.textContent,/Safari.*Chrome/);
  old.enroll();
  assert.ok(old.create.hidden && old.calls.length === 0);
  const expired = phone({expired:true});
  await expired.signIn();
  assert.equal(expired.calls.length,0);
  const cancel = phone({canceled:true});
  await cancel.signIn();
  assert.equal(cancel.calls.length,1);
  assert.ok(!cancel.login.disabled && !cancel.login.hidden);
  const bad = phone({failed:true});
  await bad.signIn();
  assert.equal(bad.calls.length,3);
  assert.equal(bad.calls[2][0],'/api/auth/employee/passkey/options');
  assert.ok(bad.login.hidden && !bad.status.hidden);

  const retryable = phone({
    failed: count => count === 2,
    retryOptions: {challenge: 'AQID', rpId: 'example.org', userVerification: 'required'}
  });
  await retryable.signIn();
  assert.equal(retryable.login.hidden, false);
  assert.equal(JSON.parse(retryable.login.dataset.options).challenge, 'AQID');
  await retryable.signIn();
  assert.deepEqual(retryable.calls.at(-1), ['EMPLOYEE', retryable.scan]);
});

test('passkey setup copy adapts to whether the branch requires a selfie', () => {
  const withoutSelfie = phone({selfieRequired: false});
  withoutSelfie.enroll();
  assert.match(withoutSelfie.status.textContent, /confirm attendance/);
  assert.doesNotMatch(withoutSelfie.status.textContent, /selfie/i);
  const withSelfie = phone({selfieRequired: true});
  withSelfie.enroll();
  assert.match(withSelfie.status.textContent, /take a selfie/);
});

test('missing platform authenticator opens PIN fallback and NotAllowedError explains device requirements', async () => {
  for (const opts of [{platformAvailable: false}, {platformReject: true}]) {
    const p = phone(opts);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(p.login.hidden, true);
    assert.equal(p.pin.open, true);
    assert.equal(p.status.hidden, false);
    assert.match(p.status.textContent, /iCloud Keychain.*Google Password Manager/);
    p.enroll();
    assert.equal(p.create.hidden, true);
  }
  const setupCancel = phone({canceled: true});
  setupCancel.enroll();
  await setupCancel.confirm();
  assert.equal(setupCancel.status.hidden, false);
  assert.match(setupCancel.status.textContent, /iCloud Keychain|Google Password Manager/);
  assert.match(setupCancel.status.textContent, /PIN access/);
});

test('orphaned passkey warning appears when scan expires or server save fails after device creation', async () => {
  const expiredMidPrompt = phone({expireDuringCreate: true});
  expiredMidPrompt.enroll();
  await expiredMidPrompt.confirm();
  assert.equal(expiredMidPrompt.calls.length, 1);
  assert.equal(expiredMidPrompt.status.hidden, false);
  assert.match(expiredMidPrompt.status.textContent, /created a passkey.*expired.*First sign in or PIN access/);

  const failedSave = phone({failed: true});
  failedSave.enroll();
  await failedSave.confirm();
  assert.equal(failedSave.status.hidden, false);
  assert.match(failedSave.status.textContent, /not saved to Hadirkan.*First sign in or PIN access/);
});

test('login scan countdown formats multi-minute expiry cleanly', () => {
  const expiryEl = {
    dataset: {
      now: '2026-12-22T12:00:00Z',
      expires: '2026-12-22T12:05:00Z',
      selfieRequired: 'false'
    },
    textContent: ''
  };
  const form = { hidden: false };
  runInNewContext(source, {
    URLSearchParams, AbortController,
    location: { pathname: '/login', search: '', replace() {} },
    history: { replaceState() {} },
    window: { addEventListener() {} },
    document: {
      addEventListener() {},
      querySelector: sel => ({ '#login-expiry': expiryEl, form })[sel],
      body: { append() {} }
    },
    setTimeout() {}, clearTimeout() {},
    fetch: async () => ({ ok: true, json: async () => ({}) })
  });
  assert.equal(expiryEl.textContent, 'QR scan expires in 5m 00s. Sign in and confirm attendance.');
});

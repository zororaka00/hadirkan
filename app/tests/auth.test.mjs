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

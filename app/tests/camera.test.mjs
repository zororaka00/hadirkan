import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { setImmediate } from 'node:timers/promises';

const source = readFileSync(new URL('../src/static/js/camera.js', import.meta.url), 'utf8');

// An in-memory camera, canvas and transport. No access to real cameras or networks.
const startTime = '2026-12-19T12:00:00Z';
const shift = {scheduled:'2026-12-19T16:00:00Z',deadline:'2026-12-20T04:00:00Z'};
async function preview(token, failure, active = false, sessionSeconds = 1800, selfieRequired = true, expires = '2026-12-19T12:00:40Z') {
  const elements = new Map();
  const find = key => {
    if (!selfieRequired && (key === 'video' || key === '#retry')) return null;
    if (!elements.has(key)) elements.set(key, { dataset:{}, remove() { this.removed = true; }, prepend() {} });
    return elements.get(key);
  };
  find('#attendance').dataset = {branchName:'Example branch', timezone:'UTC', scan:'test-scan', token,
    selfieRequired: String(selfieRequired),
    sessionExpires:new Date(Date.parse(startTime) + sessionSeconds * 1000).toISOString(),
    now:startTime, expires};
  find('#shift').dataset = active ? {...shift, checkIn:'original', ...active} : {};
  if (selfieRequired) {
    Object.assign(find('video'), {videoWidth: 1280, videoHeight: 720, readyState: 4, play: async () => {}});
  }
  const trace = {frames: 0, stops: 0, stamps: [], sent: [], cameras: 0};
  const canvas = {
    getContext: () => ({
      drawImage: () => trace.frames++,
      fillRect() {},
      fillText: text => trace.stamps.push(text)
    }),
    toDataURL: (_, quality) => 'data:image/jpeg;base64,' + (quality > 0.7 ? 'a'.repeat(205000) : 'YWJj')
  };
  runInNewContext(source, {
    notice(message){ trace.notice=message; },find, location:{search:'?t=999999'},
    setInterval(fn,ms){trace[ms]=fn;return ms;},
    clearInterval(ms){delete trace[ms];},
    serverClock: now => {trace.now=Date.parse(now);return () => trace.now;},
    requestWithTimeout: async () => {
      if (trace.status instanceof Error) throw trace.status;
      return trace.status;
    }, readJSON(){},
    history:{replaceState: (_,__,path) => { trace.path=path; }},
    document:{addEventListener(name,fn){ trace[name]=fn; trace.document=this; },createElement: name => name === 'canvas' ? canvas : {append(){}}},
    window:{addEventListener() {}},
    navigator:{mediaDevices:{getUserMedia: async options => {
      trace.cameras++;
      assert.equal(options.video.facingMode, 'user');
      assert.equal(options.audio, false);
      return { getTracks: () => [{ stop: () => trace.stops++ }] };
    }}},
    send: async (url, method, data) => {
      trace.sent.push({url, method, ...data});
      if (failure) throw Object.assign(new Error('Scan again'), {status: failure});
      return {type: active ? 'CHECK_OUT':'CHECK_IN', id:'receipt', device:'Counter', recorded_at:startTime,server_now:startTime,shift: active ? null:shift};
    }
  });
  await setImmediate();
  return {find, trace};
}

test('a single tap submits the watermarked compressed frame and stops the camera', async () => {
  const {find, trace} = await preview('012345');
  assert.equal(trace.path, '/attendance');
  assert.equal(find('#snap').disabled, false);
  await find('#snap').onclick();
  assert.deepEqual(trace.sent, [{
    url:'/api/attendance/submit', method:'POST', scan:'test-scan', token:'012345', selfie_base64:'YWJj'
  }]);
  assert.equal(trace.frames, 1);
  assert.equal(trace.stamps.length, 2);
  assert.equal(trace.stamps[0], 'Example branch');
  assert.equal(trace.stops, 1);
  assert.equal(find('#success').hidden, false);
});

test('without a code the camera stays off', async () => {
  const {find,trace} = await preview('');
  assert.equal(trace.cameras, 0);
  assert.equal(find('#rescan').hidden, false);
});

test('a stale or replayed code returns to the scan prompt', async () => {
  for (const code of [400,409]) {
    const {find,trace} = await preview('123456',code);
    await find('#snap').onclick();
    assert.equal(trace.stops, 1);
    assert.equal(find('#rescan').hidden, false);
    assert.equal(find('#scan-text').textContent, 'Scan again');
  }
});

test('backgrounding releases the camera and foregrounding starts a new stream',async () => {
  const {trace}=await preview('123456');
  trace.document.hidden=true;
  trace.visibilitychange();
  assert.equal(trace.stops,1);
  trace.document.hidden=false;
  trace.visibilitychange();
  await setImmediate();
  assert.equal(trace.cameras,2);
});

test('the scan expires separately from the shift and stops the camera', async () => {
  const {trace,find} = await preview('012345',null,true);
  trace.now+=41000;
  trace[1000]();
  assert.equal(trace.stops,1);
  assert.equal(find('#capture').hidden,true);
  assert.match(find('#scan-text').textContent,/expired/);
  assert.equal(find('#shift-time').textContent,'03:59:19');
});

test('after clock in, Done keeps the shift countdown until sign-in expires',async()=>{
  const {trace,find}=await preview('012345');
  await find('#snap').onclick();
  find('#done').onclick();
  assert.equal(find('#success').hidden,true);
  assert.equal(find('#shift').hidden,false);
  assert.equal(find('#shift-time').textContent,'04:00:00');
  assert.equal(find('#next').textContent,'Next: Clock Out');
  assert.equal(find('#session-time').textContent,'30:00');
  trace.now+=1800000;
  trace[1000]();
  assert.equal(find('#attendance').removed,true);
  assert.equal(find('#session-ended').hidden,false);
  assert.equal(trace.sent.length,1);
  assert.equal(trace[30000],undefined);
});

test('a later scan shows scheduled end and then the hard limit',async()=>{
  const later={scheduled:'2026-12-19T12:05:00Z',deadline:'2026-12-19T12:15:00Z'};
  const {trace,find}=await preview('012345',null,later);
  assert.equal(find('#shift-time').textContent,'00:05:00');
  trace.now=Date.parse(later.scheduled);
  trace[1000]();
  assert.match(find('#shift-note').textContent,/Clock out now/);
  assert.equal(find('#shift-time').textContent,'00:10:00');
  trace.now=Date.parse(later.deadline);
  trace[1000]();
  assert.match(find('#shift-note').textContent,/manager/);
  assert.equal(find('#shift-time').textContent,'00:00:00');
});

test('an unassigned employee sees the actual deadline and can leave now',async()=>{
  const {find}=await preview('123456',null,{scheduled:''});
  assert.match(find('#shift-target').textContent,/No shift/);
  assert.equal(find('#shift-time').textContent,'16:00:00');
  assert.match(find('#shift-note').textContent,/Clock Out Now/);
  assert.doesNotMatch(find('#shift-note').textContent,/Scan again/);
});

test('manager checkout retires a stale camera and updates the receipt',async()=>{
  const {trace,find}=await preview('123456',null,true);
  trace.status={server_now:startTime,checkout:startTime,manual_entry:true};
  await trace[30000]();
  assert.equal(trace.stops,1);
  assert.equal(find('#capture').hidden,true);
  assert.equal(find('#shift').hidden,true);
  assert.match(find('#success p').textContent,/manager/);
  assert.equal(find('#next').textContent,'Next: Clock In');
  assert.equal(trace.sent.length,0);
});

test('self checkout removes the timer immediately',async()=>{
  const {find}=await preview('012345',null,true);
  await find('#snap').onclick();
  assert.equal(find('#shift').hidden,true);
  assert.match(find('#success h2').textContent,/Clocked out/);
});

test('a rescan cannot restart the session or submit when it ends',async()=>{
  const {trace,find}=await preview('012345',null,true,5);
  trace.now+=4000;
  trace[1000]();
  assert.equal(find('#session-time').textContent,'00:01');
  assert.equal(find('#session-time').dataset.soon,'true');
  trace.now+=1000;
  await find('#snap').onclick();
  assert.equal(trace.stops,1);
  assert.equal(find('#snap').disabled,true);
  assert.equal(find('#attendance').removed,true);
  assert.equal(find('#session-ended').hidden,false);
  assert.equal(trace.sent.length,0);
  assert.equal(trace[1000],undefined);
});

test('returning after expiry does not restart the camera',async()=>{
  const {trace,find}=await preview('012345',null,true,5);
  trace.document.hidden=true;
  trace.visibilitychange();
  trace.now+=6000;
  trace.document.hidden=false;
  trace.visibilitychange();
  assert.equal(trace.cameras,1);
  assert.equal(find('#session-ended').hidden,false);
  assert.equal(trace.sent.length,0);
});

test('a server sign-out ends an open page during submission or shift refresh',async()=>{
  for (const submit of [true,false]) {
    const {trace,find}=await preview('012345',401,true);
    if (submit) await find('#snap').onclick();
    else {
      trace.status=Object.assign(new Error(),{status:401});
      await trace[30000]();
    }
    assert.equal(find('#attendance').removed,true);
    assert.equal(find('#session-ended').hidden,false);
    assert.equal(trace.stops,1);
  }
});

test('when selfies are disabled, attendance submits without requesting the camera or sending an image', async () => {
  const {find, trace} = await preview('012345', null, true, 1800, false);
  assert.equal(trace.cameras, 0);
  assert.equal(find('#capture').hidden, false);
  assert.equal(find('#snap').disabled, false);
  assert.equal(find('#hint').textContent, 'Tap below to record your attendance.');
  assert.match(find('#shift-note').textContent, /^Tap Clock Out Now\./);
  assert.doesNotMatch(find('#shift-note').textContent, /selfie/i);
  trace.document.hidden = true;
  trace.visibilitychange();
  trace.document.hidden = false;
  trace.visibilitychange();
  await setImmediate();
  assert.equal(trace.cameras, 0);
  assert.equal(find('#snap').disabled, false);
  await find('#snap').onclick();
  assert.deepEqual(trace.sent, [{
    url:'/api/attendance/submit', method:'POST', scan:'test-scan', token:'012345'
  }]);
  assert.equal(trace.frames, 0);
  assert.equal(find('#success').hidden, false);
  assert.equal(find('#shift').hidden, true);
});

test('multi-minute scan countdown formats as minutes and seconds then switches to seconds', async () => {
  const {find, trace} = await preview('012345', null, false, 1800, false, '2026-12-19T12:05:00Z');
  assert.equal(find('#scan-expiry').textContent, 'Scan expires in 5m 00s');
  trace.now += 245000;
  trace[1000]();
  assert.equal(find('#scan-expiry').textContent, 'Scan expires in 55s');
});

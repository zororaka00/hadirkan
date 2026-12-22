import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { setImmediate } from 'node:timers/promises';

const source = readFileSync(new URL('../src/static/js/camera.js', import.meta.url), 'utf8');

// An in-memory camera, canvas and transport. No access to real cameras or networks.
const startTime = '2026-12-19T12:00:00Z';
const shift = {scheduled:'2026-12-19T16:00:00Z',deadline:'2026-12-20T04:00:00Z'};
const readyShift = {scheduled:startTime,deadline:'2026-12-20T04:00:00Z'};
async function preview(token, failure, active = false, sessionSeconds = 1800, selfieRequired = true, expires = '2026-12-19T12:00:40Z', {done = false, completedToday = true} = {}) {
  const elements = new Map();
  const find = key => {
    if (!selfieRequired && (key === 'video' || key === '#retry')) return null;
    if (!elements.has(key)) elements.set(key, { dataset:{}, remove() { this.removed = true; }, prepend() {} });
    return elements.get(key);
  };
  find('#attendance').dataset = {branchName:'Example branch', timezone:'UTC', scan:'test-scan', token,
    selfieRequired: String(selfieRequired), done: String(done),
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
      if (typeof failure === 'function') {
        const result = failure(trace.sent.length);
        if (result) throw result;
      } else if (failure) {
        throw Object.assign(new Error('Scan again'), {status: failure});
      }
      return {type: active ? 'CHECK_OUT':'CHECK_IN', id:'receipt', device:'Counter', recorded_at:startTime,server_now:startTime,shift: active ? null:shift, completed_today: Boolean(active && completedToday)};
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
  const {trace,find} = await preview('012345',null,readyShift);
  trace.now+=41000;
  trace[1000]();
  assert.equal(trace.stops,1);
  assert.equal(find('#capture').hidden,true);
  assert.match(find('#scan-text').textContent,/expired/);
  assert.equal(find('#shift-time').textContent,'15:59:19');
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

test('a later scan blocks early clock out and unlocks at scheduled end then closes at the hard limit',async()=>{
  const later={scheduled:'2026-12-19T12:05:00Z',deadline:'2026-12-19T12:15:00Z'};
  const {trace,find}=await preview('012345',null,later,1800,true,'2026-12-19T12:10:00Z');
  assert.equal(trace.cameras,0);
  assert.equal(find('#capture').hidden,true);
  assert.equal(find('#snap').disabled,true);
  assert.equal(find('#shift-time').textContent,'00:05:00');
  assert.match(find('#shift-note').textContent,/Clock out opens when your shift ends/);
  await find('#snap').onclick();
  assert.equal(trace.sent.length,0);
  trace.now=Date.parse(later.scheduled);
  trace[1000]();
  await setImmediate();
  assert.equal(trace.cameras,1);
  assert.equal(find('#capture').hidden,false);
  assert.equal(find('#snap').disabled,false);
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

test('manager checkout retires a stale camera and marks same day shifts done',async()=>{
  const {trace,find}=await preview('123456',null,readyShift);
  trace.status={server_now:startTime,checkout:startTime,manual_entry:true,completed_today:true};
  await trace[30000]();
  assert.equal(trace.stops,1);
  assert.equal(find('#capture').hidden,true);
  assert.equal(find('#shift').hidden,true);
  assert.match(find('#success p').textContent,/manager/);
  assert.equal(find('#next').textContent,'Done Today');
  assert.equal(trace.sent.length,0);
});

test('self checkout removes the timer and updates pill for same day vs overnight shifts',async()=>{
  const {find}=await preview('012345',null,readyShift);
  await find('#snap').onclick();
  assert.equal(find('#shift').hidden,true);
  assert.match(find('#success h2').textContent,/Clocked out/);
  assert.equal(find('#next').textContent,'Done Today');
  find('#done').onclick();
  assert.match(find('#scan-text').textContent,/Attendance completed for today/);

  const overnight=await preview('012345',null,readyShift,1800,false,'2026-12-19T12:05:00Z',{completedToday:false});
  await overnight.find('#snap').onclick();
  assert.equal(overnight.find('#next').textContent,'Next: Clock In');
  overnight.find('#done').onclick();
  assert.match(overnight.find('#scan-text').textContent,/next shift/);
});

test('a completed day page leaves the camera off and does not prompt to scan',async()=>{
  const {find,trace}=await preview('',null,false,1800,true,'2026-12-19T12:05:00Z',{done:true});
  assert.equal(trace.cameras,0);
  assert.equal(find('#rescan').hidden,undefined);
  assert.equal(find('#capture').hidden,undefined);
});

test('a rescan cannot restart the session or submit when it ends',async()=>{
  const {trace,find}=await preview('012345',null,readyShift,5);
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
  const {trace,find}=await preview('012345',null,readyShift,5);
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
    const {trace,find}=await preview('012345',401,readyShift);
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
  const {find, trace} = await preview('012345', null, {scheduled:''}, 1800, false);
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

test('early checkout 409 from clock skew keeps the scan token and unlocks once server time reaches end', async () => {
  const skewedShift = {scheduled:'2026-12-19T12:00:00Z', deadline:'2026-12-19T20:00:00Z'};
  const {find, trace} = await preview('012345', attempt => {
    if (attempt === 1) {
      return Object.assign(new Error('Clock out opens at 12:00 (Dec 19).'), {
        status: 409,
        data: {
          code: 'early_checkout',
          server_now: '2026-12-19T11:59:59Z',
          scheduled: '2026-12-19T12:00:00Z'
        }
      });
    }
    return null;
  }, skewedShift, 1800, false, '2026-12-19T12:05:00Z');
  assert.equal(find('#snap').disabled, false);
  await find('#snap').onclick();
  assert.equal(trace.sent.length, 1);
  assert.equal(find('#rescan').hidden, true);
  assert.equal(find('#capture').hidden, true);
  assert.equal(find('#snap').disabled, true);
  trace.now += 1500;
  trace[1000]();
  await setImmediate();
  assert.equal(find('#capture').hidden, false);
  assert.equal(find('#snap').disabled, false);
  await find('#snap').onclick();
  assert.equal(trace.sent.length, 2);
  assert.equal(find('#success').hidden, false);
});

test('voided shift 404 during refresh resets the employee screen to rescan', async () => {
  const {find, trace} = await preview('012345', null, readyShift, 1800, false, '2026-12-19T12:05:00Z');
  trace.status = Object.assign(new Error('Shift not found.'), {status: 404, data: {code: 'shift_voided'}});
  await trace[30000]();
  assert.equal(find('#shift').hidden, true);
  assert.equal(find('#next').textContent, 'Next: Clock In');
  assert.equal(find('#rescan').hidden, false);
  assert.match(find('#scan-text').textContent, /removed by a manager/);
});

test('expired shift 404 during refresh marks Missed Clock Out instead of manager removal', async () => {
  const {find, trace} = await preview('012345', null, readyShift, 1800, false, '2026-12-19T12:05:00Z');
  trace.status = Object.assign(new Error('Window closed.'), {
    status: 404,
    data: {code: 'shift_expired', server_now: '2026-12-20T05:00:00Z'}
  });
  await trace[30000]();
  assert.equal(find('#next').textContent, 'Missed Clock Out');
  assert.equal(find('#shift-label').textContent, 'Clock out window closed');
  assert.equal(find('#rescan').hidden, false);
  assert.match(find('#scan-text').textContent, /clock out window for this shift has closed/);
  assert.doesNotMatch(find('#scan-text').textContent, /removed by a manager/);
});

test('scan expiring while waiting for shift end advises rescanning after shift ends', async () => {
  const later = {scheduled:'2026-12-19T16:00:00Z', deadline:'2026-12-20T01:00:00Z'};
  const {find, trace} = await preview('012345', null, later, 1800, false, '2026-12-19T12:01:00Z');
  assert.equal(find('#capture').hidden, true);
  trace.now += 61000;
  trace[1000]();
  assert.equal(find('#rescan').hidden, false);
  assert.match(find('#scan-text').textContent, /after your shift ends/);
});

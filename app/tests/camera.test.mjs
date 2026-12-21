import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { setImmediate } from 'node:timers/promises';

const source = readFileSync(new URL('../src/static/js/camera.js', import.meta.url), 'utf8');

// An in-memory camera, canvas and transport. No access to real cameras or networks.
async function preview(search, failure) {
  const elements = new Map();
  const find = key => {
    if (!elements.has(key)) elements.set(key, { remove() {}, prepend() {} });
    return elements.get(key);
  };
  find('#attendance').dataset = { shop: 'Example shop', timezone: 'UTC' };
  Object.assign(find('video'), {videoWidth: 1280, videoHeight: 720, readyState: 4, play: async () => {}});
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
    notice(message){ trace.notice=message; },find, URLSearchParams, location:{search},
    history:{replaceState: (_,__,path) => { trace.path=path; }},
    document:{addEventListener(name,fn){ trace[name]=fn; trace.document=this; },createElement: name => name === 'canvas' ? canvas : {}},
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
      return {type: 'CHECK_IN', device: 'Counter', recorded_at: '2026-12-19T12:00:00Z'};
    }
  });
  await setImmediate();
  return {find, trace};
}

test('a single tap submits the watermarked compressed frame and stops the camera', async () => {
  const {find, trace} = await preview('?t=012345');
  assert.equal(trace.path, '/attendance');
  assert.equal(find('#snap').disabled, false);
  await find('#snap').onclick();
  assert.deepEqual(trace.sent, [{
    url:'/api/attendance/submit', method:'POST', token:'012345', selfie_base64:'YWJj'
  }]);
  assert.equal(trace.frames, 1);
  assert.equal(trace.stamps.length, 2);
  assert.equal(trace.stamps[0], 'Example shop');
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
    const {find,trace} = await preview('?t=123456',code);
    await find('#snap').onclick();
    assert.equal(trace.stops, 1);
    assert.equal(find('#rescan').hidden, false);
    assert.equal(find('#scan-text').textContent, 'Scan again');
  }
});

test('backgrounding releases the camera and foregrounding starts a new stream',async () => {
  const {trace}=await preview('?t=123456');
  trace.document.hidden=true;
  trace.visibilitychange();
  assert.equal(trace.stops,1);
  trace.document.hidden=false;
  trace.visibilitychange();
  await setImmediate();
  assert.equal(trace.cameras,2);
});

test('manual input gives feedback and preserves leading zero after trimming',async () => {
  const {trace,find}=await preview('');
  const token={value:'42',focus(){}};
  const event={preventDefault(){},target:{elements:{token},reset(){}}};
  find('#manual').onsubmit(event);
  assert.match(trace.notice,/six digit/);
  assert.equal(trace.cameras,0);
  token.value=' 012345 ';
  find('#manual').onsubmit(event);
  await setImmediate();
  await find('#snap').onclick();
  assert.equal(trace.sent[0].token,'012345');
});

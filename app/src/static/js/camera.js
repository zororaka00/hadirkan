'use strict';
(() => {
  let token = new URLSearchParams(location.search).get('t') || '';
  history.replaceState(null, '', '/attendance');
  const {shop, timezone} = find('#attendance').dataset;
  const video = find('video');
  const snap = find('#snap');
  const hint = find('#hint');
  const retry = find('#retry');
  const clock = new Intl.DateTimeFormat('en-GB', {
    timeZone: timezone, dateStyle: 'medium', timeStyle: 'medium'
  });
  const shortClock = new Intl.DateTimeFormat('en-US', {
    timeZone: timezone, month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false
  });
  let generation = 0, saving = false;
  function stop() {
    generation++;
    video.srcObject?.getTracks().forEach(track => track.stop());
    video.srcObject = null;
  }
  function scan(message) {
    stop();
    token = '';
    find('#capture').hidden = true;
    find('#rescan').hidden = false;
    if (message) find('#scan-text').textContent = message;
  }
  async function start() {
    if (!/^[0-9]{6}$/.test(token)) return scan();
    find('#rescan').hidden = true;
    find('#capture').hidden = false;
    snap.disabled = retry.hidden = true;
    stop();
    const attempt = generation;
    try {
      if (!navigator.mediaDevices) throw new Error();
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {facingMode:'user', width:{ideal:960}, height:{ideal:960}}, audio:false
      });
      if (attempt !== generation || document.hidden) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      video.srcObject = stream;
      await video.play();
      if (attempt !== generation) return;
      hint.textContent = 'Keep your face and the counter in view.';
      snap.disabled = false;
    } catch {
      if (attempt !== generation) return;
      stop();
      hint.textContent = 'Allow camera access in your browser and open the secure HTTPS page.';
      retry.hidden = false;
      if (typeof notice === 'function') notice('Camera permission required. Allow access or enter code manually.', 'warning');
    }
  }
  function capture() {
    if (!video.videoWidth || video.readyState < 2) throw new Error('Camera is not ready.');
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    for (const size of [960,720,480]) {
      const scale = Math.min(1,size / Math.max(video.videoWidth,video.videoHeight));
      canvas.width = Math.round(video.videoWidth * scale);
      canvas.height = Math.round(video.videoHeight * scale);
      ctx.drawImage(video,0,0,canvas.width,canvas.height);
      const font = Math.max(12,Math.round(canvas.width/30));
      ctx.fillStyle = 'rgba(8,32,27,.8)';
      ctx.fillRect(0,canvas.height-font*3.5,canvas.width,font*3.5);
      ctx.fillStyle = '#fff';
      ctx.font = 'bold ' + font + 'px sans-serif';
      ctx.fillText(shop,12,canvas.height-font*2,canvas.width-24);
      ctx.fillText(clock.format(Date.now()),12,canvas.height-font*.6,canvas.width-24);
      for (const quality of [.84,.67,.5]) {
        const encoded = canvas.toDataURL('image/jpeg',quality).split(',')[1];
        if (encoded.length <= 204800) return encoded;
      }
    }
    throw new Error('Could not compress this frame. Try again.');
  }
  snap.onclick = async () => {
    if (saving) return;
    saving = snap.disabled = true;
    if (manualSwitch) manualSwitch.disabled = true;
    hint.textContent = 'Saving your attendance…';
    try {
      const row = await send('/api/attendance/submit','POST',{token,selfie_base64:capture()});
      token = '';
      stop();
      const label = row.type === 'CHECK_IN' ? 'Clocked in' : 'Clocked out';
      const rowLabel = row.type === 'CHECK_IN' ? 'Check In' : 'Check Out';
      const stamp = new Date(row.recorded_at);
      const date = clock.format(stamp);
      find('#capture').hidden = true;
      find('#success').hidden = false;
      find('#success h2').textContent = '✓ ' + label;
      find('#success p').textContent = row.device + ' · ' + date;
      find('.empty')?.remove();
      const item = document.createElement('li');
      item.className = 'line';
      if (typeof item.append === 'function') {
        const left = document.createElement('span');
        left.textContent = rowLabel;
        const right = document.createElement('time');
        right.className = 'sub';
        right.textContent = shortClock.format(stamp).replace(', ', ' · ');
        item.append(left, right);
      } else {
        item.textContent = label + ' · ' + date;
      }
      find('#history').prepend(item);
      if (typeof notice === 'function') notice(label + ' recorded.', 'success');
    } catch (error) {
      if (typeof notice === 'function') notice(error.message, 'error');
      if ([400,409,429].includes(error.status)) return scan(error.message);
      if (error.status === 401) return location.replace('/login');
      hint.textContent = error.message;
      snap.disabled = false;
    } finally {
      saving = false;
      if (manualSwitch) manualSwitch.disabled = false;
      if (token && !document.hidden && !video.srcObject) start();
    }
  };
  retry.onclick = start;
  const manualSwitch = find('#manual-switch');
  if (manualSwitch) manualSwitch.onclick = () => scan();
  find('#manual').onsubmit = event => {
    event.preventDefault();
    const input = event.target.elements.token;
    token = input.value.trim();
    if (!/^[0-9]{6}$/.test(token)) {
      token = '';
      input.focus();
      return notice('Enter the six digit code shown on the counter.', 'error');
    }
    event.target.reset();
    start();
  };
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stop();
    else if (token && !saving) start();
  });
  window.addEventListener('pagehide', stop);
  window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  start();
})();

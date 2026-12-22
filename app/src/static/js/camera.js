'use strict';
(() => {
  const data = find('#attendance').dataset;
  const {branchName, timezone, scan: nonce, now, expires} = data;
  const selfieRequired = data.selfieRequired === 'true';
  let completedToday = data.done === 'true';
  let token = completedToday ? '' : data.token;
  delete data.scan;
  delete data.token;
  let serverNow = serverClock(now);
  const expiry = Date.parse(expires);
  const sessionEnd = Date.parse(data.sessionExpires);
  const sessionTime = find('#session-time');
  let ended = false;
  history.replaceState(null, '', '/attendance');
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
  let generation = 0, saving = false, waitingForShiftEnd = false;
  const shift = find('#shift');
  let checkIn = shift.dataset.checkIn;
  let scheduled = Date.parse(shift.dataset.scheduled);
  let deadline = Date.parse(shift.dataset.deadline);
  let checking = false;
  function setNext(state) {
    const next = find('#next');
    if (state === 'done') {
      next.textContent = 'Done Today';
      next.className = 'pill ok';
    } else if (state === 'out') {
      next.textContent = 'Next: Clock Out';
      next.className = 'pill';
    } else {
      next.textContent = 'Next: Clock In';
      next.className = 'pill ok';
    }
  }
  function earlyCheckout(time = serverNow()) {
    return Boolean(checkIn && Number.isFinite(scheduled) && time < scheduled);
  }
  function countdown(ms) {
    const seconds = Math.max(0, Math.ceil(ms / 1000));
    return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
      .map(n => String(n).padStart(2, '0')).join(':');
  }
  function endSession() {
    if (ended) return;
    ended = true;
    clearInterval(tickTimer);
    clearInterval(statusTimer);
    stop();
    waitingForShiftEnd = false;
    checkIn = token = '';
    snap.disabled = true;
    find('#attendance').remove();
    find('#session-ended').hidden = false;
  }
  function sessionActive(time = serverNow()) {
    if (ended) return false;
    if (time < sessionEnd) return true;
    endSession();
    return false;
  }
  function tick() {
    const time = serverNow();
    if (!sessionActive(time)) return false;
    sessionTime.textContent = countdown(sessionEnd - time).slice(3);
    sessionTime.dataset.soon = String(sessionEnd - time <= 60000);
    if (token && !saving) {
      if (time >= expiry) {
        scan(earlyCheckout(time)
          ? 'Scan expired. Scan the counter QR again after your shift ends.'
          : 'Scan expired. Scan the counter QR again.');
      } else {
        const left = Math.ceil((expiry - time) / 1000);
        const text = left >= 60
          ? Math.floor(left / 60) + 'm ' + String(left % 60).padStart(2, '0') + 's'
          : left + 's';
        find('#scan-expiry').textContent = 'Scan expires in ' + text;
      }
    }
    if (!checkIn) return false;
    const hasSchedule = Number.isFinite(scheduled);
    const early = hasSchedule && time < scheduled;
    const due = hasSchedule && time >= scheduled;
    const useSchedule = hasSchedule && early;
    shift.hidden = false;
    shift.dataset.due = String(due || time >= deadline);
    find('#shift-target').textContent = hasSchedule ? 'Scheduled end · ' + shortClock.format(scheduled) : 'No shift schedule assigned';
    find('#shift-limit').textContent = 'Latest clock out · ' + shortClock.format(deadline) + ' · ' + timezone;
    find('#shift-label').textContent = useSchedule ? 'Shift ends in' : 'Time left to clock out';
    find('#shift-time').textContent = countdown((useSchedule ? scheduled : deadline) - time);
    const action = token
      ? (selfieRequired ? 'Take a selfie and tap Clock Out Now.' : 'Tap Clock Out Now.')
      : 'Scan the counter QR again when you leave.';
    find('#shift-note').textContent = early
      ? 'Clock out opens when your shift ends. Ask your manager if you need to leave early.'
      : due
        ? 'Your shift has ended. Clock out now or ask your manager for help.'
        : action;
    if (time >= deadline) {
      find('#shift-label').textContent = 'Clock out window closed';
      find('#shift-note').textContent = 'Ask your manager to record your actual leaving time.';
      if (token && !saving) scan('The clock out window for this shift has closed. Ask your manager to record your clock out.');
      find('#next').textContent = 'Missed Clock Out';
      // Allow a final status update if a manager closed the shift while the tab slept.
      if (time > deadline + 60000) checkIn = '';
    } else if (waitingForShiftEnd && !early && token && !saving && !document.hidden) {
      start();
      return true;
    }
    return false;
  }
  async function refreshShift() {
    if (checking || !checkIn || document.hidden || saving || !sessionActive()) return;
    const id = checkIn;
    checking = true;
    try {
      const status = await requestWithTimeout('/api/attendance/shift?check_in=' + encodeURIComponent(id),
        {cache:'no-store'}, readJSON);
      if (id !== checkIn || saving || !sessionActive()) return;
      serverNow = serverClock(status.server_now);
      if ('scheduled' in status) scheduled = Date.parse(status.scheduled || '');
      if (status.deadline) deadline = Date.parse(status.deadline);
      if (status.checkout) {
        checkIn = '';
        waitingForShiftEnd = false;
        completedToday = Boolean(status.completed_today);
        setNext(completedToday ? 'done' : 'in');
        shift.hidden = true;
        if (token) { stop(); token = ''; find('#capture').hidden = true; }
        find('#rescan').hidden = true;
        find('#success').hidden = false;
        find('#success h2').textContent = '✓ Clocked out';
        find('#success p').textContent = (status.manual_entry ? 'Recorded by a manager · ' : '') + clock.format(new Date(status.checkout));
        addActivity(status.manual_entry ? 'Check Out · Manual' : 'Check Out', new Date(status.checkout));
      }
      tick();
    } catch (error) {
      if (error.status === 401) endSession();
      else if (error.status === 404 && error.data?.code === 'shift_expired') {
        if (error.data.server_now) serverNow = serverClock(error.data.server_now);
        waitingForShiftEnd = false;
        find('#shift-label').textContent = 'Clock out window closed';
        find('#shift-note').textContent = 'Ask your manager to record your actual leaving time.';
        find('#next').textContent = 'Missed Clock Out';
        if (token && !saving) scan('The clock out window for this shift has closed. Ask your manager to record your clock out.');
        checkIn = '';
      } else if (error.status === 404) {
        checkIn = '';
        waitingForShiftEnd = false;
        completedToday = false;
        setNext('in');
        shift.hidden = true;
        scan('This shift was removed by a manager. Scan the counter QR again if needed.');
      }
    } finally { checking = false; }
  }
  function addActivity(label, stamp) {
    find('.empty')?.remove();
    const item = document.createElement('li');
    item.className = 'line';
    const left = document.createElement('span');
    left.textContent = label;
    const right = document.createElement('time');
    right.className = 'sub';
    right.textContent = shortClock.format(stamp).replace(', ', ' · ');
    item.append(left, right);
    find('#history').prepend(item);
  }
  function stop() {
    generation++;
    if (video && video.srcObject) {
      video.srcObject.getTracks().forEach(track => track.stop());
      video.srcObject = null;
    }
  }
  function scan(message) {
    stop();
    waitingForShiftEnd = false;
    token = '';
    find('#capture').hidden = true;
    find('#rescan').hidden = false;
    if (message) find('#scan-text').textContent = message;
  }
  async function start() {
    if (!sessionActive() || completedToday) return;
    if (!/^[0-9]{6}$/.test(token)) return scan();
    if (earlyCheckout()) {
      waitingForShiftEnd = true;
      stop();
      find('#rescan').hidden = true;
      find('#capture').hidden = true;
      snap.disabled = true;
      return;
    }
    waitingForShiftEnd = false;
    find('#rescan').hidden = true;
    find('#capture').hidden = false;
    if (!selfieRequired) {
      hint.textContent = 'Tap below to record your attendance.';
      snap.disabled = false;
      return;
    }
    snap.disabled = true;
    if (retry) retry.hidden = true;
    stop();
    const attempt = generation;
    try {
      if (!navigator.mediaDevices) throw new Error();
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {facingMode:'user', width:{ideal:960}, height:{ideal:960}}, audio:false
      });
      if (attempt !== generation || document.hidden || !sessionActive()) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      video.srcObject = stream;
      await video.play();
      if (attempt !== generation || !sessionActive()) return;
      hint.textContent = 'Keep your face and the counter in view.';
      snap.disabled = false;
    } catch {
      if (attempt !== generation) return;
      stop();
      hint.textContent = 'Allow camera access in your browser and open the secure HTTPS page.';
      if (retry) retry.hidden = false;
      if (typeof notice === 'function') notice('Camera permission required. Allow access and try again.', 'warning');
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
      ctx.fillText(branchName,12,canvas.height-font*2,canvas.width-24);
      ctx.fillText(clock.format(serverNow()),12,canvas.height-font*.6,canvas.width-24);
      for (const quality of [.84,.67,.5]) {
        const encoded = canvas.toDataURL('image/jpeg',quality).split(',')[1];
        if (encoded.length <= 204800) return encoded;
      }
    }
    throw new Error('Could not compress this frame. Try again.');
  }
  snap.onclick = async () => {
    if (saving || !token || !sessionActive() || earlyCheckout()) return;
    if (serverNow() >= expiry) return scan('Scan expired. Scan the counter QR again.');
    saving = snap.disabled = true;
    hint.textContent = 'Saving your attendance…';
    try {
      const payload = selfieRequired
        ? {scan: nonce, token, selfie_base64: capture()}
        : {scan: nonce, token};
      const row = await send('/api/attendance/submit', 'POST', payload);
      if (!sessionActive()) return;
      waitingForShiftEnd = false;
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
      addActivity(rowLabel, stamp);
      serverNow = serverClock(row.server_now);
      completedToday = Boolean(row.completed_today);
      setNext(row.type === 'CHECK_IN' ? 'out' : completedToday ? 'done' : 'in');
      checkIn = row.shift ? row.id : '';
      shift.hidden = !checkIn;
      if (row.shift) {
        scheduled = Date.parse(row.shift.scheduled);
        deadline = Date.parse(row.shift.deadline);
        tick();
      }
      if (typeof notice === 'function') notice(label + ' recorded.', 'success');
    } catch (error) {
      if (error.status === 401) return endSession();
      if (!sessionActive()) return;
      if (typeof notice === 'function') notice(error.message, 'error');
      if (error.status === 409 && error.data?.code === 'early_checkout') {
        if (error.data.server_now) serverNow = serverClock(error.data.server_now);
        if (error.data.scheduled) scheduled = Date.parse(error.data.scheduled);
        waitingForShiftEnd = true;
        stop();
        find('#capture').hidden = true;
        snap.disabled = true;
        tick();
        return;
      }
      if ([400,403,409,429].includes(error.status)) return scan(error.message);
      hint.textContent = error.message;
      snap.disabled = false;
    } finally {
      saving = false;
      if (token && !document.hidden && selfieRequired && !video?.srcObject && !earlyCheckout()) start();
    }
  };
  if (retry) retry.onclick = start;
  find('#done').onclick = () => {
    find('#success').hidden = true;
    if (!checkIn) {
      scan(completedToday
        ? 'Attendance completed for today. Scan again on your next workday.'
        : 'Scan the counter QR at the start of your next shift.');
    }
  };
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stop();
    else {
      const started = tick();
      refreshShift();
      if (!started && token && !saving) start();
    }
  });
  const tickTimer = setInterval(tick, 1000);
  const statusTimer = setInterval(refreshShift, 30000);
  tick();
  window.addEventListener('pagehide', stop);
  window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  start();
})();

/* Fluctara — Programme preview player.
   Nothing here runs, loads, or decodes until a visitor opens a preview: the
   static page only carries the trigger. On open the excerpt is fetched, an
   analyser is attached per channel, and the views draw from the audio itself.
   Two analysers rather than one, because the whole point of a binaural pair is
   the relationship between the channels, and a single merged analyser cannot
   show it. */
(function () {
  'use strict';

  var dialog = document.getElementById('preview-dialog');
  var triggers = document.querySelectorAll('[data-preview-src]');
  if (!dialog || !triggers.length || typeof dialog.showModal !== 'function') return;

  var audio = document.getElementById('preview-audio');
  var canvas = document.getElementById('preview-canvas');
  var titleEl = document.getElementById('preview-title');
  var metaEl = document.getElementById('preview-meta');
  var closeBtn = document.getElementById('preview-close');
  var modeBtns = dialog.querySelectorAll('[data-preview-mode]');
  if (!audio || !canvas || !closeBtn) return;

  var ctx = canvas.getContext('2d');
  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var audioCtx = null, splitter = null, left = null, right = null;
  var timeL = null, timeR = null, freqData = null;
  var mode = 'lissajous';
  var frame = 0;
  var running = false;
  var opener = null;

  function palette() {
    var styles = getComputedStyle(document.documentElement);
    return {
      line: (styles.getPropertyValue('--accent-cyan') || '#00d4ff').trim(),
      dim: (styles.getPropertyValue('--text-secondary') || '#a0a4b8').trim(),
      bg: (styles.getPropertyValue('--bg-primary') || '#0a0e1a').trim()
    };
  }

  function resize() {
    var dpr = window.devicePixelRatio || 1;
    canvas.width = canvas.offsetWidth * dpr;
    canvas.height = canvas.offsetHeight * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function connect() {
    if (audioCtx) return;
    var Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return;
    audioCtx = new Ctor();
    var source = audioCtx.createMediaElementSource(audio);
    splitter = audioCtx.createChannelSplitter(2);
    left = audioCtx.createAnalyser();
    right = audioCtx.createAnalyser();
    left.fftSize = 2048;
    right.fftSize = 2048;
    source.connect(splitter);
    splitter.connect(left, 0);
    splitter.connect(right, 1);
    source.connect(audioCtx.destination);
    timeL = new Float32Array(left.fftSize);
    timeR = new Float32Array(right.fftSize);
    freqData = new Uint8Array(left.frequencyBinCount);
  }

  function drawLissajous(w, h, colours) {
    /* X is the left channel, Y is the right. For a binaural pair the figure
       rotates at exactly the beat frequency — the rotation rate is the thing
       the listener is buying, drawn directly rather than illustrated. */
    var size = Math.min(w, h) * 0.42;
    var cx = w / 2, cy = h / 2;
    ctx.strokeStyle = colours.line;
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    for (var i = 0; i < timeL.length; i++) {
      var x = cx + timeL[i] * size * 2.2;
      var y = cy - timeR[i] * size * 2.2;
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    }
    ctx.stroke();
  }

  function drawScope(w, h, colours) {
    var mid = h / 2, amp = h * 0.2;
    [[timeL, colours.line, -h * 0.22], [timeR, colours.dim, h * 0.22]].forEach(function (pair) {
      ctx.strokeStyle = pair[1];
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      for (var i = 0; i < pair[0].length; i += 2) {
        var x = (i / pair[0].length) * w;
        var y = mid + pair[2] + pair[0][i] * amp;
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.stroke();
    });
  }

  function drawSpectrum(w, h, colours) {
    left.getByteFrequencyData(freqData);
    var bars = 96, step = Math.floor(freqData.length / 6 / bars) || 1;
    var bw = w / bars;
    ctx.fillStyle = colours.line;
    for (var i = 0; i < bars; i++) {
      var v = freqData[i * step] / 255;
      var bh = v * h * 0.8;
      ctx.fillRect(i * bw, h - bh, Math.max(1, bw - 1.5), bh);
    }
  }

  function start() {
    if (running || !dialog.open || !audioCtx) return;
    running = true;
    window.requestAnimationFrame(draw);
  }

  function draw() {
    if (!dialog.open || !audioCtx) {
      running = false;
      return;
    }
    var w = canvas.offsetWidth, h = canvas.offsetHeight;
    var colours = palette();
    ctx.clearRect(0, 0, w, h);
    left.getFloatTimeDomainData(timeL);
    right.getFloatTimeDomainData(timeR);
    if (mode === 'lissajous') drawLissajous(w, h, colours);
    else if (mode === 'scope') drawScope(w, h, colours);
    else drawSpectrum(w, h, colours);
    frame++;
    if (!reduced || frame % 6 === 0) window.requestAnimationFrame(draw);
    else window.setTimeout(function () { window.requestAnimationFrame(draw); }, 100);
  }

  function setMode(next) {
    mode = next;
    modeBtns.forEach(function (button) {
      var on = button.getAttribute('data-preview-mode') === next;
      button.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }

  function open(trigger) {
    opener = trigger;
    audio.src = trigger.getAttribute('data-preview-src');
    if (titleEl) titleEl.textContent = trigger.getAttribute('data-preview-title') || 'Preview';
    if (metaEl) metaEl.textContent = trigger.getAttribute('data-preview-meta') || '';
    dialog.showModal();
    resize();
    setMode('lissajous');
    connect();
    if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
    var started = audio.play();
    if (started && started.catch) started.catch(function () { /* autoplay refused; the control remains */ });
    start();
  }

  function close() {
    running = false;
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    if (dialog.open) dialog.close();
    if (opener) opener.focus();
  }

  triggers.forEach(function (trigger) {
    trigger.addEventListener('click', function () { open(trigger); });
  });
  modeBtns.forEach(function (button) {
    button.addEventListener('click', function () { setMode(button.getAttribute('data-preview-mode')); });
  });
  closeBtn.addEventListener('click', close);
  dialog.addEventListener('cancel', function (event) { event.preventDefault(); close(); });
  window.addEventListener('resize', function () { if (dialog.open) resize(); });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState !== 'visible') {
      running = false;
      return;
    }
    if (dialog.open) {
      resize();
      start();
    }
  });
})();

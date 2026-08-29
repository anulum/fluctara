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
  var kindEl = document.getElementById('preview-kind');
  var modeBtns = dialog.querySelectorAll('[data-preview-mode]');
  if (!audio || !canvas || !closeBtn) return;

  var ctx = canvas.getContext('2d');
  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var audioCtx = null, splitter = null, left = null, right = null;
  var timeL = null, timeR = null, freqData = null;
  var mode = 'lissajous';
  var modes = {m: 3, n: 5, frequency: 80};
  var derived = {lissajous: true, scope: true, spectrum: true, chladni: false, faraday: false};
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

  /* Bessel J0, Abramowitz & Stegun 9.4.1 / 9.4.3. The Faraday figure needs it
     and pulling a library in for one function is not worth an extra request. */
  function besselJ0(x) {
    var ax = Math.abs(x), y, p, q;
    if (ax < 8) {
      y = x * x;
      p = 57568490574 + y * (-13362590354 + y * (651619640.7 +
          y * (-11214424.18 + y * (77392.33017 + y * -184.9052456))));
      q = 57568490411 + y * (1029532985 + y * (9494680.718 +
          y * (59272.64853 + y * (267.8532712 + y))));
      return p / q;
    }
    var z = 8 / ax, y2 = z * z, xx = ax - 0.785398164;
    p = 1 + y2 * (-0.1098628627e-2 + y2 * (0.2734510407e-4 +
        y2 * (-0.2073370639e-5 + y2 * 0.2093887211e-6)));
    q = -0.1562499995e-1 + y2 * (0.1430488765e-3 + y2 * (-0.6911147651e-5 +
        y2 * (0.7621095161e-6 + y2 * -0.934935152e-7)));
    return Math.sqrt(0.636619772 / ax) * (Math.cos(xx) * p - z * Math.sin(xx) * q);
  }

  /* Chladni and Faraday are computed plate figures, not measurements of the
     playing audio: the same equations the server-side generator uses. Only the
     contrast follows the audio, so the figure stays honest about what it is
     while still responding to the session.

     The field is evaluated once per parameter change at the full backing-store
     resolution — one value per device pixel — because nothing here is
     transmitted; the server generator's 128-cell default exists to keep a
     WebSocket payload small and has no bearing on a figure computed locally.
     Per frame only the threshold moves, and the pixel buffer is rebuilt solely
     when that threshold actually changes, so a still figure costs one blit. */
  var field = null, fieldKey = '', fieldImage = null, fieldLevel = -1;

  function buildField(sampler, key) {
    var pw = canvas.width, ph = canvas.height;
    field = new Float32Array(pw * ph);
    var peak = 0;
    for (var y = 0; y < ph; y++) {
      for (var x = 0; x < pw; x++) {
        var v = sampler(x / (pw - 1), y / (ph - 1));
        field[y * pw + x] = v;
        var a = v < 0 ? -v : v;
        if (a > peak) peak = a;
      }
    }
    // The server generator normalises by the peak; matching it keeps the
    // nodal threshold meaning the same thing in both implementations.
    var scale = 1 / (peak + 1e-12);
    for (var i = 0; i < field.length; i++) field[i] *= scale;
    fieldKey = key;
    fieldImage = ctx.createImageData(pw, ph);
    fieldLevel = -1;
  }

  function drawField(w, h, colours, sampler, key) {
    if (key !== fieldKey || field === null || fieldImage.width !== canvas.width) {
      buildField(sampler, key);
    }
    var energy = 0;
    for (var k = 0; k < timeL.length; k += 16) energy += Math.abs(timeL[k]);
    energy = Math.min(1, (energy / (timeL.length / 16)) * 6);
    // Quantise so an unchanged figure is not rebuilt every frame.
    var level = Math.round(energy * 48);
    if (level !== fieldLevel) {
      fieldLevel = level;
      var limit = 0.02 + (level / 48) * 0.03;
      var rgb = hexToRgb(colours.line);
      var px = fieldImage.data;
      for (var i = 0, o = 0; i < field.length; i++, o += 4) {
        var a = field[i] < 0 ? -field[i] : field[i];
        px[o] = rgb[0]; px[o + 1] = rgb[1]; px[o + 2] = rgb[2];
        px[o + 3] = a < limit ? Math.round(255 * (1 - a / limit)) : 0;
      }
    }
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.putImageData(fieldImage, 0, 0);
    ctx.restore();
  }

  function hexToRgb(value) {
    var hex = value.replace('#', '').trim();
    if (hex.length === 3) hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
    var n = parseInt(hex, 16);
    return isNaN(n) ? [0, 212, 255] : [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  function drawChladni(w, h, colours) {
    var m = modes.m, n = modes.n, pi = Math.PI;
    drawField(w, h, colours, function (x, y) {
      return Math.cos(m * pi * x) * Math.cos(n * pi * y) -
             Math.cos(n * pi * x) * Math.cos(m * pi * y);
    }, 'chladni:' + m + ':' + n + ':' + canvas.width);
  }

  function drawFaraday(w, h, colours) {
    var k = (2 * Math.PI * modes.frequency) / 343.0;
    drawField(w, h, colours, function (x, y) {
      var dx = x - 0.5, dy = y - 0.5;
      var r = Math.sqrt(dx * dx + dy * dy) * 2;
      if (r > 1) return 1;
      return besselJ0(k * r * 10) * Math.cos(3 * Math.atan2(dy, dx));
    }, 'faraday:' + modes.frequency + ':' + canvas.width);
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
    else if (mode === 'chladni') drawChladni(w, h, colours);
    else if (mode === 'faraday') drawFaraday(w, h, colours);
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
    if (kindEl) {
      kindEl.textContent = derived[next]
        ? 'Drawn from the playing audio.'
        : 'Computed plate figure, not a measurement of this audio.';
    }
  }

  function open(trigger) {
    opener = trigger;
    audio.src = trigger.getAttribute('data-preview-src');
    if (titleEl) titleEl.textContent = trigger.getAttribute('data-preview-title') || 'Preview';
    if (metaEl) metaEl.textContent = trigger.getAttribute('data-preview-meta') || '';
    modes = {
      m: parseInt(trigger.getAttribute('data-preview-m') || '3', 10),
      n: parseInt(trigger.getAttribute('data-preview-n') || '5', 10),
      frequency: parseFloat(trigger.getAttribute('data-preview-plate-hz') || '80')
    };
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

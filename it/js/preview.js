// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Programme preview player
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
  var armPanel = document.getElementById('preview-arm');
  var armWarning = document.getElementById('preview-arm-warning');
  var stopBtn = document.getElementById('preview-stop');
  var armBtns = dialog.querySelectorAll('[data-preview-profile]');
  var consentBox = document.getElementById('preview-consent');
  var stage = document.getElementById('preview-stage');
  var fullBtn = document.getElementById('preview-fullscreen');
  var modeBtns = dialog.querySelectorAll('[data-preview-mode]');
  if (!audio || !canvas || !closeBtn) return;

  var ctx = canvas.getContext('2d');
  var rmQ = window.matchMedia('(prefers-reduced-motion: reduce)');
  var reduced = rmQ.matches;
  if (rmQ.addEventListener) rmQ.addEventListener('change', function (e) {
    reduced = !!e.matches;
    if (dialog.open && mode === 'entrainment') showArmPanel();
  });
  var audioCtx = null, splitter = null, left = null, right = null;
  var timeL = null, timeR = null, freqData = null;
  var mode = 'lissajous';
  var modes = {m: 3, n: 5, frequency: 80, beatHz: 10};
  var openedAt = 0;
  var derived = {lissajous: true, oscilloscope: true, spectrum: true,
                 chladni: false, faraday: false, membrane: false,
                 concentric: false, 'spiral-right': false, 'spiral-left': false,
                 'double-spiral': false, tunnel: false, entrainment: false};
  var frame = 0;
  var running = false;
  var opener = null;

  /* The figures share the entrainment colour set, so one vocabulary covers both
     halves of the player. Brand cyan stays the default; the rest are the legacy
     schemes. */
  var scheme = 'brand';

  function schemeRgb() {
    if (scheme === 'brand') return null;
    if (scheme === 'spectrum') return spectrumRgb((Date.now() - openedAt) / 12000);
    return SCHEME_RGB[scheme] || null;
  }

  function palette() {
    var styles = getComputedStyle(document.documentElement);
    return {
      line: (styles.getPropertyValue('--accent-cyan') || '#54dcee').trim(),
      dim: (styles.getPropertyValue('--text-secondary') || '#91a5a8').trim(),
      bg: (styles.getPropertyValue('--bg-primary') || '#05090b').trim()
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

  /* Bessel J1, same source as J0. Together with the recurrence below they give
     every integer order the circular membrane modes need. */
  function besselJ1(x) {
    var ax = Math.abs(x), y, p, q, r;
    if (ax < 8) {
      y = x * x;
      p = x * (72362614232 + y * (-7895059235 + y * (242396853.1 +
          y * (-2972611.439 + y * (15704.48260 + y * -30.16036606)))));
      q = 144725228442 + y * (2300535178 + y * (18583304.74 +
          y * (99447.43394 + y * (376.9991397 + y))));
      return p / q;
    }
    var z = 8 / ax, y2 = z * z, xx = ax - 2.356194491;
    p = 1 + y2 * (0.183105e-2 + y2 * (-0.3516396496e-4 +
        y2 * (0.2457520174e-5 + y2 * -0.240337019e-6)));
    q = 0.04687499995 + y2 * (-0.2002690873e-3 + y2 * (0.8449199096e-5 +
        y2 * (-0.88228987e-6 + y2 * 0.105787412e-6)));
    r = Math.sqrt(0.636619772 / ax) * (Math.cos(xx) * p - z * Math.sin(xx) * q);
    return x < 0 ? -r : r;
  }

  /* Integer-order Bessel J. Upward recurrence is unstable for order above the
     argument, so it is used only where it is safe and Miller's downward
     recurrence covers the rest. */
  function besselJ(n, x) {
    if (n === 0) return besselJ0(x);
    if (n === 1) return besselJ1(x);
    var ax = Math.abs(x);
    if (ax === 0) return 0;
    var j, sign = x < 0 && n % 2 === 1 ? -1 : 1;
    if (ax > n) {
      var tox = 2 / ax, bjm = besselJ0(ax), bj = besselJ1(ax), bjp;
      for (j = 1; j < n; j++) {
        bjp = j * tox * bj - bjm;
        bjm = bj;
        bj = bjp;
      }
      return sign * bj;
    }
    var acc = 160, big = 1e10, small = 1e-10;
    var m = 2 * Math.floor((n + Math.floor(Math.sqrt(acc * n))) / 2);
    var jsum = 0, sum = 0, ans = 0, bjp2 = 0, bj2 = 1, tox2 = 2 / ax, bjm2;
    for (j = m; j > 0; j--) {
      bjm2 = j * tox2 * bj2 - bjp2;
      bjp2 = bj2;
      bj2 = bjm2;
      if (Math.abs(bj2) > big) {
        bj2 *= small; bjp2 *= small; ans *= small; sum *= small;
      }
      if (jsum) sum += bj2;
      jsum = !jsum;
      if (j === n) ans = bjp2;
    }
    sum = 2 * sum - bj2;
    return sign * (ans / sum);
  }

  /* The k-th positive zero of J_order, found by scanning for a sign change and
     bisecting. McMahon's expansion would do, but bisecting our own J keeps the
     eigenvalue consistent with the function actually drawn. */
  function besselZero(order, count) {
    var found = 0, step = 0.05, prev = besselJ(order, 0.001), x = 0.001;
    while (x < 200) {
      var next = x + step, value = besselJ(order, next);
      if (prev === 0 || (prev < 0) !== (value < 0)) {
        found++;
        if (found === count) {
          var lo = x, hi = next;
          for (var i = 0; i < 60; i++) {
            var mid = (lo + hi) / 2;
            if ((besselJ(order, lo) < 0) !== (besselJ(order, mid) < 0)) hi = mid;
            else lo = mid;
          }
          return (lo + hi) / 2;
        }
      }
      prev = value;
      x = next;
    }
    return Math.PI * count;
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
  var fieldA = null, fieldB = null, fieldS = null, fieldKey = '', fieldImage = null;

  /* Two component fields rather than one. A standing pattern is a pair of
     degenerate modes, and advancing the phase between them makes the nodal
     lines move and reshape: for Chladni the two orientations exchange, for the
     circular figures the mode rotates. The alternative — modulating overall
     brightness — would be a full-field flicker, which is exactly what the
     entrainment view is gated behind, so it is not used here. */
  /* Mask empty corners outside the disc so Faraday rings scale on the disc only. */
  var fCvs = null, fCtx = null;
  function fieldDims() {
    var cw = Math.max(1, canvas.width), ch = Math.max(1, canvas.height), s = Math.min(1, 320 / cw, 200 / ch);
    return {pw: Math.max(2, Math.round(cw * s)), ph: Math.max(2, Math.round(ch * s))};
  }
  function buildField(samplerA, samplerB, key, support) {
    var d = fieldDims(), pw = d.pw, ph = d.ph;
    if (!fCvs) { fCvs = document.createElement('canvas'); fCtx = fCvs.getContext('2d'); }
    fCvs.width = pw; fCvs.height = ph;
    fieldA = new Float32Array(pw * ph);
    fieldB = new Float32Array(pw * ph);
    fieldS = support ? new Uint8Array(pw * ph) : null;
    var peak = 0;
    for (var y = 0; y < ph; y++) {
      for (var x = 0; x < pw; x++) {
        var i = y * pw + x, u = x / (pw - 1), v = y / (ph - 1);
        var a = samplerA(u, v), b = samplerB(u, v);
        var held = support ? support(u, v) : true;
        fieldA[i] = a;
        fieldB[i] = b;
        if (fieldS) fieldS[i] = held ? 1 : 0;
        var mag = Math.sqrt(a * a + b * b);
        if (held && mag > peak) peak = mag;
      }
    }
    // Normalise on the pair, the way the generator normalises on the field, so
    // the nodal threshold keeps one meaning through a whole rotation.
    var scale = 1 / (peak + 1e-12);
    for (var k = 0; k < fieldA.length; k++) {
      fieldA[k] *= scale;
      fieldB[k] *= scale;
    }
    fieldKey = key;
    fieldImage = fCtx.createImageData(pw, ph);
  }

  function drawField(w, h, colours, samplerA, samplerB, key, bands, support) {
    var dims = fieldDims();
    if (key !== fieldKey || fieldA === null || !fieldImage || fieldImage.width !== dims.pw || fieldImage.height !== dims.ph) {
      buildField(samplerA, samplerB, key, support);
    }
    var energy = 0;
    for (var k = 0; k < timeL.length; k += 16) energy += Math.abs(timeL[k]);
    energy = Math.min(1, (energy / (timeL.length / 16)) * 6);

    // One full exchange every eight beat cycles: fast enough to read as motion,
    // slow enough that nothing strobes.
    var turns = ((Date.now() - openedAt) / 1000) * (modes.beatHz / 8);
    var angle = turns * 2 * Math.PI;
    var ca = Math.cos(angle), sa = Math.sin(angle);
    var limit = 0.02 + energy * 0.03;
    var rgb = schemeRgb() || hexToRgb(colours.line);
    var px = fieldImage.data;
    if (bands) {
      /* A hypnotic spiral is filled alternating bands, not a wireframe: paint
         the half of the field where the value is positive and feather the edge
         so the arms do not alias into stair-steps. */
      var edge = 0.06;
      for (var b = 0, q = 0; b < fieldA.length; b++, q += 4) {
        var signed = fieldA[b] * ca - fieldB[b] * sa;
        var alpha = signed > edge ? 1 : signed < -edge ? 0 : (signed + edge) / (2 * edge);
        px[q] = rgb[0]; px[q + 1] = rgb[1]; px[q + 2] = rgb[2];
        px[q + 3] = Math.round(255 * alpha * (0.55 + energy * 0.45));
      }
    } else {
      for (var i = 0, o = 0; i < fieldA.length; i++, o += 4) {
        var value = fieldA[i] * ca - fieldB[i] * sa;
        if (value < 0) value = -value;
        px[o] = rgb[0]; px[o + 1] = rgb[1]; px[o + 2] = rgb[2];
        px[o + 3] = (fieldS && !fieldS[i]) || value >= limit
          ? 0 : Math.round(255 * (1 - value / limit));
      }
    }
    fCtx.putImageData(fieldImage, 0, 0);
    ctx.save(); ctx.imageSmoothingEnabled = true; ctx.drawImage(fCvs, 0, 0, w, h); ctx.restore();
  }

  function hexToRgb(value) {
    var hex = value.replace('#', '').trim();
    if (hex.length === 3) hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
    var n = parseInt(hex, 16);
    return isNaN(n) ? [84, 220, 238] : [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  function drawChladni(w, h, colours) {
    var m = modes.m, n = modes.n, pi = Math.PI;
    drawField(w, h, colours,
      function (x, y) { return Math.cos(m * pi * x) * Math.cos(n * pi * y); },
      function (x, y) { return Math.cos(n * pi * x) * Math.cos(m * pi * y); },
      'chladni:' + m + ':' + n + ':' + canvas.width);
  }

  function drawFaraday(w, h, colours) {
    var k = (2 * Math.PI * modes.frequency) / 343.0;
    function radial(x, y) {
      var dx = x - 0.5, dy = y - 0.5;
      return {r: Math.sqrt(dx * dx + dy * dy) * 2, th: Math.atan2(dy, dx)};
    }
    drawField(w, h, colours,
      function (x, y) { var p = radial(x, y); return p.r > 1 ? 0 : besselJ0(k * p.r * 10) * Math.cos(3 * p.th); },
      function (x, y) { var p = radial(x, y); return p.r > 1 ? 0 : besselJ0(k * p.r * 10) * Math.sin(3 * p.th); },
      'faraday:' + modes.frequency + ':' + canvas.width, false,
      function (x, y) { return radial(x, y).r <= 1; });
  }

  /* Circular membrane: the drumhead eigenmode J_m(k r) cos(m theta), with k the
     n-th zero of J_m — the same construction the legacy engine uses. */
  function drawMembrane(w, h, colours) {
    var m = Math.max(0, Math.min(modes.m, 10));
    var n = Math.max(1, Math.min(modes.n, 10));
    function radial(x, y) {
      var dx = (x - 0.5) * 2, dy = (y - 0.5) * 2;
      return {r: Math.sqrt(dx * dx + dy * dy), th: Math.atan2(dy, dx)};
    }
    function inDisc(x, y) { return radial(x, y).r <= 1; }
    if (m === 0) {
      /* The radially symmetric mode is concentric circles and has no angular
         structure to rotate. Mixing consecutive radial modes instead makes the
         rings reorganise from n circles to n+1 — both are real eigenmodes, so
         every frame in between is a state the membrane can actually take. */
      var kLow = besselZero(0, n), kHigh = besselZero(0, n + 1);
      drawField(w, h, colours,
        function (x, y) { var p = radial(x, y); return p.r > 1 ? 0 : besselJ0(kLow * p.r); },
        function (x, y) { var p = radial(x, y); return p.r > 1 ? 0 : besselJ0(kHigh * p.r); },
        'concentric:' + n + ':' + canvas.width, false, inDisc);
      return;
    }
    var k = besselZero(m, n);
    drawField(w, h, colours,
      function (x, y) { var p = radial(x, y); return p.r > 1 ? 0 : besselJ(m, k * p.r) * Math.cos(m * p.th); },
      function (x, y) { var p = radial(x, y); return p.r > 1 ? 0 : besselJ(m, k * p.r) * Math.sin(m * p.th); },
      'membrane:' + m + ':' + n + ':' + canvas.width, false, inDisc);
  }

  var SCHEME_RGB = {
    white: [255, 255, 255],
    warm: [245, 160, 72],
    cool: [100, 180, 255],
    red: [180, 96, 84],
    green: [60, 200, 100],
    purple: [150, 80, 200],
    spectrum: [201, 95, 95]
  };
  var ENTRAINMENT = {
    delta_sleep: {hz: 2, pattern: 'sine_pulse', scheme: 'red', brightness: 0.2, duty: 0.5},
    theta_meditation: {hz: 6, pattern: 'sine_pulse', scheme: 'purple', brightness: 0.3, duty: 0.5},
    safe_mode: {hz: 6, pattern: 'sine_pulse', scheme: 'warm', brightness: 0.25, duty: 0.5},
    color_therapy: {hz: 8, pattern: 'sine_pulse', scheme: 'spectrum', brightness: 0.5, duty: 0.5},
    alpha_relaxation: {hz: 10, pattern: 'sine_pulse', scheme: 'warm', brightness: 0.4, duty: 0.5},
    bilateral_hemisync: {hz: 10, pattern: 'bilateral', scheme: 'spectrum', brightness: 0.4, duty: 0.5},
    beta_focus: {hz: 14, pattern: 'sine_pulse', scheme: 'cool', brightness: 0.5, duty: 0.5},
    gamma_genus_40hz: {hz: 40, pattern: 'gamma_flicker', scheme: 'white', brightness: 0.6, duty: 0.4}
  };
  var ENTRAINMENT_MAX_BRIGHTNESS = 0.8;
  var RISK_MIN_HZ = 3, RISK_MAX_HZ = 60;
  var armed = false, armedProfile = null, armedAt = 0;

  /* Legacy brightness curves: gamma_flicker holds 0.4, fades 0.4..0.5, off 0.5..1. */
  function patternLevel(pattern, phase, duty) {
    var tau = 2 * Math.PI;
    if (pattern === 'square_flash') return phase < duty ? 1 : 0;
    if (pattern === 'gamma_flicker') {
      if (phase < 0.4) return 1;
      if (phase < 0.5) return 1 - (phase - 0.4) * 10;
      return 0;
    }
    if (pattern === 'gradient_wave') return (Math.sin(phase * tau - Math.PI / 4) + 1) / 2;
    return (Math.sin(phase * tau) + 1) / 2;
  }

  function srgbLin(c) { var u = c / 255; return u <= 0.04045 ? u / 12.92 : Math.pow((u + 0.055) / 1.055, 2.4); }
  function linSrgb(v) { var u = Math.max(0, Math.min(1, v)); return Math.round((u <= 0.0031308 ? 12.92 * u : 1.055 * Math.pow(u, 1 / 2.4) - 0.055) * 255); }
  function safeRgb(rgb) {
    var r = srgbLin(rgb[0]), g = srgbLin(rgb[1]), b = srgbLin(rgb[2]), s = r + g + b;
    if (s <= 0 || r / s <= 0.72) return rgb;
    var y = 0.2126 * r + 0.7152 * g + 0.0722 * b, d0 = r - 0.72 * s;
    var t = y > 0 ? Math.min(1, d0 / (d0 + 1.16 * y)) : 1;
    return [linSrgb((1 - t) * r + t * y), linSrgb((1 - t) * g + t * y), linSrgb((1 - t) * b + t * y)];
  }
  function safeHz(hz) { var f = hz; while (f >= RISK_MIN_HZ) f *= 0.5; return f; }
  function spectrumRgb(phase) {
    var p = ((phase % 1) + 1) % 1, h = p * 6, i = Math.floor(h), f = h - i, q = 1 - f;
    var table = [[1, f, 0], [q, 1, 0], [0, 1, f], [0, q, 1], [f, 0, 1], [1, 0, q]];
    var c = table[i % 6];
    return safeRgb([Math.round(c[0] * 255), Math.round(c[1] * 255), Math.round(c[2] * 255)]);
  }

  function drawEntrainment(w, h) {
    if (!armed || !armedProfile) return;
    var profile = ENTRAINMENT[armedProfile];
    var seconds = Math.max(0, (Date.now() - armedAt) / 1000);
    var cycles = seconds * safeHz(profile.hz);
    var phase = cycles - Math.floor(cycles);
    var cap = Math.min(profile.brightness, ENTRAINMENT_MAX_BRIGHTNESS, 0.45);
    var raw = profile.scheme === 'spectrum'
      ? spectrumRgb(seconds / 12)
      : SCHEME_RGB[profile.scheme] || SCHEME_RGB.white;
    var rgb = safeRgb(raw);
    var level = patternLevel(profile.pattern, phase, profile.duty);
    var bw = w * 0.44, bh = h * 0.44, bx = (w - bw) * 0.5, by = (h - bh) * 0.5;
    ctx.fillStyle = 'rgba(' + rgb.join(',') + ',' + (cap * level).toFixed(3) + ')';
    if (profile.pattern === 'bilateral') {
      var leftFirst = Math.floor(cycles) % 2 === 0;
      ctx.fillRect(leftFirst ? bx : bx + bw * 0.5, by, bw * 0.5, bh);
      return;
    }
    ctx.fillRect(bx, by, bw, bh);
  }

  var SPIRAL_WIND = 14.0;
  var SPIRAL_ARMS = 4;

  function centred(x, y) {
    var aspect = canvas.width / canvas.height;
    var dx = (x - 0.5) * 2 * aspect, dy = (y - 0.5) * 2;
    return {dx: dx, dy: dy, r: Math.sqrt(dx * dx + dy * dy), th: Math.atan2(dy, dx)};
  }

  /* The band figures are round and the frame is not. Painted to the corners they
     lit half the picture, against the quarter the pattern rule allows, and the
     corners broke the symmetry that keeps the lit area still while the figure
     turns. Confined to their own disc both go away at once. The spirals also
     lose their centre: four arms meeting at a point make one stripe infinitely
     fine, and that stripe alone landed in the band that provokes. */
  var GATED_FIGURES = {chladni: 1, concentric: 1, tunnel: 1};
  var VIGNETTE_RADIUS = 1;
  var SPIRAL_CORE = 0.1;
  function ringMask(inner) {
    return function (x, y) {
      var r = centred(x, y).r;
      return r <= VIGNETTE_RADIUS && r >= inner;
    };
  }

  /* A hypnotic spiral is not a membrane mode. Carrying a Bessel amplitude gives
     the arms concentric nodal circles at every zero of J, which is correct for a
     drumhead and wrong for this: the arms end up cut into rings. The amplitude
     is therefore uniform, the winding is the whole pattern, and the figure runs
     to the corners instead of being clipped into a disc. */
  function spiralField(w, h, colours, hand) {
    var arms = SPIRAL_ARMS;
    function phase(x, y) {
      var c = centred(x, y);
      return arms * c.th + hand * SPIRAL_WIND * c.r;
    }
    drawField(w, h, colours,
      function (x, y) { return Math.cos(phase(x, y)); },
      function (x, y) { return hand * Math.sin(phase(x, y)); },
      'spiral:' + hand + ':' + arms + ':' + canvas.width, true, ringMask(SPIRAL_CORE));
  }

  function drawSpiralRight(w, h, colours) { spiralField(w, h, colours, 1); }
  function drawSpiralLeft(w, h, colours) { spiralField(w, h, colours, -1); }

  /* Two spirals inside one another, turning against each other. Using the same
     angular order for both would collapse the sum into a product — visible as
     pulsing sectors, not two arms — so the pair carries different orders and
     stays two distinct figures. */
  function drawDoubleSpiral(w, h, colours) {
    function parts(x, y) {
      var c = centred(x, y), wind = SPIRAL_WIND * c.r;
      return {p1: c.th + wind, p2: 2 * c.th - wind};
    }
    drawField(w, h, colours,
      function (x, y) { var s = parts(x, y); return (Math.cos(s.p1) + Math.cos(s.p2)) / 2; },
      function (x, y) { var s = parts(x, y); return (Math.sin(s.p1) - Math.sin(s.p2)) / 2; },
      'double:' + canvas.width, true, ringMask(SPIRAL_CORE));
  }

  /* A tunnel is the same band rendering with a logarithmic radial phase. Linear
     winding spaces the rings evenly, which reads flat; log(r) compresses them
     toward the centre, which is what perspective does, and advancing the phase
     sends them inward without end. Depth comes from a radial falloff rather
     than from any change in overall brightness. */
  function drawTunnel(w, h, colours) {
    var turns = 7.0;
    function phase(x, y) {
      var c = centred(x, y);
      return turns * Math.log(c.r + 0.045) * 2 * Math.PI;
    }
    function depth(x, y) {
      var c = centred(x, y);
      return Math.min(1, 0.25 + c.r * 0.9);
    }
    drawField(w, h, colours,
      function (x, y) { return Math.cos(phase(x, y)) * depth(x, y); },
      function (x, y) { return Math.sin(phase(x, y)) * depth(x, y); },
      'tunnel:' + canvas.width, true, ringMask(0));
  }

  /* The (0, n) family: the same membrane, driven where it answers with rings
     rather than sectors. */
  function drawConcentric(w, h, colours) {
    var saved = modes.m;
    modes.m = 0;
    drawMembrane(w, h, colours);
    modes.m = saved;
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

  var rafId = null, delayId = null, mediaUnavailable = false;
  function stopLoop() {
    running = false;
    if (rafId !== null) { window.cancelAnimationFrame(rafId); rafId = null; }
    if (delayId !== null) { window.clearTimeout(delayId); delayId = null; }
  }

  function start() {
    if (running || !dialog.open || !audioCtx || document.hidden || (mediaUnavailable && derived[mode])) return;
    running = true;
    rafId = window.requestAnimationFrame(draw);
  }

  function draw() {
    rafId = null;
    if (!running || !dialog.open || !audioCtx || document.hidden) {
      stopLoop();
      return;
    }
    var w = canvas.offsetWidth, h = canvas.offsetHeight;
    var colours = palette();
    ctx.clearRect(0, 0, w, h);
    left.getFloatTimeDomainData(timeL);
    right.getFloatTimeDomainData(timeR);
    if (mode === 'lissajous') drawLissajous(w, h, colours);
    else if (mode === 'oscilloscope') drawScope(w, h, colours);
    else if (mode === 'chladni') drawChladni(w, h, colours);
    else if (mode === 'faraday') drawFaraday(w, h, colours);
    else if (mode === 'membrane') drawMembrane(w, h, colours);
    else if (mode === 'concentric') drawConcentric(w, h, colours);
    else if (mode === 'spiral-right') drawSpiralRight(w, h, colours);
    else if (mode === 'spiral-left') drawSpiralLeft(w, h, colours);
    else if (mode === 'double-spiral') drawDoubleSpiral(w, h, colours);
    else if (mode === 'tunnel') drawTunnel(w, h, colours);
    else if (mode === 'entrainment') drawEntrainment(w, h);
    else drawSpectrum(w, h, colours);
    frame++;
    if (!running) return;
    if (!reduced || frame % 6 === 0) rafId = window.requestAnimationFrame(draw);
    else delayId = window.setTimeout(function () {
      delayId = null;
      if (running && dialog.open && audioCtx && !document.hidden) rafId = window.requestAnimationFrame(draw);
    }, 100);
  }

  function disarm() {
    armed = false;
    armedProfile = null;
    if (armPanel) armPanel.hidden = true;
    if (stopBtn) stopBtn.hidden = true;
  }

  function consented() { return !!consentBox && consentBox.checked; }

  function arm(profileName) {
    var profile = ENTRAINMENT[profileName];
    if (!profile || reduced || !consented()) return;
    armedProfile = profileName;
    armedAt = Date.now();
    armed = true;
    if (armPanel) armPanel.hidden = true;
    if (stopBtn) stopBtn.hidden = false;
    start();
  }

  // Each live message keeps its own review status when the player changes mode.
  function messageLanguage(el, state) {
    if (el.getAttribute('data-english-' + state)) {
      el.setAttribute('lang', 'en');
      el.setAttribute('translate', 'no');
    } else {
      el.removeAttribute('lang');
      el.removeAttribute('translate');
    }
  }
  function showArmPanel() {
    if (!armPanel) return;
    disarm();
    armPanel.hidden = false;
    if (armWarning) {
      messageLanguage(armWarning, reduced ? 'reduced' : 'warning');
      armWarning.textContent = reduced
        ? 'Your system asks for reduced motion, so the flashing views stay off.'
        : 'These views pulse a centred 44% by 44% aperture (under 20% of the canvas; '
          + 'under 10% of the full canvas per side in Bilateral). On uncalibrated browser displays, '
          + 'profiles above 3 Hz are octave-folded to 1.5\u20132.5 Hz. Pulsing light '
          + 'can still provoke discomfort or seizures in photosensitive people, '
          + 'including people who have never had one. Each button states its profile '
          + 'and effective preview rate. Nothing starts until you choose one.';
    }
    if (consentBox) consentBox.checked = false;
    setArmable();
  }

  function setArmable() {
    armBtns.forEach(function (button) {
      button.disabled = reduced || !consented();
    });
    if (consentBox) consentBox.disabled = reduced;
  }

  function setMode(next) {
    if (next !== 'entrainment') disarm();
    mode = next;
    modeBtns.forEach(function (button) {
      var on = button.getAttribute('data-preview-mode') === next;
      button.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    if (kindEl) {
      var kind = next === 'entrainment'
        ? 'Visual entrainment. Bounded sub-3 Hz aperture; starts only when you choose a profile.'
        : derived[next]
          ? (mediaUnavailable
              ? "L’estratto registrato non è disponibile sul server multimediale. La visualizzazione dell’audio è in pausa."
              : "Grafico ricavato dall’audio in riproduzione.")
          : "Figura calcolata delle vibrazioni di una piastra. Non deriva da una misurazione di questo audio e non segue la portante.";
      /* Disclose figures excluded from delivered video files. */
      if (GATED_FIGURES[next]) kind += " Questa vista è disponibile solo qui. Non è inclusa nel video consegnato.";
      messageLanguage(kindEl, next);
      kindEl.textContent = kind;
    }
    if (mediaUnavailable && derived[next]) {
      stopLoop();
      ctx.clearRect(0, 0, canvas.offsetWidth, canvas.offsetHeight);
    } else if (dialog.open && audioCtx) {
      start();
    }
    if (next === 'entrainment') showArmPanel();
  }

  function open(trigger) {
    opener = trigger;
    mediaUnavailable = false;
    stopLoop();
    audio.src = trigger.getAttribute('data-preview-src');
    if (titleEl) titleEl.textContent = trigger.getAttribute('data-preview-title') || "Anteprima";
    if (metaEl) metaEl.textContent = trigger.getAttribute('data-preview-meta') || '';
    modes = {
      m: parseInt(trigger.getAttribute('data-preview-m') || '3', 10),
      n: parseInt(trigger.getAttribute('data-preview-n') || '5', 10),
      frequency: parseFloat(trigger.getAttribute('data-preview-plate-hz') || '80'),
      beatHz: parseFloat(trigger.getAttribute('data-preview-beat-hz') || '10')
    };
    openedAt = Date.now();
    fieldKey = '';
    dialog.showModal();
    resize();
    setMode('lissajous');
    connect();
    if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
    var started = audio.play();
    if (started && started.catch) started.catch(function () { /* autoplay refused; the control remains */ });
    start();
  }

  audio.addEventListener('error', function () {
    if (!dialog.open || !audio.getAttribute('src')) return;
    mediaUnavailable = true;
    audio.pause();
    if (metaEl) metaEl.textContent = "Anteprima audio non disponibile. Impossibile raggiungere il server multimediale.";
    if (derived[mode]) {
      stopLoop();
      ctx.clearRect(0, 0, canvas.offsetWidth, canvas.offsetHeight);
      if (kindEl) kindEl.textContent = "L’estratto registrato non è disponibile sul server multimediale. La visualizzazione dell’audio è in pausa.";
    }
  });
  function close() {
    stopLoop();
    mediaUnavailable = false;
    disarm();
    if (fullscreenElement() && document.exitFullscreen) document.exitFullscreen();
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
  armBtns.forEach(function (button) {
    button.addEventListener('click', function () {
      arm(button.getAttribute('data-preview-profile'));
    });
  });
  if (stopBtn) {
    stopBtn.addEventListener('click', function () {
      disarm();
      showArmPanel();
    });
  }
  /* Fullscreen changes field size, so entering/leaving disarms entrainment. */
  function fullscreenElement() {
    return document.fullscreenElement || document.webkitFullscreenElement || null;
  }

  if (fullBtn && stage) {
    fullBtn.addEventListener('click', function () {
      if (fullscreenElement()) {
        if (document.exitFullscreen) document.exitFullscreen();
        return;
      }
      var request = stage.requestFullscreen || stage.webkitRequestFullscreen;
      if (request) request.call(stage);
    });
    document.addEventListener('fullscreenchange', function () {
      var on = !!fullscreenElement();
      fullBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
      fullBtn.setAttribute('aria-label', on ? "Esci dalla modalità a schermo intero" : "Schermo intero");
      if (armed) {
        disarm();
        if (mode === 'entrainment') showArmPanel();
      }
      fieldKey = '';
      resize();
      start();
    });
  }

  if (consentBox) consentBox.addEventListener('change', setArmable);
  dialog.querySelectorAll('[data-preview-scheme]').forEach(function (button) {
    button.addEventListener('click', function () {
      scheme = button.getAttribute('data-preview-scheme');
      dialog.querySelectorAll('[data-preview-scheme]').forEach(function (other) {
        other.setAttribute('aria-pressed',
          other.getAttribute('data-preview-scheme') === scheme ? 'true' : 'false');
      });
    });
  });
  closeBtn.addEventListener('click', close);
  dialog.addEventListener('cancel', function (event) { event.preventDefault(); close(); });
  window.addEventListener('resize', function () { if (dialog.open) resize(); });
  document.addEventListener('visibilitychange', function () {
    if (document.hidden || document.visibilityState !== 'visible') {
      stopLoop();
      return;
    }
    if (dialog.open) {
      resize();
      start();
    }
  });
})();

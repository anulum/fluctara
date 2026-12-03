// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — CSP-safe WAAPI heading effects (zero inline styles, reduced-motion aware)
(function () {
  'use strict';
  var d = document, POOL = 'FLUCTARA0123456789<>/=+~#', seed = 7;
  var mq = window.matchMedia ? matchMedia('(prefers-reduced-motion: reduce)') : null;
  var rnd = function () { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  var mk = function (t, c, a) {
    var e = d.createElement(t);
    if (c) { e.className = c; }
    if (a) { e.setAttribute('aria-hidden', 'true'); }
    return e;
  };
  var rm = function (n) { if (n && n.parentNode) { n.parentNode.removeChild(n); } };
  function reduced() {
    var b = d.getElementById('motion-toggle');
    return Boolean((mq && mq.matches) || d.documentElement.getAttribute('data-motion') === 'reduced'
      || (b && b.getAttribute('aria-pressed') === 'true'));
  }
  function linesOf(el) {
    var out = [''];
    Array.prototype.forEach.call(el.childNodes, function (n) {
      if (n.nodeType === 1 && n.tagName.toLowerCase() === 'br') { out.push(''); }
      else { out[out.length - 1] += n.textContent || ''; }
    });
    return out.map(function (s) { return s.replace(/\s+/g, ' ').trim(); }).filter(Boolean);
  }
  function prep(h) {
    if (h._fx) { return h._fx; }
    var lines = linesOf(h), sr = mk('span', 'sr-only'), vis = mk('span', 'fx-vis', 1), cs = [];
    h.textContent = '';
    sr.textContent = lines.join(' ');
    h.appendChild(sr);
    h.appendChild(vis);
    lines.forEach(function (ln, i) {
      if (i > 0) { vis.appendChild(mk('br')); }
      ln.split(/(\s+)/).forEach(function (p) {
        if (!p) { return; }
        if (/^\s+$/.test(p)) { vis.appendChild(d.createTextNode(' ')); return; }
        var w = mk('span', 'fx-word');
        Array.from(p).forEach(function (ch) {
          var s = mk('span', 'fx-ch');
          s.textContent = ch;
          w.appendChild(s);
          cs.push({ e: s, c: ch });
        });
        vis.appendChild(w);
      });
    });
    return (h._fx = { h: h, vis: vis, cs: cs, an: [], ex: [], raf: 0, cur: null });
  }
  function clr(F) {
    F.cs.forEach(function (c) {
      c.e.textContent = c.c;
      c.e.classList.remove('fx-hide', 'fx-dim');
    });
  }
  function stop(F) {
    F.an.forEach(function (a) { if (a && a.cancel) { a.cancel(); } }); F.an = [];
    if (F.cur) { F.cur.cancel(); F.cur = null; }
    if (F.raf) { cancelAnimationFrame(F.raf); F.raf = 0; }
    F.ex.forEach(rm); F.ex = [];
    F.h.classList.remove('fx-done');
    clr(F);
  }
  function done(F) { clr(F); F.h.classList.add('fx-done'); }
  function phase(F) {
    var r = mk('span', 'fx-r', 1); F.vis.appendChild(r); F.ex.push(r);
    if (!r.animate) { done(F); return; }
    var dur = 1250;
    F.cs.forEach(function (c) {
      var phi = rnd() * 6.2832, f = 1.6 + rnd() * 1.2, a0 = 0.36 + rnd() * 0.24, kf = [];
      for (var k = 0; k <= 16; k += 1) {
        var t = k / 16, ph = phi * (1 - t * t) + 6.2832 * f * t;
        kf.push({ offset: t, opacity: (0.24 + 0.76 * t).toFixed(3),
          transform: 'translateY(' + (a0 * (1 - t) * (1 - t) * Math.sin(ph)).toFixed(3) + 'em)',
          filter: 'blur(' + (2.4 * (1 - t)).toFixed(2) + 'px)' });
      }
      F.an.push(c.e.animate(kf, { duration: dur, easing: 'linear', fill: 'both' }));
    });
    var b = r.animate(
      [{ transform: 'scaleX(0)', opacity: 0.5 }, { transform: 'scaleX(1)', opacity: 1 }],
      { duration: dur, easing: 'cubic-bezier(0.55,0,0.2,1)', fill: 'both' }
    );
    F.an.push(b); b.finished.then(function () { done(F); }, function () {});
  }
  function decode(F) {
    if (!F.cs.length || !F.vis.animate) { done(F); return; }
    var locks = F.cs.map(function (c) {
      var w = c.e.getBoundingClientRect().width.toFixed(2) + 'px';
      var a = c.e.animate([{ width: w }, { width: w }], { duration: 1, fill: 'both' });
      a.pause(); return a;
    });
    F.an = F.an.concat(locks);
    var cur = mk('span', 'fx-cur-abs', 1), n = F.cs.length, t0 = performance.now();
    var box = F.h.getBoundingClientRect();
    F.h.appendChild(cur); F.ex.push(cur);
    function step(now) {
      if (reduced()) { stop(F); done(F); return; }
      var k = Math.floor((now - t0) / 28);
      for (var i = 0; i < n; i += 1) {
        var c = F.cs[i];
        if (i < k) { c.e.textContent = c.c; c.e.classList.remove('fx-dim', 'fx-hide'); }
        else if (i < k + 9) {
          c.e.textContent = POOL[Math.floor(rnd() * POOL.length)];
          c.e.classList.add('fx-dim'); c.e.classList.remove('fx-hide');
        } else { c.e.classList.add('fx-hide'); }
      }
      var at = F.cs[Math.min(n - 1, Math.max(0, k))].e.getBoundingClientRect();
      if (F.cur) { F.cur.cancel(); }
      var xy = (at.left - box.left).toFixed(1) + 'px,' + (at.top - box.top).toFixed(1) + 'px';
      F.cur = cur.animate([{ transform: 'translate(' + xy + ')',
        height: Math.max(12, at.height).toFixed(1) + 'px' }], { duration: 1, fill: 'forwards' });
      if (k <= n) { F.raf = requestAnimationFrame(step); return; }
      locks.forEach(function (a) { a.cancel(); });
      var fd = cur.animate([{ opacity: 1 }, { opacity: 0 }, { opacity: 1 }, { opacity: 0 }],
        { duration: 700, fill: 'forwards' });
      F.an.push(fd);
      fd.finished.then(function () {
        if (F.cur) { F.cur.cancel(); F.cur = null; }
        rm(cur); done(F);
      }, function () {});
    }
    F.raf = requestAnimationFrame(step);
  }
  function sweep(F) {
    if (!F.cs.length || !F.vis.animate) { done(F); return; }
    var bm = mk('span', 'fx-beam', 1), box = F.h.getBoundingClientRect(), dur = 1250;
    var w = Math.max(1, box.width), last = null;
    F.h.appendChild(bm); F.ex.push(bm);
    F.an.push(bm.animate([
      { transform: 'translateX(0px)', opacity: 0 },
      { opacity: 1, offset: 0.08 },
      { opacity: 1, offset: 0.9 },
      { transform: 'translateX(' + w.toFixed(0) + 'px)', opacity: 0 },
    ], { duration: dur, easing: 'linear', fill: 'both' }));
    F.cs.forEach(function (c) {
      var r = c.e.getBoundingClientRect();
      var dl = Math.max(0, (r.left + r.width / 2 - box.left) / w) * dur * 0.92;
      last = c.e.animate([{ opacity: 0.16, transform: 'translateY(0)', filter: 'none' },
        { opacity: 1, transform: 'translateY(-0.14em)',
          filter: 'drop-shadow(0 0 8px var(--accent-cyan))', offset: 0.35 },
        { opacity: 1, transform: 'translateY(0)', filter: 'none' }],
        { duration: 500, delay: dl, easing: 'ease-out', fill: 'both' });
      F.an.push(last);
    });
    (last ? last.finished : Promise.resolve()).then(
      function () { rm(bm); done(F); },
      function () {}
    );
  }
  var FX = { phase: phase, decode: decode, sweep: sweep };
  function run(h) {
    var F = prep(h); stop(F);
    if (reduced()) { done(F); return; }
    (FX[h.getAttribute('data-fx')] || phase)(F);
  }
  var heads = Array.prototype.slice.call(d.querySelectorAll('.fx'));
  if (!heads.length) { return; }
  heads.forEach(prep);
  var seen = typeof WeakSet === 'function' ? new WeakSet() : null;
  var io = 'IntersectionObserver' in window ? new IntersectionObserver(function (es) {
    es.forEach(function (e) {
      if (e.isIntersecting && (!seen || !seen.has(e.target))) {
        if (seen) { seen.add(e.target); }
        io.unobserve(e.target); run(e.target);
      }
    });
  }, { threshold: 0.25 }) : null;
  function settle() {
    if (!reduced()) { return; }
    heads.forEach(function (h) { var F = prep(h); stop(F); done(F); });
  }
  function start() {
    if (reduced()) { settle(); return; }
    var vh = window.innerHeight || 900;
    heads.forEach(function (h) {
      var r = h.getBoundingClientRect();
      if (r.bottom > 0 && r.top < vh) {
        if (seen) { seen.add(h); }
        run(h);
      } else if (io) {
        io.observe(h);
      } else {
        run(h);
      }
    });
  }
  if (mq && mq.addEventListener) { mq.addEventListener('change', settle); }
  if (typeof MutationObserver === 'function') {
    new MutationObserver(settle).observe(d.documentElement,
      { attributes: true, attributeFilter: ['data-motion'] });
  }
  (d.fonts && d.fonts.ready ? d.fonts.ready : Promise.resolve()).then(start);
})();

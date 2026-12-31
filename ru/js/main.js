// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Site Interactions
(function () {
  'use strict';

  var reducedMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');

  try {
    var savedTheme = localStorage.getItem('fluctara-theme');
    if (savedTheme === 'light' || savedTheme === 'dark') {
      document.documentElement.setAttribute('data-theme', savedTheme);
    }
  } catch (e) { /* private mode */ }

  function isLightTheme() {
    return document.documentElement.getAttribute('data-theme') === 'light';
  }
  var themeBtn = document.querySelector('.theme-toggle');
  if (themeBtn) {
    var syncThemeLabel = function () {
      themeBtn.setAttribute('aria-label', isLightTheme() ? "Переключиться на тёмную тему" : "Переключиться на светлую тему");
    };
    syncThemeLabel();
    themeBtn.addEventListener('click', function () {
      var next = isLightTheme() ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', next);
      try { localStorage.setItem('fluctara-theme', next); } catch (e) { /* private mode */ }
      syncThemeLabel();
    });
  }

  var nav = document.querySelector('.nav');
  var hero = document.getElementById('welcome') || document.getElementById('hero');
  if (nav && hero) {
    new IntersectionObserver(function (entries) {
      nav.classList.toggle('nav-scrolled', !entries[0].isIntersecting);
    }, { threshold: 0.05 }).observe(hero);
  }

  var navLinks = document.querySelectorAll('.nav-links a[href^="#"]');
  var sections = document.querySelectorAll('section[id]');
  if (sections.length) {
    var sectionObs = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) {
          navLinks.forEach(function (l) {
            l.classList.toggle('active', l.getAttribute('href') === '#' + e.target.id);
          });
        }
      });
    }, { rootMargin: '-40% 0px -55% 0px' });
    sections.forEach(function (s) { sectionObs.observe(s); });
  }

  var hamburger = document.querySelector('.hamburger');
  var navMenu = document.querySelector('.nav-links');
  if (hamburger && navMenu) {
    var mobileNavigation = window.matchMedia('(max-width: 768px)');
    var syncNavigation = function (isOpen) {
      hamburger.classList.toggle('open', isOpen);
      navMenu.classList.toggle('open', isOpen);
      hamburger.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
      hamburger.setAttribute('aria-label', isOpen ? "Закрыть меню навигации" : "Открыть меню навигации");
      navMenu.inert = mobileNavigation.matches && !isOpen;
    };
    hamburger.addEventListener('click', function () {
      syncNavigation(!hamburger.classList.contains('open'));
    });
    navMenu.querySelectorAll('a').forEach(function (a) {
      a.addEventListener('click', function () {
        syncNavigation(false);
      });
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && hamburger.classList.contains('open')) {
        syncNavigation(false);
        hamburger.focus();
      } else if (event.key === 'Tab' && hamburger.classList.contains('open')) {
        var focusable = [hamburger].concat(Array.from(navMenu.querySelectorAll('a, button')));
        var first = focusable[0];
        var last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });
    mobileNavigation.addEventListener('change', function () {
      syncNavigation(false);
    });
    syncNavigation(false);
  }

  /* Fade-in on scroll */
  if (!reducedMotionQuery.matches && 'IntersectionObserver' in window) {
    var fadeEls = document.querySelectorAll('.fade-in');
    if (fadeEls.length) {
      document.documentElement.classList.add('js-motion');
      var fadeObs = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          if (e.isIntersecting) {
            e.target.classList.add('visible');
            fadeObs.unobserve(e.target);
          }
        });
      }, { threshold: 0.12 });
      fadeEls.forEach(function (el) { fadeObs.observe(el); });
    }
  }

  /* Smooth scroll with nav offset */
  document.querySelectorAll('a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (e) {
      var target = document.querySelector(this.getAttribute('href'));
      if (target) {
        e.preventDefault();
        var navHeight = nav ? nav.offsetHeight : 0;
        var top = target.getBoundingClientRect().top + window.scrollY - navHeight;
        window.scrollTo({ top: top, behavior: reducedMotionQuery.matches ? 'auto' : 'smooth' });
        if (this.classList.contains('skip-link')) {
          target.setAttribute('tabindex', '-1');
          target.focus({ preventScroll: true });
        }
      }
    });
  });

  /* Debounced resize helper */
  var resizeTimer;
  var resizeCallbacks = [];
  window.addEventListener('resize', function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      resizeCallbacks.forEach(function (fn) { fn(); });
    }, 100);
  });

  /* Visibility-aware rAF helper */
  function animateCanvas(element, paint) {
    var frame = null;
    var visible = !('IntersectionObserver' in window);
    var lastPaint = null;
    var elapsed = 0;

    function tick(now) {
      if (lastPaint === null || now - lastPaint >= 1000 / 24) {
        if (lastPaint !== null) elapsed += now - lastPaint;
        paint(elapsed * 0.06);
        lastPaint = now;
      }
      frame = requestAnimationFrame(tick);
    }

    function sync() {
      if (visible && !document.hidden && !reducedMotionQuery.matches) {
        if (frame === null) frame = requestAnimationFrame(tick);
      } else if (frame !== null) {
        cancelAnimationFrame(frame);
        frame = null;
        lastPaint = null;
      }
    }

    if ('IntersectionObserver' in window) {
      new IntersectionObserver(function (entries) {
        visible = entries[entries.length - 1].isIntersecting;
        sync();
      }).observe(element);
    }
    document.addEventListener('visibilitychange', sync);
    reducedMotionQuery.addEventListener('change', sync);
    sync();
  }

  /* Hero canvas waveform */
  var canvas = document.getElementById('hero-canvas')
    || document.getElementById('site-canvas');
  if (canvas) {
    var ctx = canvas.getContext('2d');
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    var waves = [
      { freq: 0.008, amp: 0.25, speed: 0.015, alpha: 0.5 },
      { freq: 0.012, amp: 0.18, speed: -0.02, alpha: 0.35 },
      { freq: 0.006, amp: 0.3, speed: 0.01, alpha: 0.25 },
      { freq: 0.015, amp: 0.12, speed: -0.025, alpha: 0.2 }
    ];

    function resize() {
      canvas.width = canvas.offsetWidth * dpr;
      canvas.height = canvas.offsetHeight * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resizeCallbacks.push(resize);
    resize();

    function draw(t) {
      var w = canvas.offsetWidth, h = canvas.offsetHeight;
      ctx.clearRect(0, 0, w, h);
      var waveBase = isLightTheme() ? 'rgba(2, 116, 182, ' : 'rgba(0, 212, 255, ';
      waves.forEach(function (wave) {
        ctx.beginPath();
        ctx.strokeStyle = waveBase + wave.alpha + ')';
        ctx.lineWidth = 1.5;
        for (var x = 0; x <= w; x += 2) {
          var y = h / 2 + Math.sin(x * wave.freq + t * wave.speed) * h * wave.amp;
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.stroke();
      });
    }
    animateCanvas(canvas, draw);
  }

  /* Live Demo: coherence slider + WebAudio */
  var demoCanvas = document.getElementById('demo-canvas');
  var slider = document.getElementById('coherence-slider');
  var valDisplay = document.getElementById('coherence-val');
  var rDisplay = document.getElementById('r-display');
  var freqDisplay = document.getElementById('freq-display');
  var sepDisplay = document.getElementById('sep-display');
  var audioBtn = document.getElementById('demo-audio-btn');

  if (demoCanvas && slider) {
    var dCtx = demoCanvas.getContext('2d');
    var dDpr = window.devicePixelRatio || 1;
    var coherence = 0.15;
    var audioCtx = null, oscL = null, oscR = null, gainNode = null, playing = false;
    var baseFreqs = [0.007, 0.011, 0.009, 0.013];
    var basePhases = [0, 1.8, 3.6, 5.2];

    function demoResize() {
      demoCanvas.width = demoCanvas.offsetWidth * dDpr;
      demoCanvas.height = demoCanvas.offsetHeight * dDpr;
      dCtx.setTransform(dDpr, 0, 0, dDpr, 0, 0);
    }
    resizeCallbacks.push(demoResize);
    demoResize();

    function regimeLabel(c) {
      return c > 0.7 ? "Высокий" : c > 0.4 ? "Умеренный" : "Низкий";
    }

    slider.addEventListener('input', function () {
      coherence = parseFloat(this.value);
      var beatHz = (1 - coherence) * 12 + 2;
      var label = regimeLabel(coherence);
      valDisplay.textContent = coherence.toFixed(2);
      rDisplay.textContent = coherence.toFixed(2);
      freqDisplay.textContent = beatHz.toFixed(1) + ' Hz';
      sepDisplay.textContent = label;
      slider.setAttribute('aria-valuetext', "Когерентность в примере {value}, {level}".replace("{value}", coherence.toFixed(2)).replace("{level}", label.toLowerCase()));
      if (oscL && oscR) {
        var base = 200;
        oscL.frequency.setTargetAtTime(base, audioCtx.currentTime, 0.05);
        oscR.frequency.setTargetAtTime(base + beatHz, audioCtx.currentTime, 0.05);
      }
    });

    if (audioBtn) {
      var activeG = null, retiring = [];
      var killG = function (g) {
        if (!g || g.done) return;
        g.done = true;
        if (g.tid !== null) { clearTimeout(g.tid); g.tid = null; }
        try { if (g.oL) g.oL.stop(); } catch (e) {}
        try { if (g.oR) g.oR.stop(); } catch (e) {}
        try { if (g.c && g.c.state !== 'closed') g.c.close(); } catch (e) {}
        var idx = retiring.indexOf(g);
        if (idx !== -1) retiring.splice(idx, 1);
      };
      var stopAudio = function (imm) {
        var g = activeG;
        playing = false; oscL = oscR = audioCtx = gainNode = activeG = null;
        audioBtn.textContent = "▶ Включить аудиопример";
        audioBtn.setAttribute('aria-pressed', 'false');
        if (!g) return;
        if (imm) { killG(g); return; }
        retiring.push(g);
        if (g.g && g.c) {
          var t = g.c.currentTime, gn = g.g.gain;
          if (gn.cancelScheduledValues) gn.cancelScheduledValues(t);
          if (gn.linearRampToValueAtTime) { gn.setValueAtTime(Math.max(gn.value, 1e-4), t); gn.linearRampToValueAtTime(0, t + 0.15); }
          else gn.setTargetAtTime(0, t, 0.05);
        }
        g.tid = setTimeout(function () { killG(g); }, 180);
      };
      audioBtn.addEventListener('click', function () {
        if (playing) { stopAudio(false); return; }
        var Ctor = window.AudioContext || window.webkitAudioContext;
        if (!Ctor) return;
        audioCtx = new Ctor();
        if (audioCtx.state === 'suspended') audioCtx.resume();
        var merger = audioCtx.createChannelMerger(2);
        gainNode = audioCtx.createGain();
        var t = audioCtx.currentTime, gn = gainNode.gain;
        if (gn.linearRampToValueAtTime) { gn.setValueAtTime(1e-4, t); gn.linearRampToValueAtTime(0.12, t + 0.02); }
        else gn.value = 0.12;
        var beatHz = (1 - coherence) * 12 + 2;
        oscL = audioCtx.createOscillator(); oscR = audioCtx.createOscillator();
        oscL.frequency.value = 200; oscR.frequency.value = 200 + beatHz;
        oscL.type = 'sine'; oscR.type = 'sine';
        oscL.connect(merger, 0, 0); oscR.connect(merger, 0, 1);
        merger.connect(gainNode).connect(audioCtx.destination);
        oscL.start(); oscR.start();
        activeG = { c: audioCtx, g: gainNode, oL: oscL, oR: oscR, tid: null, done: false };
        playing = true;
        audioBtn.textContent = "■ Остановить аудиопример";
        audioBtn.setAttribute('aria-pressed', 'true');
      });
      window.addEventListener('pagehide', function () { stopAudio(true); retiring.slice().forEach(killG); });
    }

    function drawDemo(dT) {
      var w = demoCanvas.offsetWidth, h = demoCanvas.offsetHeight;
      dCtx.clearRect(0, 0, w, h);
      var colors = isLightTheme()
        ? ['rgba(0,108,123,', 'rgba(86,125,131,', 'rgba(143,75,0,', 'rgba(63,106,22,']
        : ['rgba(84,220,238,', 'rgba(120,174,182,', 'rgba(255,189,114,', 'rgba(189,232,112,'];
      for (var i = 0; i < 4; i++) {
        var drift = basePhases[i] * (1 - coherence);
        var freq = baseFreqs[0] + (baseFreqs[i] - baseFreqs[0]) * (1 - coherence);
        dCtx.beginPath();
        dCtx.strokeStyle = colors[i] + (0.25 + coherence * 0.35) + ')';
        dCtx.lineWidth = 1.5 + coherence;
        for (var x = 0; x <= w; x += 2) {
          var y = h / 2 + Math.sin(x * freq + dT * 0.02 + drift) * h * (0.15 + coherence * 0.15);
          x === 0 ? dCtx.moveTo(x, y) : dCtx.lineTo(x, y);
        }
        dCtx.stroke();
      }
      if (coherence > 0.8) {
        dCtx.fillStyle = (isLightTheme() ? 'rgba(2, 116, 182, ' : 'rgba(0, 212, 255, ') + ((coherence - 0.8) * 0.15) + ')';
        dCtx.fillRect(0, 0, w, h);
      }
    }
    animateCanvas(demoCanvas, drawDemo);
  }

  /* Scroll progress bar */
  var progress = document.querySelector('.scroll-progress');
  if (progress) {
    window.addEventListener('scroll', function () {
      var h = document.documentElement.scrollHeight - window.innerHeight;
      progress.style.width = (h > 0 ? (window.scrollY / h) * 100 : 0) + '%';
    }, { passive: true });
  }

  /* Copy-to-clipboard */
  document.querySelectorAll('.copy-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var block = btn.closest('.code-example, .cli-block, .code-block');
      var code = block.querySelector('pre, .cli-prompt');
      if (!code) return;
      navigator.clipboard.writeText(code.textContent).then(function () {
        btn.textContent = "Скопировано";
        btn.classList.add('copied');
        setTimeout(function () { btn.textContent = "Копировать"; btn.classList.remove('copied'); }, 1500);
      }).catch(function () {
        btn.textContent = "Ошибка";
        setTimeout(function () { btn.textContent = "Копировать"; }, 1500);
      });
    });
  });

  /* Protocol band filter */
  var bandBtns = document.querySelectorAll('.band-filter');
  var protocolCards = document.querySelectorAll('.protocol-card');
  if (bandBtns.length && protocolCards.length) {
    bandBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        bandBtns.forEach(function (b) {
          b.classList.remove('active');
          b.setAttribute('aria-pressed', 'false');
        });
        btn.classList.add('active');
        btn.setAttribute('aria-pressed', 'true');
        var band = btn.getAttribute('data-band');
        protocolCards.forEach(function (card) {
          card.classList.toggle('filtered-out', band !== 'all' && card.getAttribute('data-band') !== band);
        });
      });
    });
  }

  /* Table scroll hint */
  document.querySelectorAll('.table-scroll-wrap').forEach(function (wrap) {
    var inner = wrap.querySelector('.table-scroll-inner') || wrap.children[0] || wrap;
    inner.addEventListener('scroll', function () {
      wrap.classList.toggle('scrolled-end', inner.scrollLeft + inner.clientWidth >= inner.scrollWidth - 2);
    });
  });

  /* Public Evidence Lens filter */
  var evidenceButtons = document.querySelectorAll('[data-evidence-filter]');
  var evidenceCards = document.querySelectorAll('[data-evidence-card]');
  var evidenceStatus = document.getElementById('evidence-filter-status');
  if (evidenceButtons.length && evidenceCards.length && evidenceStatus) {
    evidenceButtons.forEach(function (button) {
      button.addEventListener('click', function () {
        var filter = button.getAttribute('data-evidence-filter');
        var visible = 0;
        evidenceButtons.forEach(function (candidate) {
          var selected = candidate === button;
          candidate.classList.toggle('active', selected);
          candidate.setAttribute('aria-pressed', selected ? 'true' : 'false');
        });
        evidenceCards.forEach(function (card) {
          var show = filter === 'all' || card.getAttribute('data-evidence-group') === filter;
          card.hidden = !show;
          if (show) visible += 1;
        });
        evidenceStatus.textContent = "Показано записей: {visible} из {total}".replace("{visible}", visible).replace("{total}", evidenceCards.length);
      });
    });
  }

  /* FAQ accordion */
  document.querySelectorAll('.faq-q').forEach(function (q) {
    q.addEventListener('click', function () {
      var item = q.closest('.faq-item');
      var answer = item.querySelector('.faq-a');
      var isOpen = q.getAttribute('aria-expanded') === 'true';
      q.setAttribute('aria-expanded', !isOpen);
      answer.hidden = isOpen;
    });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        q.click();
      }
    });
  });

  /* Back to top */
  var topBtn = document.getElementById('back-to-top');
  if (topBtn) {
    window.addEventListener('scroll', function () {
      topBtn.classList.toggle('visible', window.scrollY > window.innerHeight);
    }, { passive: true });
    topBtn.addEventListener('click', function () {
      window.scrollTo({ top: 0, behavior: reducedMotionQuery.matches ? 'auto' : 'smooth' });
    });
  }

  /* Consent-safe conversion seam
     Emits an ephemeral first-party browser event only. No data is persisted,
     transmitted, fingerprinted, or sent to an analytics provider. */
  document.querySelectorAll('[data-conversion]').forEach(function (element) {
    element.addEventListener('click', function () {
      document.dispatchEvent(new CustomEvent('fluctara:conversion', {
        detail: {
          version: 1,
          action: element.getAttribute('data-conversion'),
          page: window.location.pathname,
          surface: 'public-site',
          measurementState: 'disabled'
        }
      }));
    });
  });

  /* Legacy anchor forwarding
     The long-form sections used to live on the root page and were linked as
     fragments. They now have their own URLs. The anchors remain in the markup
     so a no-JS visitor still lands somewhere sensible; this sends everyone
     else to the page the content actually moved to. */
  var legacyRoutes = {
    application: '/sessions/',
    overview: '/sessions/',
    vision: '/sessions/',
    usecases: '/sessions/',
    biometrics: '/sessions/',
    'how-it-works': '/technology/',
    architecture: '/technology/',
    technology: '/technology/',
    'audio-engine': '/technology/',
    protocols: '/technology/',
    api: '/developers/',
    cli: '/developers/',
    devices: '/developers/',
    examples: '/developers/',
    glossary: '/technology/',
    comparison: '/technology/',
    benchmarks: '/reliability/',
    'signal-showcase': '/visual/',
    'evidence-and-safety': '/evidence-architecture/',
    science: '/evidence-architecture/',
    research: '/evidence-architecture/',
    'research-and-experimental': '/evidence-architecture/',
    safety: '/safety/',
    faq: '/faq/',
    team: '/about/',
    citation: '/about/',
    license: '/about/',
    roadmap: '/about/',
    access: '/programmes/',
    'programmes-and-app': '/programmes/'
  };

  if (window.location.pathname === '/' && window.location.hash.length > 1) {
    var moved = legacyRoutes[decodeURIComponent(window.location.hash.slice(1))];
    if (moved) {
      window.location.replace(moved);
    }
  }
})();

/* Fluctara — Site Interactions */
(function () {
  'use strict';

  var reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ── Nav scroll state ── */
  var nav = document.querySelector('.nav');
  var hero = document.getElementById('hero');
  if (nav && hero) {
    new IntersectionObserver(function (entries) {
      nav.classList.toggle('nav-scrolled', !entries[0].isIntersecting);
    }, { threshold: 0.05 }).observe(hero);
  }

  /* ── Active section highlighting ── */
  var navLinks = document.querySelectorAll('.nav-links a[href^="#"]');
  var sections = document.querySelectorAll('section[id]');
  if (sections.length) {
    new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) {
          navLinks.forEach(function (l) {
            l.classList.toggle('active', l.getAttribute('href') === '#' + e.target.id);
          });
        }
      });
    }, { rootMargin: '-40% 0px -55% 0px' }).observe(sections[0]);
    sections.forEach(function (s) {
      new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          if (e.isIntersecting) {
            navLinks.forEach(function (l) {
              l.classList.toggle('active', l.getAttribute('href') === '#' + e.target.id);
            });
          }
        });
      }, { rootMargin: '-40% 0px -55% 0px' }).observe(s);
    });
  }

  /* ── Hamburger ── */
  var hamburger = document.querySelector('.hamburger');
  var navMenu = document.querySelector('.nav-links');
  if (hamburger && navMenu) {
    hamburger.addEventListener('click', function () {
      hamburger.classList.toggle('open');
      navMenu.classList.toggle('open');
    });
    navMenu.querySelectorAll('a').forEach(function (a) {
      a.addEventListener('click', function () {
        hamburger.classList.remove('open');
        navMenu.classList.remove('open');
      });
    });
  }

  /* ── Fade-in on scroll ── */
  if (!reducedMotion) {
    var fadeEls = document.querySelectorAll('.fade-in');
    if (fadeEls.length) {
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

  /* ── Smooth scroll offset ── */
  document.querySelectorAll('a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (e) {
      var target = document.querySelector(this.getAttribute('href'));
      if (target) {
        e.preventDefault();
        target.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'start' });
      }
    });
  });

  /* ── Hero canvas waveform ── */
  var canvas = document.getElementById('hero-canvas');
  if (canvas && !reducedMotion) {
    var ctx = canvas.getContext('2d');
    var dpr = window.devicePixelRatio || 1;
    var waves = [
      { freq: 0.008, amp: 0.25, speed: 0.015, alpha: 0.5 },
      { freq: 0.012, amp: 0.18, speed: -0.02, alpha: 0.35 },
      { freq: 0.006, amp: 0.3, speed: 0.01, alpha: 0.25 },
      { freq: 0.015, amp: 0.12, speed: -0.025, alpha: 0.2 }
    ];
    var t = 0;

    function resize() {
      canvas.width = canvas.offsetWidth * dpr;
      canvas.height = canvas.offsetHeight * dpr;
      ctx.scale(dpr, dpr);
    }
    window.addEventListener('resize', resize);
    resize();

    function draw() {
      var w = canvas.offsetWidth, h = canvas.offsetHeight;
      ctx.clearRect(0, 0, w, h);
      waves.forEach(function (wave) {
        ctx.beginPath();
        ctx.strokeStyle = 'rgba(0, 212, 255, ' + wave.alpha + ')';
        ctx.lineWidth = 1.5;
        for (var x = 0; x <= w; x += 2) {
          var y = h / 2 + Math.sin(x * wave.freq + t * wave.speed) * h * wave.amp;
          x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.stroke();
      });
      t++;
      requestAnimationFrame(draw);
    }
    draw();
  }
  /* ── Live Demo: coherence slider + WebAudio ── */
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
    var dT = 0;
    var baseFreqs = [0.007, 0.011, 0.009, 0.013];
    var basePhases = [0, 1.8, 3.6, 5.2];

    function demoResize() {
      demoCanvas.width = demoCanvas.offsetWidth * dDpr;
      demoCanvas.height = demoCanvas.offsetHeight * dDpr;
      dCtx.scale(dDpr, dDpr);
    }
    window.addEventListener('resize', demoResize);
    demoResize();

    slider.addEventListener('input', function () {
      coherence = parseFloat(this.value);
      var beatHz = (1 - coherence) * 12 + 2;
      valDisplay.textContent = coherence.toFixed(2);
      rDisplay.textContent = coherence.toFixed(2);
      freqDisplay.textContent = beatHz.toFixed(1) + ' Hz';
      sepDisplay.textContent = (coherence > 0.95 ? 'Theurgic' : coherence > 0.7 ? 'High' : coherence > 0.4 ? 'Moderate' : 'Low');
      if (oscL && oscR) {
        var base = 200;
        oscL.frequency.setTargetAtTime(base, audioCtx.currentTime, 0.05);
        oscR.frequency.setTargetAtTime(base + beatHz, audioCtx.currentTime, 0.05);
      }
    });

    if (audioBtn) {
      audioBtn.addEventListener('click', function () {
        if (playing) {
          gainNode.gain.setTargetAtTime(0, audioCtx.currentTime, 0.1);
          setTimeout(function () { oscL.stop(); oscR.stop(); audioCtx.close(); }, 200);
          playing = false; oscL = null; oscR = null; audioCtx = null;
          audioBtn.textContent = '\u25B6 Enable Audio';
          return;
        }
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        var merger = audioCtx.createChannelMerger(2);
        gainNode = audioCtx.createGain();
        gainNode.gain.value = 0.12;
        var beatHz = (1 - coherence) * 12 + 2;
        oscL = audioCtx.createOscillator();
        oscR = audioCtx.createOscillator();
        oscL.frequency.value = 200;
        oscR.frequency.value = 200 + beatHz;
        oscL.type = 'sine';
        oscR.type = 'sine';
        oscL.connect(merger, 0, 0);
        oscR.connect(merger, 0, 1);
        merger.connect(gainNode).connect(audioCtx.destination);
        oscL.start(); oscR.start();
        playing = true;
        audioBtn.textContent = '\u25A0 Stop Audio';
      });
    }

    function drawDemo() {
      var w = demoCanvas.offsetWidth, h = demoCanvas.offsetHeight;
      dCtx.clearRect(0, 0, w, h);
      var colors = ['rgba(0,212,255,', 'rgba(124,58,237,', 'rgba(0,180,220,', 'rgba(160,80,255,'];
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
        dCtx.fillStyle = 'rgba(0, 212, 255, ' + ((coherence - 0.8) * 0.15) + ')';
        dCtx.fillRect(0, 0, w, h);
      }
      dT++;
      requestAnimationFrame(drawDemo);
    }
    if (!reducedMotion) drawDemo();
  }

  /* ── Scroll progress bar ── */
  var progress = document.querySelector('.scroll-progress');
  if (progress) {
    window.addEventListener('scroll', function () {
      var h = document.documentElement.scrollHeight - window.innerHeight;
      progress.style.width = (h > 0 ? (window.scrollY / h) * 100 : 0) + '%';
    }, { passive: true });
  }

  /* ── Copy-to-clipboard ── */
  document.querySelectorAll('.copy-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var block = btn.closest('.code-example, .cli-block, .code-block');
      var code = block.querySelector('pre, .cli-prompt');
      if (!code) return;
      navigator.clipboard.writeText(code.textContent).then(function () {
        btn.textContent = 'Copied';
        btn.classList.add('copied');
        setTimeout(function () { btn.textContent = 'Copy'; btn.classList.remove('copied'); }, 1500);
      });
    });
  });

  /* ── Protocol band filter ── */
  var bandBtns = document.querySelectorAll('.band-filter');
  var protocolCards = document.querySelectorAll('.protocol-card');
  if (bandBtns.length && protocolCards.length) {
    bandBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        bandBtns.forEach(function (b) { b.classList.remove('active'); });
        btn.classList.add('active');
        var band = btn.getAttribute('data-band');
        protocolCards.forEach(function (card) {
          card.classList.toggle('filtered-out', band !== 'all' && card.getAttribute('data-band') !== band);
        });
      });
    });
  }

  /* ── Table scroll hint ── */
  document.querySelectorAll('.table-scroll-wrap').forEach(function (wrap) {
    var inner = wrap.querySelector('[style*="overflow"]') || wrap;
    inner.addEventListener('scroll', function () {
      wrap.classList.toggle('scrolled-end', inner.scrollLeft + inner.clientWidth >= inner.scrollWidth - 2);
    });
  });
})();

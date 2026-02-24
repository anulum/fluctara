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
})();

// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Interactive anatomical sensory body map controller (strict CSP, zero network calls)
(function () {
  'use strict';

  var snapshot = window.FLUCTARA_BODY_MAP;
  var markersLayer = document.getElementById('markers-layer');
  var loopLayer = document.getElementById('loop-layer');
  if (!snapshot || !markersLayer || !loopLayer) {
    return;
  }

  var loopListEl = document.getElementById('loop-list');
  var loopStepperEl = document.getElementById('loop-stepper');
  var clearLoopBtn = document.getElementById('clear-loop-btn');
  var stepperTextEl = document.getElementById('stepper-text');
  var stepperGateEl = document.getElementById('stepper-gate');
  var loopPlayBtn = document.getElementById('loop-play-btn');
  var tbodyEl = document.getElementById('inventory-tbody');
  var visibleCountEl = document.getElementById('visible-count');
  var waveCanvas = document.getElementById('wave-canvas');
  var motionBtn = document.getElementById('motion-toggle');

  var motionMedia = window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)')
    : null;

  var state = {
    surface: 'site',
    scenario: 'rsa_active',
    view: 'front',
    figureId: 'neutral',
    scaleX: 1.0,
    showInternal: true,
    dirFilter: 'all',
    statusFilter: 'all',
    selectedId: 'chest-ecg',
    activeLoopId: null,
    loopStep: 0,
    autoStepTimer: null,
    reducedMotion: Boolean(motionMedia && motionMedia.matches),
  };

  var byId = Object.create(null);
  snapshot.interfaces.forEach(function (item) {
    byId[item.id] = item;
  });

  var loopById = Object.create(null);
  snapshot.loops.forEach(function (loop) {
    loopById[loop.id] = loop;
  });

  function svgEl(tag, attrs) {
    var el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        el.setAttribute(key, String(attrs[key]));
      });
    }
    return el;
  }

  function scaleXPos(rawX) {
    return Math.round((230 + (rawX - 230) * state.scaleX) * 10) / 10;
  }

  function resolvePlacement(item, view) {
    if (!item) {
      return null;
    }
    var byFig = item.pos_by_figure && item.pos_by_figure[state.figureId];
    if (byFig && byFig[view]) {
      return byFig[view];
    }
    return item.pos ? item.pos[view] || null : null;
  }

  function matchesFilters(item) {
    if (state.dirFilter === 'measures' && item.direction !== 'measures') {
      return false;
    }
    if (state.dirFilter === 'acts' && item.direction !== 'acts') {
      return false;
    }
    if (state.dirFilter === 'loop') {
      var inAnyLoop = snapshot.loops.some(function (loop) {
        return (
          loop.from === item.id ||
          loop.to === item.id ||
          loop.secondary_to === item.id ||
          loop.secondary_from === item.id
        );
      });
      if (!inAnyLoop) {
        return false;
      }
    }
    if (state.statusFilter !== 'all') {
      var counts = item.status_counts || {};
      if (!counts[state.statusFilter]) {
        return false;
      }
    }
    return true;
  }

  function devicesForActiveFilter(item) {
    if (state.statusFilter === 'all') {
      return item.devices;
    }
    return item.devices.filter(function (dev) {
      return dev.public_status === state.statusFilter;
    });
  }

  function liveStatusFor(itemId) {
    if (state.surface !== 'app') {
      return null;
    }
    var sc = snapshot.live_scenarios[state.scenario];
    if (!sc) {
      return 'idle';
    }
    if (sc.refused && Object.prototype.hasOwnProperty.call(sc.refused, itemId)) {
      return 'refused';
    }
    if (sc.simulated.indexOf(itemId) !== -1) {
      return 'simulated';
    }
    if (sc.active.indexOf(itemId) !== -1) {
      return 'active';
    }
    return 'idle';
  }

  function renderMarkers() {
    var activeEl = document.activeElement;
    var refocusSiteId = null;
    if (
      activeEl &&
      typeof markersLayer.contains === 'function' &&
      markersLayer.contains(activeEl) &&
      typeof activeEl.getAttribute === 'function'
    ) {
      refocusSiteId = activeEl.getAttribute('data-site-id');
    }

    markersLayer.textContent = '';
    var loop = state.activeLoopId ? loopById[state.activeLoopId] : null;
    var loopNodes = null;
    if (loop) {
      loopNodes = [loop.from, loop.to, loop.secondary_to, loop.secondary_from].filter(Boolean);
    }

    var toRefocus = null;

    snapshot.interfaces.forEach(function (item) {
      var p = resolvePlacement(item, state.view);
      if (!p) {
        return;
      }

      var visible = matchesFilters(item);
      var liveState = liveStatusFor(item.id);
      var effStatus = liveState === 'simulated' ? 'simulated' : item.status;
      var statusInfo = snapshot.status_labels[effStatus];

      var classes = [
        'site-marker',
        'dir-' + item.direction,
        'status-' + effStatus,
      ];
      var sc = typeof p.scale === 'number' && p.scale > 0 ? p.scale : 1.0;
      if (sc < 0.9) {
        classes.push('is-head-marker');
      }
      if (!visible) {
        classes.push('is-dimmed');
      }
      if (state.selectedId === item.id) {
        classes.push('is-selected');
      }
      if (liveState === 'active') {
        classes.push('live-active');
      } else if (liveState === 'idle') {
        classes.push('is-idle');
      } else if (liveState === 'refused') {
        classes.push('live-refused');
      }
      if (loopNodes && loopNodes.indexOf(item.id) === -1 && state.surface === 'site') {
        classes.push('is-idle');
      }

      var breakdownLabel = item.status_breakdown || statusInfo.label;
      var ariaLabel =
        item.site +
        ': ' +
        item.modality +
        ', ' +
        (item.direction === 'measures' ? 'Measures' : 'Acts') +
        ', ' +
        (liveState ? 'Live state ' + liveState + ', ' : '') +
        breakdownLabel;

      var g = svgEl('g', {
        class: classes.join(' '),
        tabindex: visible ? '0' : '-1',
        role: 'button',
        'data-site-id': item.id,
        'aria-pressed': state.selectedId === item.id ? 'true' : 'false',
        'aria-label': ariaLabel,
      });

      var titleEl = svgEl('title', {});
      titleEl.textContent = item.site + ' — ' + item.modality + ' (' + breakdownLabel + ')';
      g.appendChild(titleEl);

      var ax = scaleXPos(p.x);
      var ax2 = typeof p.x2 === 'number' ? scaleXPos(p.x2) : null;
      var polyPoints;
      if (Array.isArray(p.waypoints) && p.waypoints.length > 0) {
        var pts = [ax + ',' + p.y];
        p.waypoints.forEach(function (wp) {
          var wx = wp[0] >= 60 && wp[0] <= 400 ? scaleXPos(wp[0]) : wp[0];
          pts.push(wx + ',' + wp[1]);
        });
        pts.push(p.lx + ',' + p.ly);
        polyPoints = pts.join(' ');
      } else {
        var elbowX =
          p.align === 'end' ? Math.min(ax - 16, p.lx + 24) : Math.max(ax + 16, p.lx - 24);
        polyPoints = ax + ',' + p.y + ' ' + elbowX + ',' + p.ly + ' ' + p.lx + ',' + p.ly;
      }
      g.appendChild(
        svgEl('polyline', {
          class: 'callout-line',
          points: polyPoints,
        })
      );

      var labelX = p.align === 'end' ? p.lx - 6 : p.lx + 6;
      var lbl = svgEl('text', {
        class: 'callout-label',
        x: labelX,
        y: p.ly - 3,
        'text-anchor': p.align,
      });
      lbl.textContent = item.short_label;
      g.appendChild(lbl);

      var stText = svgEl('text', {
        class: 'callout-status',
        x: labelX,
        y: p.ly + 12,
        'text-anchor': p.align,
      });
      if (liveState === 'refused') {
        stText.textContent = '✕ REFUSED';
      } else if (liveState === 'active') {
        stText.textContent = '● ACTIVE';
      } else if (liveState === 'simulated') {
        stText.textContent = '◈ SIMULATED';
      } else {
        stText.textContent = item.callout_status || statusInfo.glyph + ' ' + statusInfo.label;
      }
      g.appendChild(stText);

      var hitR = Math.round(Math.max(10, 15 * sc) * 10) / 10;
      var pulseR = Math.round(12 * sc * 10) / 10;
      var focusR = Math.round(15 * sc * 10) / 10;
      var ringR = Math.round(11.5 * sc * 10) / 10;
      var coreR = Math.round(7.5 * sc * 10) / 10;
      var ringD = Math.round(12.5 * sc * 10) / 10;
      var coreD = Math.round(8.5 * sc * 10) / 10;
      var coords = ax2 !== null ? [[ax, p.y], [ax2, p.y2]] : [[ax, p.y]];
      coords.forEach(function (pair) {
        var cx = pair[0];
        var cy = pair[1];
        g.appendChild(svgEl('circle', { class: 'marker-hit', cx: cx, cy: cy, r: hitR }));
        g.appendChild(svgEl('circle', { class: 'live-pulse', cx: cx, cy: cy, r: pulseR }));
        g.appendChild(svgEl('circle', { class: 'marker-focus', cx: cx, cy: cy, r: focusR }));

        if (item.direction === 'measures') {
          g.appendChild(svgEl('circle', { class: 'marker-ring', cx: cx, cy: cy, r: ringR }));
          g.appendChild(svgEl('circle', { class: 'marker-core', cx: cx, cy: cy, r: coreR }));
        } else {
          var ptsRing =
            cx + ',' + (cy - ringD) + ' ' +
            (cx + ringD) + ',' + cy + ' ' +
            cx + ',' + (cy + ringD) + ' ' +
            (cx - ringD) + ',' + cy;
          var ptsCore =
            cx + ',' + (cy - coreD) + ' ' +
            (cx + coreD) + ',' + cy + ' ' +
            cx + ',' + (cy + coreD) + ' ' +
            (cx - coreD) + ',' + cy;
          g.appendChild(svgEl('polygon', { class: 'marker-ring', points: ptsRing }));
          g.appendChild(svgEl('polygon', { class: 'marker-core', points: ptsCore }));
        }

        var glyphEl = svgEl('text', {
          class: 'marker-glyph',
          x: cx,
          y: cy + 0.5,
          'aria-hidden': 'true',
        });
        glyphEl.textContent = liveState === 'refused' ? '✕' : statusInfo.glyph;
        g.appendChild(glyphEl);
      });

      g.addEventListener('click', function () {
        selectSite(item.id);
      });
      g.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          selectSite(item.id, true);
        } else if (
          event.key === 'ArrowRight' ||
          event.key === 'ArrowDown' ||
          event.key === 'ArrowLeft' ||
          event.key === 'ArrowUp'
        ) {
          event.preventDefault();
          var list = Array.prototype.slice.call(
            markersLayer.querySelectorAll('.site-marker:not(.is-dimmed)')
          );
          var idx = list.indexOf(g);
          if (idx >= 0 && list.length > 1) {
            var delta = event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1 : -1;
            var nextNode = list[(idx + delta + list.length) % list.length];
            var nextId = nextNode.getAttribute('data-site-id');
            selectSite(nextId, true);
          }
        }
      });

      if (refocusSiteId && refocusSiteId === item.id && visible) {
        toRefocus = g;
      }

      markersLayer.appendChild(g);
    });

    if (toRefocus && typeof toRefocus.focus === 'function') {
      toRefocus.focus();
    }
  }

  function renderLoopOverlay() {
    loopLayer.textContent = '';
    if (!state.activeLoopId) {
      return;
    }
    var loop = loopById[state.activeLoopId];
    if (!loop) {
      return;
    }

    var srcItem = byId[loop.from];
    var dstItem = byId[loop.to];
    var pFrom = resolvePlacement(srcItem, state.view);
    var pTo = resolvePlacement(dstItem, state.view);
    if (!pFrom || !pTo) {
      return;
    }

    var mid = loop.decision_pos;
    var sx = scaleXPos(pFrom.x);
    var sy = pFrom.y;
    var dx = scaleXPos(typeof pTo.x2 === 'number' && mid.x > 230 ? pTo.x2 : pTo.x);
    var dy = pTo.y;

    var bend = mid.x > 230 ? 22 : -22;
    var pathMeasure =
      'M ' +
      sx +
      ' ' +
      sy +
      ' Q ' +
      ((sx + mid.x) / 2 + bend) +
      ' ' +
      (sy + mid.y) / 2 +
      ' ' +
      mid.x +
      ' ' +
      mid.y;
    var pathAct =
      'M ' +
      mid.x +
      ' ' +
      mid.y +
      ' Q ' +
      ((mid.x + dx) / 2 + bend) +
      ' ' +
      (mid.y + dy) / 2 +
      ' ' +
      dx +
      ' ' +
      dy;

    function drawSeg(d, active, arrow) {
      loopLayer.appendChild(svgEl('path', { class: 'loop-track-bg', d: d }));
      var tr = svgEl('path', {
        class: active ? 'loop-track' : 'loop-track-dashed',
        d: d,
        opacity: active ? '0.96' : '0.42',
      });
      if (arrow) {
        tr.setAttribute('marker-end', 'url(#loop-arrow)');
      }
      loopLayer.appendChild(tr);
      if (active && !state.reducedMotion) {
        loopLayer.appendChild(svgEl('path', { class: 'loop-flow', d: d }));
      }
    }

    var step = state.loopStep;
    drawSeg(pathMeasure, step === 0 || step === 1, true);
    drawSeg(pathAct, step === 1 || step === 2, true);

    var p2 = loop.secondary_to ? resolvePlacement(byId[loop.secondary_to], state.view) : null;
    if (p2) {
      var x2 = scaleXPos(typeof p2.x2 === 'number' ? p2.x2 : p2.x);
      var d2 =
        'M ' +
        mid.x +
        ' ' +
        mid.y +
        ' Q ' +
        (mid.x + 14) +
        ' ' +
        (mid.y + p2.y) / 2 +
        ' ' +
        x2 +
        ' ' +
        p2.y;
      drawSeg(d2, step === 2, true);
    }

    var boxW = 108;
    var boxH = 34;
    var bx = Math.max(-56, Math.min(516 - boxW, mid.x - boxW / 2));
    var by = mid.y - boxH / 2;
    loopLayer.appendChild(
      svgEl('rect', {
        class: 'loop-node-box',
        x: bx,
        y: by,
        width: boxW,
        height: boxH,
        rx: 4,
        'stroke-width': step === 1 ? '2.4' : '1.4',
      })
    );

    var t1 = svgEl('text', { class: 'loop-node-title', x: bx + boxW / 2, y: by + 13 });
    t1.textContent = loop.decision_title;
    loopLayer.appendChild(t1);

    var t2 = svgEl('text', { class: 'loop-node-sub', x: bx + boxW / 2, y: by + 25 });
    t2.textContent = loop.decision_sub;
    loopLayer.appendChild(t2);
  }

  function drawIllustrativeWave(item, liveState) {
    if (!waveCanvas || !waveCanvas.getContext) {
      return;
    }
    var ctx = waveCanvas.getContext('2d');
    if (!ctx) {
      return;
    }
    var w = waveCanvas.width;
    var h = waveCanvas.height;
    ctx.clearRect(0, 0, w, h);

    var cs = window.getComputedStyle ? window.getComputedStyle(document.documentElement) : null;
    function readVar(name, fallback) {
      var val = cs ? cs.getPropertyValue(name).trim() : '';
      return val || fallback;
    }

    var color =
      liveState === 'refused'
        ? readVar('--state-refused', '#ff6b7a')
        : item.direction === 'acts'
          ? readVar('--dir-act', '#ffbd72')
          : item.status === 'simulated' || liveState === 'simulated'
            ? readVar('--state-simulated', '#c4a7ff')
            : readVar('--dir-measure', '#54dcee');
    var axis = readVar('--border-subtle', 'rgba(149, 213, 221, 0.2)');

    ctx.strokeStyle = axis;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, h / 2);
    ctx.lineTo(w, h / 2);
    ctx.stroke();

    var waveLabel = document.getElementById('wave-label');
    var waveStamp = document.getElementById('wave-stamp');
    if (waveLabel) {
      waveLabel.textContent = item.modality + ' · schematic signature';
    }
    if (waveStamp) {
      waveStamp.textContent =
        liveState === 'refused'
          ? 'REFUSED — safe-zero flatline'
          : 'Illustrative schematic (not measurement)';
    }

    ctx.strokeStyle = color;
    ctx.lineWidth = 1.8;
    ctx.beginPath();

    for (var x = 0; x <= w; x += 2) {
      var t = x / w;
      var y = 0;
      if (liveState === 'refused') {
        y = 0;
      } else if (item.wave_kind === 'ecg') {
        var ph = (t * 4) % 1;
        y =
          ph > 0.14 && ph < 0.2
            ? -0.14 * Math.sin(((ph - 0.14) / 0.06) * Math.PI)
            : ph > 0.24 && ph < 0.27
              ? 0.22
              : ph >= 0.27 && ph < 0.31
                ? -0.88
                : ph >= 0.31 && ph < 0.34
                  ? 0.3
                  : ph > 0.42 && ph < 0.56
                    ? -0.26 * Math.sin(((ph - 0.42) / 0.14) * Math.PI)
                    : 0;
      } else if (item.wave_kind === 'eeg') {
        y =
          0.42 * Math.sin(t * Math.PI * 10) +
          0.24 * Math.sin(t * Math.PI * 26 + 0.7) +
          0.14 * Math.sin(t * Math.PI * 52);
      } else if (item.wave_kind === 'binaural') {
        y = 0.78 * (0.5 + 0.5 * Math.sin(t * Math.PI * 6)) * Math.sin(t * Math.PI * 44);
      } else if (item.wave_kind === 'tactile') {
        y = 0.76 * Math.max(0, Math.sin(t * Math.PI * 4)) * Math.sin(t * Math.PI * 30);
      } else if (item.wave_kind === 'breath') {
        y = 0.72 * Math.sin(t * Math.PI * 4 - Math.PI / 2);
      } else if (item.wave_kind === 'ppg') {
        var pph = (t * 5) % 1;
        y =
          -(
            0.78 * Math.exp(-Math.pow((pph - 0.22) / 0.1, 2)) +
            0.34 * Math.exp(-Math.pow((pph - 0.48) / 0.14, 2))
          ) + 0.35;
      } else if (item.wave_kind === 'eda') {
        y =
          -0.35 * Math.exp(-Math.pow((t - 0.35) / 0.18, 2)) -
          0.22 * Math.exp(-Math.pow((t - 0.72) / 0.22, 2)) +
          0.2;
      } else if (item.wave_kind === 'cymatics') {
        y = 0.72 * Math.cos(t * Math.PI * 8) * Math.cos(t * Math.PI * 2);
      } else if (item.wave_kind === 'step') {
        y = (Math.floor(t * 6) % 2 === 0 ? -0.45 : 0.45) * (t > 0.15 && t < 0.85 ? 1 : 0.3);
      } else if (item.wave_kind === 'motion') {
        y = 0.55 * Math.sin(t * Math.PI * 14) * Math.exp(-Math.pow((t - 0.5) / 0.32, 2));
      } else {
        y = 0.38 * Math.sin(t * Math.PI * 3) + 0.14 * Math.cos(t * Math.PI * 7);
      }
      var py = h / 2 + y * (h * 0.42);
      if (x === 0) {
        ctx.moveTo(x, py);
      } else {
        ctx.lineTo(x, py);
      }
    }
    ctx.stroke();
  }

  function renderInspector() {
    var item = byId[state.selectedId] || snapshot.interfaces[0];
    if (!item) {
      return;
    }
    var liveState = liveStatusFor(item.id);
    var effStatus = liveState === 'simulated' ? 'simulated' : item.status;
    var statusInfo = snapshot.status_labels[effStatus];

    var badges = document.getElementById('insp-badges');
    badges.textContent = '';

    var dirPill = document.createElement('span');
    dirPill.className = 'pill ' + (item.direction === 'measures' ? 'pill-measures' : 'pill-acts');
    dirPill.textContent = item.direction === 'measures' ? '● Measures (Input)' : '◆ Acts (Output)';
    badges.appendChild(dirPill);

    var stPill = document.createElement('span');
    stPill.className =
      'pill ' +
      (effStatus === 'works_today'
        ? 'pill-works'
        : effStatus === 'simulated'
          ? 'pill-simulated'
          : 'pill-planned');
    stPill.textContent = item.status_breakdown || statusInfo.glyph + ' ' + statusInfo.label;
    badges.appendChild(stPill);

    if (liveState) {
      var lp = document.createElement('span');
      lp.className =
        'pill ' +
        (liveState === 'refused'
          ? 'pill-refused'
          : liveState === 'active'
            ? 'pill-loop'
            : liveState === 'simulated'
              ? 'pill-simulated'
              : 'pill-planned');
      lp.textContent =
        liveState === 'refused'
          ? '✕ Live: Refused'
          : liveState === 'active'
            ? '● Live: Active'
            : liveState === 'simulated'
              ? '◈ Live: Simulated'
              : '○ Live: Idle';
      badges.appendChild(lp);
    }

    document.getElementById('insp-title').textContent = item.modality;
    document.getElementById('insp-site').textContent =
      'Body site: ' + item.site + ' · Views: ' + item.views.join(' / ');
    document.getElementById('insp-desc').textContent = item.summary;

    var devEl = document.getElementById('insp-devices');
    devEl.textContent = '';
    var statusBadgeMap = {
      works_today: ['s-works', '✓ Works today'],
      partial: ['s-partial', '◐ Partial'],
      simulated: ['s-sim', '◈ Simulated'],
      planned: ['s-planned', '○ Planned'],
    };

    var visibleDevices = devicesForActiveFilter(item);
    var listToRender = visibleDevices.length > 0 ? visibleDevices : item.devices;

    listToRender.forEach(function (dev) {
      var li = document.createElement('li');
      li.className = 'device-row';
      if (dev.device_type) {
        li.setAttribute('data-device-type', dev.device_type);
      }
      li.setAttribute('data-public-status', dev.public_status);
      li.setAttribute('data-integration', dev.integration);

      var nm = document.createElement('span');
      nm.className = 'device-name';
      nm.textContent = dev.name;

      var st = document.createElement('span');
      var entry = statusBadgeMap[dev.public_status] || ['s-planned', '○ Planned'];
      st.className = 'device-cat-status ' + entry[0];
      st.textContent = dev.status_plain ? entry[1] + ' · ' + dev.status_plain : entry[1];

      var det = document.createElement('span');
      det.className = 'device-detail';
      det.textContent = dev.detail;

      li.appendChild(nm);
      li.appendChild(st);
      if (dev.manufacturer && dev.manufacturer.url) {
        li.appendChild(createManufacturerLink(dev));
        if (dev.manufacturer.model_note) {
          var mNote = document.createElement('span');
          mNote.className = 'mn';
          mNote.textContent = dev.manufacturer.model_note;
          li.appendChild(mNote);
        }
      }
      li.appendChild(det);
      if (dev.technical_detail) {
        var tech = document.createElement('details');
        tech.className = 'device-tech';
        var sum = document.createElement('summary');
        sum.textContent = 'Technical identifiers';
        var code = document.createElement('code');
        code.textContent = dev.technical_detail;
        tech.appendChild(sum);
        tech.appendChild(code);
        li.appendChild(tech);
      }
      devEl.appendChild(li);
    });

    var noteEl = document.getElementById('insp-note');
    var inspEl = document.getElementById('inspector');
    if (inspEl && snapshot.manufacturer_disclaimer && !document.getElementById('insp-disclaimer')) {
      var disc = document.createElement('p');
      disc.id = 'insp-disclaimer';
      disc.className = 'mfr-disclaimer';
      disc.textContent = snapshot.manufacturer_disclaimer;
      if (typeof inspEl.insertBefore === 'function' && noteEl) {
        inspEl.insertBefore(disc, noteEl);
      } else {
        inspEl.appendChild(disc);
      }
    }
    if (liveState === 'refused') {
      noteEl.className = 'inspector-note is-refused';
      noteEl.textContent = snapshot.live_scenarios[state.scenario].refused[item.id];
    } else {
      noteEl.className = 'inspector-note';
      noteEl.textContent = item.note;
    }

    drawIllustrativeWave(item, liveState);
  }

  function renderLoops() {
    if (!loopListEl) {
      return;
    }
    loopListEl.textContent = '';
    snapshot.loops.forEach(function (loop) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'loop-btn';
      btn.id = 'loop-' + loop.id;
      btn.setAttribute('data-loop-id', loop.id);
      btn.setAttribute('aria-pressed', state.activeLoopId === loop.id ? 'true' : 'false');

      var titleSpan = document.createElement('span');
      titleSpan.className = 'loop-btn-title';
      titleSpan.textContent = loop.name;

      var subSpan = document.createElement('span');
      subSpan.className = 'loop-btn-sub';
      subSpan.textContent = loop.badge;

      btn.appendChild(titleSpan);
      btn.appendChild(subSpan);
      btn.addEventListener('click', function () {
        if (state.activeLoopId === loop.id) {
          clearActiveLoop();
        } else {
          activateLoop(loop.id, 0);
        }
      });
      loopListEl.appendChild(btn);
    });

    var active = state.activeLoopId ? loopById[state.activeLoopId] : null;
    if (loopStepperEl) {
      loopStepperEl.hidden = !active;
    }
    if (clearLoopBtn) {
      clearLoopBtn.hidden = !active;
    }
    if (active) {
      document.querySelectorAll('.step-tab').forEach(function (tb) {
        tb.setAttribute(
          'aria-pressed',
          Number(tb.getAttribute('data-step')) === state.loopStep ? 'true' : 'false'
        );
      });
      if (stepperTextEl) {
        stepperTextEl.textContent = active.steps[state.loopStep];
      }
      if (stepperGateEl) {
        stepperGateEl.textContent = active.gate;
      }
    }
  }

  function activateLoop(loopId, stepIdx) {
    stopAutoStep();
    state.activeLoopId = loopId;
    state.loopStep = stepIdx;
    var loop = loopById[loopId];
    if (loop && (!byId[loop.from].pos[state.view] || !byId[loop.to].pos[state.view])) {
      setBodyView('front');
    }
    if (loop) {
      if (stepIdx === 0) {
        state.selectedId = loop.from;
      } else if (stepIdx === 2) {
        state.selectedId = loop.to;
      }
    }
    syncAll();
  }

  function clearActiveLoop() {
    stopAutoStep();
    state.activeLoopId = null;
    syncAll();
  }

  function stopAutoStep() {
    if (state.autoStepTimer !== null) {
      window.clearInterval(state.autoStepTimer);
      state.autoStepTimer = null;
    }
    if (loopPlayBtn) {
      loopPlayBtn.setAttribute('aria-pressed', 'false');
      loopPlayBtn.textContent = 'Auto-step';
    }
  }

  function renderLiveBar() {
    var liveBar = document.getElementById('live-bar');
    if (!liveBar) {
      return;
    }
    liveBar.hidden = state.surface !== 'app';
    if (state.surface !== 'app') {
      return;
    }
    var sc = snapshot.live_scenarios[state.scenario];
    if (!sc) {
      return;
    }
    document.querySelectorAll('.scenario-btn').forEach(function (btn) {
      btn.setAttribute(
        'aria-pressed',
        btn.getAttribute('data-scenario') === state.scenario ? 'true' : 'false'
      );
    });
    ['bus', 'worklet', 'audio', 'tactile'].forEach(function (key) {
      var el = document.getElementById('tele-' + key);
      if (el) {
        el.textContent = sc[key];
        el.className = 'tele-v ' + (sc.classes[key] || '');
      }
    });
  }

  function createManufacturerLink(dev) {
    var mfr = dev.manufacturer;
    var labelBase = dev.display_name || dev.name;
    var a = document.createElement('a');
    a.className = 'mfr-link';
    a.href = mfr.url;
    a.rel = 'noopener';
    a.target = '_blank';
    a.setAttribute('aria-label', labelBase + ' — ' + mfr.manufacturer + ' (' + mfr.hint + ')');
    a.appendChild(document.createTextNode(mfr.manufacturer + ' '));
    var hint = document.createElement('span');
    hint.className = 'mfr-hint';
    hint.textContent = '(' + mfr.hint + ')';
    a.appendChild(hint);
    return a;
  }

  function renderTable() {
    if (!tbodyEl) {
      return;
    }
    tbodyEl.textContent = '';
    var shown = 0;
    var seenIds = Object.create(null);
    snapshot.interfaces.forEach(function (item) {
      var visible = matchesFilters(item);
      if (visible) {
        shown += 1;
      }
      var statusInfo = snapshot.status_labels[item.status];
      var tr = document.createElement('tr');
      tr.hidden = !visible;
      if (state.selectedId === item.id) {
        tr.className = 'is-selected';
      }
      tr.tabIndex = 0;

      var c1 = document.createElement('th');
      c1.scope = 'row';
      c1.textContent = item.site;

      var c2 = document.createElement('td');
      c2.className = 'td-mono';
      c2.textContent = item.direction === 'measures' ? '● Measures' : '◆ Acts';

      var c3 = document.createElement('td');
      c3.textContent = item.modality;

      var c4 = document.createElement('td');
      var devList = document.createElement('div');
      devList.className = 'tbl-dev-list';
      var chipClassMap = {
        works_today: 's-works',
        simulated: 's-sim',
        planned: 's-planned',
      };
      var rowDevices = devicesForActiveFilter(item);
      rowDevices.forEach(function (d) {
        var row = document.createElement('span');
        row.className = 'tbl-dev';
        if (d.device_type) {
          row.setAttribute('data-device-type', d.device_type);
          if (!seenIds[d.device_type]) {
            seenIds[d.device_type] = true;
            row.id = d.device_type;
          }
        }
        row.setAttribute('data-public-status', d.public_status);
        row.setAttribute('data-integration', d.integration);

        var nameSpan = document.createElement('span');
        nameSpan.className = 'tbl-dev-name';
        nameSpan.textContent = d.name;
        row.appendChild(nameSpan);

        var dStatusInfo = snapshot.status_labels[d.public_status] || snapshot.status_labels.planned;
        var chip = document.createElement('span');
        chip.className = 'device-cat-status ' + (chipClassMap[d.public_status] || 's-planned');
        chip.textContent = dStatusInfo.glyph + ' ' + dStatusInfo.label;
        row.appendChild(document.createTextNode(' '));
        row.appendChild(chip);

        if (d.manufacturer && d.manufacturer.url) {
          row.appendChild(document.createTextNode(' '));
          var link = createManufacturerLink(d);
          link.addEventListener('click', function (ev) {
            ev.stopPropagation();
          });
          row.appendChild(link);
          if (d.manufacturer.model_note) {
            row.appendChild(document.createTextNode(' '));
            var tNote = document.createElement('span');
            tNote.className = 'mn';
            tNote.textContent = d.manufacturer.model_note;
            row.appendChild(tNote);
          }
        }
        devList.appendChild(row);
      });
      c4.appendChild(devList);

      var c5 = document.createElement('td');
      c5.className = 'td-mono';
      if (state.statusFilter !== 'all') {
        var fInfo = snapshot.status_labels[state.statusFilter] || statusInfo;
        c5.textContent = fInfo.glyph + ' ' + rowDevices.length + ' ' + fInfo.label.toLowerCase();
      } else {
        c5.textContent = item.status_breakdown || statusInfo.glyph + ' ' + statusInfo.label;
      }

      tr.appendChild(c1);
      tr.appendChild(c2);
      tr.appendChild(c3);
      tr.appendChild(c4);
      tr.appendChild(c5);

      tr.addEventListener('click', function () {
        selectSite(item.id);
      });
      tr.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          selectSite(item.id);
        }
      });
      tbodyEl.appendChild(tr);
    });

    if (visibleCountEl) {
      visibleCountEl.textContent =
        'Showing ' + shown + ' of ' + snapshot.interfaces.length + ' interfaces';
    }
  }

  function selectSite(id, focusMarker) {
    if (!id || !byId[id]) {
      return;
    }
    state.selectedId = id;
    var item = byId[id];
    if (!item.pos[state.view]) {
      setBodyView(item.views[0]);
    }
    syncAll();
    if (focusMarker && typeof markersLayer.querySelector === 'function') {
      var target = markersLayer.querySelector('.site-marker[data-site-id="' + id + '"]');
      if (target && typeof target.focus === 'function') {
        target.focus();
      }
    }
  }

  function setBodyView(view) {
    state.view = view;
    var frontEl = document.getElementById('view-front');
    var backEl = document.getElementById('view-back');
    var frontBtn = document.getElementById('view-front-btn');
    var backBtn = document.getElementById('view-back-btn');
    var readoutEl = document.getElementById('view-readout');

    if (frontEl) {
      frontEl.classList.toggle('is-current', view === 'front');
    }
    if (backEl) {
      backEl.classList.toggle('is-current', view === 'back');
    }
    if (frontBtn) {
      frontBtn.setAttribute('aria-pressed', view === 'front' ? 'true' : 'false');
    }
    if (backBtn) {
      backBtn.setAttribute('aria-pressed', view === 'back' ? 'true' : 'false');
    }
    if (readoutEl) {
      readoutEl.textContent =
        view === 'front'
          ? 'Anterior (Front) · Anatomical Reference'
          : 'Posterior (Back) · Occipital & Dorsal Tactile Reference';
    }
    if (
      window.FLUCTARA_ANATOMY_CONTROLLER &&
      typeof window.FLUCTARA_ANATOMY_CONTROLLER.syncView === 'function'
    ) {
      window.FLUCTARA_ANATOMY_CONTROLLER.syncView(view);
    }
  }

  function syncMotionUI() {
    document.documentElement.setAttribute(
      'data-motion',
      state.reducedMotion ? 'reduced' : 'normal'
    );
    if (motionBtn) {
      motionBtn.setAttribute('aria-pressed', state.reducedMotion ? 'true' : 'false');
      motionBtn.textContent = state.reducedMotion ? 'Reduced motion: On' : 'Reduced motion: Off';
    }
    if (state.reducedMotion) {
      stopAutoStep();
    }
  }

  function syncAll() {
    renderLiveBar();
    renderMarkers();
    renderLoopOverlay();
    renderLoops();
    renderInspector();
    renderTable();
  }

  var modeSiteBtn = document.getElementById('mode-site-btn');
  var modeAppBtn = document.getElementById('mode-app-btn');
  if (modeSiteBtn && modeAppBtn) {
    modeSiteBtn.addEventListener('click', function () {
      state.surface = 'site';
      modeSiteBtn.setAttribute('aria-pressed', 'true');
      modeAppBtn.setAttribute('aria-pressed', 'false');
      syncAll();
    });
    modeAppBtn.addEventListener('click', function () {
      state.surface = 'app';
      modeSiteBtn.setAttribute('aria-pressed', 'false');
      modeAppBtn.setAttribute('aria-pressed', 'true');
      var sc = snapshot.live_scenarios[state.scenario];
      if (sc) {
        state.activeLoopId = sc.loop;
        state.loopStep = 1;
      }
      syncAll();
    });
  }

  document.querySelectorAll('.scenario-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      state.scenario = btn.getAttribute('data-scenario') || 'rsa_active';
      var sc = snapshot.live_scenarios[state.scenario];
      if (sc) {
        state.activeLoopId = sc.loop;
        state.loopStep = 1;
        var refusedKeys = Object.keys(sc.refused || {});
        state.selectedId = refusedKeys[0] || sc.active[0] || 'chest-ecg';
      }
      syncAll();
    });
  });

  document.querySelectorAll('[data-dir]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      state.dirFilter = btn.getAttribute('data-dir') || 'all';
      document.querySelectorAll('[data-dir]').forEach(function (other) {
        other.setAttribute('aria-pressed', other === btn ? 'true' : 'false');
      });
      if (state.dirFilter === 'loop' && !state.activeLoopId) {
        state.activeLoopId = 'rsa-01hz';
        state.loopStep = 0;
      }
      syncAll();
    });
  });

  document.querySelectorAll('[data-status]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      state.statusFilter = btn.getAttribute('data-status') || 'all';
      document.querySelectorAll('[data-status]').forEach(function (other) {
        other.setAttribute('aria-pressed', other === btn ? 'true' : 'false');
      });
      syncAll();
    });
  });

  var viewFrontBtn = document.getElementById('view-front-btn');
  var viewBackBtn = document.getElementById('view-back-btn');
  var overlayToggleBtn = document.getElementById('overlay-toggle-btn');
  if (viewFrontBtn) {
    viewFrontBtn.addEventListener('click', function () {
      setBodyView('front');
      syncAll();
    });
  }
  if (viewBackBtn) {
    viewBackBtn.addEventListener('click', function () {
      setBodyView('back');
      syncAll();
    });
  }
  if (overlayToggleBtn) {
    overlayToggleBtn.addEventListener('click', function () {
      state.showInternal = !state.showInternal;
      overlayToggleBtn.setAttribute('aria-pressed', state.showInternal ? 'true' : 'false');
      document.querySelectorAll('[data-internal="1"]').forEach(function (el) {
        el.classList.toggle('is-hidden', !state.showInternal);
      });
    });
  }

  document.querySelectorAll('.step-tab').forEach(function (tab) {
    tab.addEventListener('click', function () {
      if (!state.activeLoopId) {
        return;
      }
      activateLoop(state.activeLoopId, Number(tab.getAttribute('data-step')));
    });
  });

  if (clearLoopBtn) {
    clearLoopBtn.addEventListener('click', clearActiveLoop);
  }

  if (loopPlayBtn) {
    loopPlayBtn.addEventListener('click', function () {
      if (!state.activeLoopId) {
        return;
      }
      if (state.autoStepTimer !== null) {
        stopAutoStep();
        return;
      }
      if (state.reducedMotion) {
        return;
      }
      loopPlayBtn.setAttribute('aria-pressed', 'true');
      loopPlayBtn.textContent = 'Pause';
      state.autoStepTimer = window.setInterval(function () {
        var next = (state.loopStep + 1) % 3;
        state.loopStep = next;
        var loop = loopById[state.activeLoopId];
        if (loop) {
          if (next === 0) {
            state.selectedId = loop.from;
          } else if (next === 2) {
            state.selectedId = loop.to;
          }
        }
        syncAll();
      }, 2200);
    });
  }

  if (motionBtn) {
    motionBtn.addEventListener('click', function () {
      state.reducedMotion = !state.reducedMotion;
      syncMotionUI();
      syncAll();
    });
  }

  if (motionMedia && motionMedia.addEventListener) {
    motionMedia.addEventListener('change', function (event) {
      state.reducedMotion = Boolean(event.matches);
      syncMotionUI();
      syncAll();
    });
  }

  if (typeof MutationObserver === 'function') {
    var themeObserver = new MutationObserver(function () {
      var selected = byId[state.selectedId] || snapshot.interfaces[0];
      if (selected) {
        drawIllustrativeWave(selected, liveStatusFor(selected.id));
      }
    });
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    });
  }

  window.addEventListener('pagehide', stopAutoStep);

  window.FLUCTARA_SENSORY_CONTROLLER = Object.freeze({
    selectSite: function (siteId) {
      if (byId[siteId]) {
        state.dirFilter = 'all';
        state.statusFilter = 'all';
        document.querySelectorAll('[data-dir]').forEach(function (b) {
          b.setAttribute('aria-pressed', b.getAttribute('data-dir') === 'all' ? 'true' : 'false');
        });
        document.querySelectorAll('[data-status]').forEach(function (b) {
          b.setAttribute(
            'aria-pressed',
            b.getAttribute('data-status') === 'all' ? 'true' : 'false'
          );
        });
        selectSite(siteId, false);
        return true;
      }
      return false;
    },
    selectLoop: function (loopId) {
      if (loopById[loopId]) {
        activateLoop(loopId, 0);
        return true;
      }
      return false;
    },
    setAnatomyFrame: function (figureId, scaleX) {
      var nextFig = typeof figureId === 'string' && figureId ? figureId : state.figureId;
      var nextScale = typeof scaleX === 'number' && scaleX > 0 ? scaleX : state.scaleX;
      if (state.figureId === nextFig && state.scaleX === nextScale) {
        return false;
      }
      state.figureId = nextFig;
      state.scaleX = nextScale;
      renderMarkers();
      renderLoopOverlay();
      return true;
    },
  });

  syncMotionUI();
  syncAll();
})();

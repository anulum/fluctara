// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Interactive anatomical sensory body map controller (strict CSP, zero network calls)
(function () {
  'use strict';
  const liveNames = {"active": "Attivo", "idle": "Inattivo", "refused": "Rifiutato", "simulated": "Simulato"};
  const viewNames = {"front": "Da davanti", "back": "Da dietro", "zoom": "Dettaglio"};

  var snapshot = window.FLUCTARA_BODY_MAP;
  var bodySvg = document.getElementById('body-svg');
  var markersLayer = document.getElementById('markers-layer');
  var loopTracksLayer = document.getElementById('loop-tracks-layer');
  var loopLayer = document.getElementById('loop-layer');
  if (!snapshot || !markersLayer || !loopLayer) {
    return;
  }
  if (!loopTracksLayer) {
    loopTracksLayer = loopLayer;
  }

  var loopListEl = document.getElementById('loop-list');
  var loopStepperEl = document.getElementById('loop-stepper');
  var clearLoopBtn = document.getElementById('clear-loop-btn');
  var stepperTextEl = document.getElementById('stepper-text');
  var stepperGateEl = document.getElementById('stepper-gate');
  var loopPlayBtn = document.getElementById('loop-play-btn');
  var tbodyEl = document.getElementById('inventory-tbody');
  var inventoryPaths = Object.create(null);
  document.querySelectorAll('#inventory-tbody a[href*="#site-"]').forEach(function (link) {
    inventoryPaths[link.hash.slice('#site-'.length)] = link.getAttribute('href');
  });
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
    proportionId: 'standard',
    scaleX: 1.0,
    showInternal: true,
    dirFilter: 'all',
    statusFilter: 'all',
    selectedId: 'chest-ecg',
    activeLoopId: null,
    loopInputs: Object.create(null),
    loopStep: 0,
    loopPlaying: false,
    reducedMotion: Boolean(motionMedia && motionMedia.matches),
    labSim: null,
    rigSites: null,
  };

  var loopRuntime = {
    rafId: null,
    timeouts: [],
    packets: [],
    ripples: [],
    nodeBox: null,
    segDoms: [],
    measSeg: null,
    actSegs: [],
    startTs: 0,
    nextMeasAt: 0,
    nextRsaDecideAt: 0,
    beatCount: 0,
  };

  var byId = Object.create(null);
  snapshot.interfaces.forEach(function (item) {
    byId[item.id] = item;
  });

  var byExtId = Object.create(null);
  if (snapshot.insets && Array.isArray(snapshot.insets.regional_sites)) {
    snapshot.insets.regional_sites.forEach(function (item) {
      byExtId[item.id] = item;
    });
  }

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

  function usesSite(loop, id) {
    return loop.from === id || loop.to === id ||
      loop.secondary_from === id || loop.secondary_to === id;
  }

  function matchesDirection(item) {
    if (state.dirFilter === 'measures' && item.direction !== 'measures') {
      return false;
    }
    if (state.dirFilter === 'acts' && item.direction !== 'acts') {
      return false;
    }
    if (state.dirFilter === 'loop') {
      var inAnyLoop = snapshot.loops.some(function (loop) {
        return usesSite(loop, item.id);
      });
      if (!inAnyLoop) {
        return false;
      }
    }
    return true;
  }

  function matchesFilters(item) {
    if (!matchesDirection(item)) return false;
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

  var captionRows = { start: [], end: [] };
  var captionLine = 21;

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
    captionRows.start.length = 0;
    captionRows.end.length = 0;
    captionLine = 21;
    var loop = routeForView(state.activeLoopId) ? loopById[state.activeLoopId] : null;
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
      if (loopNodes) {
        if (loopNodes.indexOf(item.id) !== -1) {
          classes.push('in-loop');
        } else if (state.surface === 'site') {
          classes.push('is-idle');
        }
      }
      if (state.rigSites && state.rigSites.indexOf(item.id) !== -1) {
        classes.push('in-rig');
      }

      var breakdownLabel = item.status_breakdown || statusInfo.label;
      var labelId = 'site-marker-label-' + item.id;
      var statusId = 'site-marker-status-' + item.id;
      var descriptionId = 'site-marker-description-' + item.id;
      var description =
        item.site +
        ': ' +
        item.modality +
        ', ' +
        (item.direction === 'measures' ? "Misura" : "Agisce") +
        ', ' +
        (liveState ? "Stato in tempo reale – {state}".replace("{state}", liveNames[liveState]) + ', ' : '') +
        breakdownLabel;

      var g = svgEl('g', {
        class: classes.join(' '),
        tabindex: visible ? '0' : '-1',
        role: 'button',
        'data-site-id': item.id,
        'aria-pressed': state.selectedId === item.id ? 'true' : 'false',
        'aria-labelledby': labelId + ' ' + statusId,
        'aria-describedby': descriptionId,
      });

      var titleEl = svgEl('title', {});
      titleEl.textContent = item.site + ' — ' + item.modality + ' (' + breakdownLabel + ')';
      g.appendChild(titleEl);
      var descEl = svgEl('desc', { id: descriptionId });
      descEl.textContent = description;
      g.appendChild(descEl);

      var ax = scaleXPos(p.x);
      var ax2 = typeof p.x2 === 'number' ? scaleXPos(p.x2) : null;
      var polyPoints;
      if (Array.isArray(p.waypoints) && p.waypoints.length > 0) {
        var pts = [ax + ',' + p.y];
        p.waypoints.forEach(function (wp) {
          var wx = wp[0] >= 60 && wp[0] <= 400 ? scaleXPos(wp[0]) : wp[0];
          pts.push(wx + ',' + wp[1]);
        });
        polyPoints = pts.join(' ');
      } else {
        var elbowX =
          p.align === 'end' ? Math.min(ax - 16, p.lx + 24) : Math.max(ax + 16, p.lx - 24);
        polyPoints = ax + ',' + p.y + ' ' + elbowX + ',' + p.ly;
      }
      var route = polyPoints + ' ' + p.lx + ',';
      var leader = svgEl('polyline', { class: 'callout-line', points: route + p.ly });
      g.appendChild(leader);

      var labelX = p.align === 'end' ? p.lx - 6 : p.lx + 6;
      var lbl = svgEl('text', {
        id: labelId,
        class: 'callout-label',
        x: labelX,
        y: p.ly - 3,
        'text-anchor': p.align,
      });
      lbl.textContent = item.short_label;
      g.appendChild(lbl);

      var stText = svgEl('text', {
        id: statusId,
        class: 'callout-status',
        x: labelX,
        y: p.ly + 18,
        'text-anchor': p.align,
      });
      if (liveState === 'refused') {
        stText.textContent = "✕ RIFIUTATO";
      } else if (liveState === 'active') {
        stText.textContent = "● ATTIVO";
      } else if (liveState === 'simulated') {
        stText.textContent = "◈ SIMULATO";
      } else {
        // Keep the complete qualification in the marker description and inspector.
        var caption = item.callout_status || statusInfo.glyph + ' ' + statusInfo.label;
        var adapter = snapshot.status_labels.works_today;
        stText.textContent = caption === adapter.glyph + ' ' + adapter.label
          ? adapter.glyph + " Adattatore · da verificare"
          : caption;
      }
      g.appendChild(stText);
      captionRows[p.align].push({
        port: p.ly,
        leader: leader,
        route: route,
        label: lbl,
        status: stText,
      });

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

    function portOrder(a, b) { return a.port - b.port; }
    captionRows.start.sort(portOrder);
    captionRows.end.sort(portOrder);
    fitCaptions();

    if (toRefocus && typeof toRefocus.focus === 'function') {
      toRefocus.focus();
    }
  }

  // Captions use the reader's own fonts, which differ in width. Condense only a
  // caption that would cross the edge of the full map. The others keep their
  // natural letters. Captions are hidden on narrow screens and in the crops.
  var CAPTION_EDGES = { start: 624, end: -164 };

  // Leave the path across the anatomy fixed. The outer segment has no
  // markers, so its endpoints can fan out in order without crossing.
  function placeColumn(rows, line) {
    if (!rows.length) return;
    var previous = -Infinity;
    var heights = rows.map(function (row) {
      previous = Math.max(row.port, previous + line * 2 + 2);
      return previous;
    });
    // Share the extra height between the two ends, allowing room above
    // the first baseline for the ascent of the reader's font.
    var last = rows.length - 1;
    var extra = heights[last] - rows[last].port;
    var shift = Math.min(extra / 2, Math.max(0, heights[0] - 40));
    rows.forEach(function (row, index) {
      var y = heights[index] - shift;
      row.leader.setAttribute('points', row.route + y);
      row.label.setAttribute('y', y - 3);
      row.status.setAttribute('y', y - 3 + line);
    });
  }

  function fitCaptions() {
    var line = 21;
    fitText(markersLayer.querySelectorAll('.callout-label, .callout-status'), function (caption) {
      // Read the font metrics in the same layout pass as the natural widths.
      line = Math.max(line, Math.ceil(caption.getBBox().height) + 1);
      var edge = CAPTION_EDGES[caption.getAttribute('text-anchor')];
      return Math.abs(edge - Number(caption.getAttribute('x')));
    });
    if (captionLine !== line) {
      placeColumn(captionRows.start, line);
      placeColumn(captionRows.end, line);
      captionLine = line;
    }
    fitController();
  }

  function fitController() {
    var box = loopRuntime.nodeBox;
    if (!box) return;
    var room = Number(box.getAttribute('width')) - 10;
    fitText(loopLayer.querySelectorAll('.ln-title, .ln-sub'), function () { return room; });
  }

  function fitText(nodes, available) {
    var captions = Array.prototype.filter.call(
      nodes,
      function (caption) {
        return typeof caption.getComputedTextLength === 'function';
      }
    );
    captions.forEach(function (caption) {
      caption.removeAttribute('textLength');
    });
    captions
      .map(function (caption) {
        var room = available(caption);
        return { caption: caption, room: room, wide: caption.getComputedTextLength() > room };
      })
      .forEach(function (measured) {
        if (measured.wide) {
          measured.caption.setAttribute('lengthAdjust', 'spacingAndGlyphs');
          measured.caption.setAttribute('textLength', measured.room);
        }
      });
  }

  function nowMs() {
    if (window.performance && typeof window.performance.now === 'function') {
      return window.performance.now();
    }
    return Date.now();
  }

  function scheduleLoopTimeout(fn, delayMs) {
    var tid = window.setTimeout(function () {
      var idx = loopRuntime.timeouts.indexOf(tid);
      if (idx !== -1) {
        loopRuntime.timeouts.splice(idx, 1);
      }
      fn();
    }, delayMs);
    loopRuntime.timeouts.push(tid);
    return tid;
  }

  function clearLoopAnimation() {
    if (loopRuntime.rafId !== null && typeof window.cancelAnimationFrame === 'function') {
      window.cancelAnimationFrame(loopRuntime.rafId);
    }
    loopRuntime.rafId = null;
    if (loopRuntime.nodeBox) {
      loopRuntime.nodeBox.classList.remove('flash');
    }
    loopRuntime.timeouts.forEach(function (tid) {
      window.clearTimeout(tid);
    });
    loopRuntime.timeouts = [];
    loopRuntime.packets.forEach(function (pk) {
      if (pk.g && pk.g.parentNode) {
        pk.g.parentNode.removeChild(pk.g);
      }
    });
    loopRuntime.packets = [];
    loopRuntime.ripples.forEach(function (rp) {
      if (rp.el && rp.el.parentNode) {
        rp.el.parentNode.removeChild(rp.el);
      }
    });
    loopRuntime.ripples = [];
  }

  function pointsToPathD(pts) {
    var parts = ['M ' + pts[0][0] + ' ' + pts[0][1]];
    for (var i = 1; i < pts.length; i += 1) {
      parts.push('L ' + pts[i][0] + ' ' + pts[i][1]);
    }
    return parts.join(' ');
  }

  var narrowStage = window.matchMedia ? window.matchMedia('(max-width: 640px)') : null;
  if (narrowStage && narrowStage.addEventListener) {
    narrowStage.addEventListener('change', renderLoopOverlay);
    narrowStage.addEventListener('change', renderInspector);
  }

  // Dock the controller beside the knee. Trim the final approach while
  // keeping each anatomical endpoint anchored to the selected figure.
  function dockController(route) {
    var left = route.node[0] < 0;
    var x = left ? 10 : 300;
    var y = route.node[1] + 22;
    var inputs = route.segments.filter(function (segment) { return segment.stage === 0; });
    var inputIndex = 0;
    var segments = route.segments.map(function (segment) {
      if (segment.branch_from) {
        return segment;
      }
      var points = segment.pts.slice();
      var inbound = segment.stage === 0;
      var outer = inbound === left;
      var offset = outer ? 57 : 93;
      if (inputs.length > 1) {
        // Keep the cue, belt and acoustic tracks in the same lateral order at the dock.
        offset = inbound ? 75 + (left ? 18 : -18) * inputIndex++ : (left ? 57 : 93);
        while (inbound && points.length > 2 && points[points.length - 2][1] >= y - 4) {
          points.splice(points.length - 2, 1);
        }
      }
      points[inbound ? points.length - 1 : 0] = [x + offset, y - 4];
      return Object.assign({}, segment, { pts: points });
    });
    return { node: [x, y, route.node[2], route.node[3]], segments: segments };
  }

  function routeForView(loopId) {
    var loop = loopById[loopId];
    if (!loop || !byId[loop.from].pos[state.view] || !byId[loop.to].pos[state.view]) {
      return null;
    }
    var chor = snapshot.loop_choreography;
    if (!chor || !chor.loops || !chor.loops[loopId]) {
      return null;
    }
    var byFig = chor.loops[loopId].by_figure;
    if (!byFig) {
      return null;
    }
    var figMap = byFig[state.figureId] || byFig.neutral;
    if (!figMap) {
      return null;
    }
    var propMap = figMap[state.proportionId] || figMap.standard;
    if (!propMap) {
      return null;
    }
    // Front-only sensors have no posterior coordinates.
    return propMap[state.view] || null;
  }

  function resolveRhythm(loopId) {
    var chor = snapshot.loop_choreography;
    return chor && chor.rhythm && chor.rhythm[loopId] ? chor.rhythm[loopId] : null;
  }

  /** The catalogue is English. A refusal comes from the localised simulator. */
  function showLoopText(element, catalogueText, refusal) {
    if (!element) return;
    element.textContent = refusal || catalogueText;
    if (refusal) {
      element.removeAttribute('lang');
      element.removeAttribute('translate');
    } else {
      element.lang = 'en';
      element.translate = false;
    }
  }

  function ensureStepperRhythmEl() {
    var existing = document.getElementById('stepper-rhythm');
    if (existing) {
      return existing;
    }
    if (!loopStepperEl) {
      return null;
    }
    var p = document.createElement('p');
    p.id = 'stepper-rhythm';
    p.className = 'stepper-rhythm';
    var meta =
      typeof loopStepperEl.querySelector === 'function'
        ? loopStepperEl.querySelector('.stepper-meta')
        : null;
    if (meta && typeof loopStepperEl.insertBefore === 'function') {
      loopStepperEl.insertBefore(p, meta);
    } else {
      loopStepperEl.appendChild(p);
    }
    return p;
  }

  // Keep the trace on the figure when the inspector is below the mobile viewport.
  var volume = null;

  function measurementId(loop) {
    return state.loopInputs[loop.id] || loop.from;
  }

  function chooseMeasurement(loop, id) {
    if (!loop || !loop.secondary_from || (id !== loop.from && id !== loop.secondary_from)) {
      return false;
    }
    state.loopInputs[loop.id] = id;
    return true;
  }

  function traceLabels(loop) {
    var outputs = byId[loop.to].short_label;
    if (loop.secondary_to) outputs += ' + ' + byId[loop.secondary_to].short_label;
    return [byId[measurementId(loop)].short_label, loop.decision_title, outputs];
  }

  function syncInputSelector(loop, blocked) {
    var input = trace.input;
    input.hidden = !loop || !loop.secondary_from;
    if (input.hidden) return;
    input.disabled = blocked;
    if (input.dataset.loop !== loop.id) {
      input.dataset.loop = loop.id;
      input.textContent = '';
      [loop.from, loop.secondary_from].forEach(function (id) {
        var option = document.createElement('option');
        option.value = id;
        option.textContent = "Ingresso · " + byId[id].short_label;
        input.appendChild(option);
      });
    }
    input.value = measurementId(loop);
  }

  function selectTracePhase(index) {
    if (state.activeLoopId && !resolveSimRefusal()) {
      activateLoop(state.activeLoopId, index, false);
    }
  }

  function syncVolume() {
    if (!volume) return;
    var loop = loopById[state.activeLoopId];
    var members = loop ? [measurementId(loop), loop.to, loop.secondary_to] : [];
    var blocked = Boolean(loop && resolveSimRefusal());
    volume.update({
      selected: state.selectedId,
      focusRequest: preview && preview.focusRequest,
      sites: snapshot.interfaces.filter(function (item) {
        return matchesFilters(item) || members.indexOf(item.id) >= 0;
      }).map(function (item) {
        return {
          id: item.id,
          label: item.short_label,
          output: item.direction === 'acts',
          route: members.indexOf(item.id) >= 0,
          refused: liveStatusFor(item.id) === 'refused',
        };
      }),
      controller: loop && loop.decision_title,
      onPhase: selectTracePhase,
      phases: loop && traceLabels(loop),
      phase: blocked ? 1 : state.loopStep,
      blocked: blocked,
      playing: state.loopPlaying && !blocked,
      reduced: state.reducedMotion,
      back: state.view === 'back',
      scale: state.scaleX,
      bpm: state.labSim ? state.labSim.breathBpm : 6,
    });
  }

  function mountVolumeSwitch(bar) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'volume-toggle';
    button.textContent = "Volume 3D";
    button.setAttribute('aria-pressed', 'false');
    var status = document.createElement('span');
    status.className = 'volume-error';
    status.setAttribute('role', 'status');
    status.hidden = true;
    var structures = new Map();
    function close(unavailable) {
      cancel();
      structures.clear();
      if (volume) volume.dispose();
      volume = null;
      button.textContent = "Volume 3D";
      button.setAttribute('aria-pressed', 'false');
      status.textContent = unavailable ? "La vista 3D non è disponibile. È attivo l’atlante 2D." : '';
      status.hidden = !unavailable;
      syncTrace();
    }
    async function open(event, structure) {
      if (structure && volume) {
        volume.showStructure(structure);
        return;
      }
      if (volume) {
        close(false);
        return;
      }
      var startY = window.scrollY;
      button.disabled = true;
      status.hidden = true;
      try {
        var module = await import('./sensory-volume.js');
        if (structure && structure.signal.aborted) return;
        volume = module.mountVolume(bodySvg.parentNode, function (id) {
          selectSite(id, false);
        }, function () {
          // The focused canvas or dialog control disappears with the viewer.
          var panel = bodySvg.parentNode.querySelector('.sensory-volume');
          var restore = panel && panel.contains(document.activeElement);
          close(true);
          if (restore) button.focus();
        }, structures);
        button.textContent = "Atlante 2D";
        button.setAttribute('aria-pressed', 'true');
        syncTrace();
        if (structure) {
          volume.showStructure(structure);
          return;
        }
        // A late import must not take focus or scroll back from another section.
        if (window.scrollY !== startY) return;
        if (document.activeElement !== document.body && document.activeElement !== button) return;
        var scene = bodySvg.parentNode.querySelector('.sensory-volume > .volume-scene');
        if (!scene) return;
        scene.scrollIntoView({ block: 'nearest', behavior: 'instant' });
        if (event.detail === 0) {
          scene.querySelector('canvas[tabindex]').focus({ preventScroll: true });
        }
      } catch {
        close(true);
      } finally {
        button.disabled = false;
      }
    }
    button.addEventListener('click', function (event) { open(event); });
    bar.appendChild(button);
    bar.appendChild(status);
    var pending;
    function cancel() {
      if (pending) pending.abort();
    }
    async function follow() {
      cancel();
      var hash = window.location.hash;
      status.hidden = true;
      if (!/^#structure(?:\/|$)/.test(hash)) return;
      pending = new AbortController();
      var signal = pending.signal;
      for (var action of ['pointerdown', 'input', 'change', 'keydown', 'click'])
        window.addEventListener(action, cancel, { capture: true, signal: signal });
      try {
        var anatomy = await import('./sensory-thorax.js');
        var request = await anatomy.loadStructure(hash, signal, structures);
        if (signal.aborted || hash !== location.hash) return;
        if (request) return open(null, request);
        status.textContent = anatomy.structureNotice(hash);
      } catch {
        if (signal.aborted) return;
        status.textContent = "Riferimento anatomico non disponibile. La vista resta invariata.";
      }
      status.hidden = false;
      status.scrollIntoView({ block: 'nearest' });
    }
    window.addEventListener('hashchange', follow);
    window.addEventListener('pagehide', cancel);
    if (window.location) follow();
  }

  var trace = null;
  // Only the controls can wrap. Measuring them keeps the SVG out of the resize loop.
  function observeMapTools(bar) {
    if (typeof ResizeObserver !== 'function') return;
    var card = bar.parentElement;
    var header = card.querySelector('.stage-head');
    var observer = new ResizeObserver(function () {
      var space = bar.getBoundingClientRect().bottom - card.getBoundingClientRect().top;
      bodySvg.setAttribute('data-map-tools', String(Math.ceil(space)));
    });
    observer.observe(bar);
    if (header) observer.observe(header);
  }

  function mountTrace() {
    if (!bodySvg || !bodySvg.parentNode) {
      return;
    }
    var bar = document.createElement('div');
    bar.className = 'atlas-trace';
    mountVolumeSwitch(bar);
    var selector = document.createElement('select');
    selector.setAttribute('aria-label', "Segui un circuito di retroazione");
    selector.id = 'atlas-pathway';
    var empty = document.createElement('option');
    empty.value = '';
    empty.textContent = "Esplora i percorsi del segnale";
    selector.appendChild(empty);
    snapshot.loops.forEach(function (loop) {
      var option = document.createElement('option');
      option.value = loop.id;
      option.textContent = loop.name;
      selector.appendChild(option);
    });
    selector.addEventListener('change', function () {
      if (selector.value) {
        activateLoop(selector.value, 0, true);
      } else {
        clearActiveLoop();
      }
    });
    bar.appendChild(selector);
    var input = document.createElement('select');
    input.id = 'atlas-input';
    input.setAttribute('aria-label', "Ingresso di misura illustrativo");
    input.addEventListener('change', function () {
      var loop = loopById[state.activeLoopId];
      if (resolveSimRefusal() || !chooseMeasurement(loop, input.value)) return;
      state.selectedId = input.value;
      activateLoop(loop.id, 0, state.loopPlaying);
    });
    bar.appendChild(input);
    var caption = document.createElement('span');
    caption.className = 'trace-caption';
    caption.setAttribute('role', 'status');
    bar.appendChild(caption);
    var phases = document.createElement('div');
    phases.className = 'trace-steps';
    phases.setAttribute('role', 'group');
    phases.setAttribute('aria-label', "Percorso del segnale");
    var steps = ["Misura il segnale", "Decidi", "Agisci"].map(function (label, index) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'trace-phase';
      button.setAttribute('data-phase', index);
      button.addEventListener('click', function () {
        selectTracePhase(index);
      });
      phases.appendChild(button);
      return { button: button, label: label };
    });
    var play = document.createElement('button');
    play.type = 'button';
    play.className = 'trace-play';
    play.addEventListener('click', function () {
      loopPlayBtn.click();
    });
    bar.appendChild(play);
    bar.appendChild(phases);
    bodySvg.parentNode.parentNode.insertBefore(bar, bodySvg.parentNode);
    observeMapTools(bar);
    trace = { selector: selector, input: input, steps: steps, caption: caption, play: play };
    syncTrace();
  }

  function syncTrace() {
    syncVolume();
    if (!trace) {
      return;
    }
    var loop = loopById[state.activeLoopId];
    var blocked = Boolean(loop && resolveSimRefusal());
    var phase = blocked ? 1 : state.loopStep;
    bodySvg.setAttribute('data-phase', loop ? String(phase) : 'none');
    bodySvg.setAttribute('data-blocked', blocked ? 'yes' : 'no');
    trace.selector.value = state.activeLoopId || '';
    syncInputSelector(loop, blocked);
    var frontOnly = loop && !volume && !routeForView(loop.id);
    trace.caption.hidden = Boolean(loop && !blocked && !frontOnly);
    trace.caption.textContent = blocked
      ? "Uscita bloccata"
      : frontOnly ? "Visualizza questo percorso di fronte" : "Flusso del segnale a scopo illustrativo";
    trace.play.hidden = !loop || blocked || state.reducedMotion;
    trace.play.textContent = state.loopPlaying ? "Pausa" : "Riproduci";
    trace.play.setAttribute('aria-label', state.loopPlaying ? "Metti in pausa il percorso" : "Riproduci il percorso");
    if (!loop) {
      trace.steps.forEach(function (step) { step.button.hidden = true; });
      return;
    }
    var labels = traceLabels(loop);
    trace.steps.forEach(function (step, index) {
      step.button.hidden = blocked;
      step.button.textContent = labels[index];
      step.button.setAttribute('aria-label', step.label + ' · ' + labels[index]);
      step.button.setAttribute('aria-pressed', phase === index ? 'true' : 'false');
    });
  }

  function applyStageHighlight(stageIdx) {
    state.loopStep = stageIdx;
    syncTrace();
    loopRuntime.segDoms.forEach(function (entry) {
      var active =
        (entry === loopRuntime.measSeg && (stageIdx === 0 || stageIdx === 1)) ||
        (entry.seg.stage === 2 && stageIdx === 2);
      if (entry.el && entry.el.classList) {
        entry.el.classList.toggle('is-active', active);
      }
    });
    if (loopRuntime.nodeBox && loopRuntime.nodeBox.classList) {
      loopRuntime.nodeBox.classList.toggle('is-active', stageIdx === 1);
    }
    var activeLoop = state.activeLoopId ? loopById[state.activeLoopId] : null;
    if (activeLoop) {
      document.querySelectorAll('.step-tab').forEach(function (tb) {
        tb.setAttribute(
          'aria-pressed',
          Number(tb.getAttribute('data-step')) === stageIdx ? 'true' : 'false'
        );
      });
      if (stepperTextEl) {
        stepperTextEl.textContent = activeLoop.steps[stageIdx];
      }
    }
  }

  function flashDecisionNode() {
    var box = loopRuntime.nodeBox;
    if (!box || !box.classList) {
      return;
    }
    box.classList.add('flash');
    scheduleLoopTimeout(function () {
      if (box.classList) {
        box.classList.remove('flash');
      }
    }, 240);
  }

  function spawnRipple(pt, kindKey) {
    if (!pt || state.reducedMotion) {
      return;
    }
    var cls =
      kindKey === 'secondary' ? 'rp rp-sec' : kindKey === 'act' ? 'rp rp-act' : 'rp rp-meas';
    var circle = svgEl('circle', {
      class: cls,
      cx: pt.x.toFixed(1),
      cy: pt.y.toFixed(1),
      r: '4',
      opacity: '0.85',
    });
    loopLayer.appendChild(circle);
    loopRuntime.ripples.push({ el: circle, startTs: nowMs(), dur: 460 });
  }

  function spawnPacket(segEntry, durationMs, initialOffsetMs, onArrive) {
    if (!segEntry || !segEntry.el || state.reducedMotion) {
      return;
    }
    var kind = segEntry.seg.kind;
    var kindCls =
      kind === 'secondary' ? 'pk-sec' : kind === 'act' ? 'pk-act' : 'pk-meas';
    var g = svgEl('g', { class: 'pk ' + kindCls });
    if (segEntry.source) g.setAttribute('data-source', segEntry.source);
    var radii = [5, 3.6, 2.6, 1.7];
    var dots = [];
    for (var i = 0; i < radii.length; i += 1) {
      var dot = svgEl('circle', {
        class: 'pk-dot pk-' + i,
        cx: segEntry.startPt[0],
        cy: segEntry.startPt[1],
        r: String(radii[i]),
        opacity: i === 0 && initialOffsetMs > 0 ? '0.9' : '0',
      });
      g.appendChild(dot);
      dots.push(dot);
    }
    loopLayer.appendChild(g);
    loopRuntime.packets.push({
      g: g,
      dots: dots,
      segEntry: segEntry,
      startTs: nowMs() - (initialOffsetMs || 0),
      dur: durationMs,
      onArrive: onArrive || null,
      arrived: false,
    });
  }

  function dispatchActBurst(loopId, rhythm) {
    if (!state.loopPlaying || state.reducedMotion || state.activeLoopId !== loopId) {
      return;
    }
    applyStageHighlight(1);
    flashDecisionNode();
    var pulses = rhythm && rhythm.pulses ? rhythm.pulses : {};
    var actKind = pulses.act || 'cue';
    var latency = typeof pulses.latency_ms === 'number' ? pulses.latency_ms : 60;
    var actSegs = loopRuntime.actSegs;

    function fireOnePass(passDur) {
      if (!state.loopPlaying || state.reducedMotion || state.activeLoopId !== loopId) {
        return;
      }
      applyStageHighlight(2);
      actSegs.forEach(function (entry) {
        var stagger = entry.seg.branch_from ? 240 : 0;
        var launch = function () {
          if (!state.loopPlaying || state.reducedMotion || state.activeLoopId !== loopId) {
            return;
          }
          spawnPacket(entry, passDur, 0, function () {
            if (typeof entry.el.getPointAtLength === 'function') {
              spawnRipple(entry.el.getPointAtLength(entry.len), entry.seg.kind);
            }
          });
        };
        if (stagger > 0) {
          scheduleLoopTimeout(launch, stagger);
        } else {
          launch();
        }
      });
    }

    if (actKind === 'burst-pair') {
      var gap = typeof pulses.burst_gap_ms === 'number' ? pulses.burst_gap_ms : 140;
      scheduleLoopTimeout(function () {
        fireOnePass(520);
      }, latency);
      scheduleLoopTimeout(function () {
        fireOnePass(520);
      }, latency + gap);
    } else if (actKind === 'gamma-train') {
      var count = typeof pulses.train === 'number' ? pulses.train : 5;
      var tGap = typeof pulses.train_gap_ms === 'number' ? pulses.train_gap_ms : 90;
      for (var k = 0; k < count; k += 1) {
        (function (idx) {
          scheduleLoopTimeout(function () {
            fireOnePass(480);
          }, latency + idx * tGap);
        })(k);
      }
    } else {
      scheduleLoopTimeout(function () {
        fireOnePass(actKind === 'ramp' ? 880 : 720);
      }, latency);
    }
  }

  function spawnMeasureBeat(loopId, rhythm, initialOffsetMs) {
    if (!loopRuntime.measSeg || !state.loopPlaying || state.reducedMotion) {
      return;
    }
    loopRuntime.beatCount += 1;
    var beatNum = loopRuntime.beatCount;
    var pulses = rhythm && rhythm.pulses ? rhythm.pulses : {};
    var decideEvery = typeof pulses.decide_every === 'number' ? pulses.decide_every : 0;
    var shouldDecide =
      decideEvery === 1 || (decideEvery > 1 && (beatNum === 1 || beatNum % decideEvery === 0));
    applyStageHighlight(0);
    spawnPacket(loopRuntime.measSeg, 640, initialOffsetMs || 0, function () {
      if (shouldDecide) {
        dispatchActBurst(loopId, rhythm);
      } else {
        flashDecisionNode();
      }
    });
  }

  function resolveSimRefusal() {
    var scenario = state.surface === 'app' && snapshot.live_scenarios[state.scenario];
    var loop = loopById[state.activeLoopId];
    if (!loop) {
      return null;
    }
    if (scenario && scenario.refused) {
      var refused = [loop.from, loop.to, loop.secondary_from, loop.secondary_to].find(function (id) {
        return id && Object.prototype.hasOwnProperty.call(scenario.refused, id);
      });
      if (refused) {
        return scenario.refused[refused];
      }
    }
    var sim = state.labSim;
    if (!sim || !sim.enabled) {
      return null;
    }
    var simCfg = snapshot.lab && snapshot.lab.loop_simulator ? snapshot.lab.loop_simulator : null;
    var qGate = simCfg && typeof simCfg.quality_admit_threshold === 'number'
      ? simCfg.quality_admit_threshold
      : 0.55;
    if (sim.a2dpWireless && loop.routing_tier === 'tier1_sub_cycle_phase_lock') {
      return (
        "RIFIUTATO (bluetooth_a2dp_refused) · Il livello 1 blocca il Bluetooth A2DP anche con bassa latenza."
      );
    }
    if (typeof sim.quality === 'number' && sim.quality < qGate) {
      return (
        "RIFIUTATO (quality_below_gate) · qualità simulata {quality}% < {threshold}%.".replace("{quality}", Math.round(sim.quality * 100)).replace("{threshold}", Math.round(qGate * 100))
      );
    }
    return null;
  }

  function startLoopAnimation(loopId) {
    clearLoopAnimation();
    if (state.reducedMotion || !state.loopPlaying || !loopRuntime.measSeg || resolveSimRefusal()) {
      return;
    }
    var rhythm = resolveRhythm(loopId);
    var pulses = rhythm && rhythm.pulses ? rhythm.pulses : {};
    var t0 = nowMs();
    loopRuntime.startTs = t0;
    loopRuntime.beatCount = 0;
    loopRuntime.nextRsaDecideAt = t0 + 900;

    spawnMeasureBeat(loopId, rhythm, 90);
    var firstDelay =
      typeof pulses.measure_every_ms === 'number' ? pulses.measure_every_ms : 900;
    loopRuntime.nextMeasAt = t0 + firstDelay;

    var baseOpacities = [1.0, 0.72, 0.45, 0.22];

    function stepFrame(ts) {
      if (!state.loopPlaying || state.reducedMotion || state.activeLoopId !== loopId) {
        loopRuntime.rafId = null;
        return;
      }
      if (document.hidden) {
        loopRuntime.rafId = null;
        return;
      }

      if (ts >= loopRuntime.nextMeasAt) {
        spawnMeasureBeat(loopId, rhythm, 0);
        var bpmScale =
          state.labSim && state.labSim.enabled && state.labSim.breathBpm > 0
            ? 6.0 / state.labSim.breathBpm
            : 1.0;
        if (loopId === 'rsa-01hz') {
          var minMs = typeof pulses.beat_ms_min === 'number' ? pulses.beat_ms_min : 760;
          var maxMs = typeof pulses.beat_ms_max === 'number' ? pulses.beat_ms_max : 1080;
          var mid = (minMs + maxMs) / 2;
          var amp = (maxMs - minMs) / 2;
          var rsaPeriod = Math.max(4000, Math.round(10000 * bpmScale));
          var phase = ((ts - loopRuntime.startTs) % rsaPeriod) / rsaPeriod;
          loopRuntime.nextMeasAt = ts + mid - amp * Math.cos(phase * Math.PI * 2);
        } else {
          var stepMs =
            typeof pulses.measure_every_ms === 'number' ? pulses.measure_every_ms : 1200;
          var mult = loopId === 'breath-pacer' ? bpmScale : 1.0;
          loopRuntime.nextMeasAt = ts + Math.round(stepMs * mult);
        }
      }

      if (loopId === 'rsa-01hz' && ts >= loopRuntime.nextRsaDecideAt) {
        dispatchActBurst(loopId, rhythm);
        var decMs = typeof pulses.decide_every_ms === 'number' ? pulses.decide_every_ms : 5000;
        loopRuntime.nextRsaDecideAt = ts + decMs;
      }

      var keptPackets = [];
      for (var p = 0; p < loopRuntime.packets.length; p += 1) {
        var pk = loopRuntime.packets[p];
        var u = (ts - pk.startTs) / pk.dur;
        if (u >= 1 && !pk.arrived) {
          pk.arrived = true;
          if (pk.onArrive) {
            pk.onArrive();
          }
        }
        if (u >= 1.16) {
          if (pk.g && pk.g.parentNode) {
            pk.g.parentNode.removeChild(pk.g);
          }
          continue;
        }
        var elPath = pk.segEntry.el;
        var hasGeom = typeof elPath.getPointAtLength === 'function' && pk.segEntry.len > 0;
        for (var d = 0; d < pk.dots.length; d += 1) {
          var du = u - d * 0.038;
          var dot = pk.dots[d];
          if (du <= 0 || du >= 1) {
            dot.setAttribute('opacity', '0');
            continue;
          }
          var edge = Math.min(1, du / 0.06, (1 - du) / 0.08);
          var op = Math.max(0, Math.min(1, baseOpacities[d] * edge));
          if (hasGeom) {
            var pt = elPath.getPointAtLength(du * pk.segEntry.len);
            dot.setAttribute('cx', pt.x.toFixed(1));
            dot.setAttribute('cy', pt.y.toFixed(1));
          }
          dot.setAttribute('opacity', op.toFixed(3));
        }
        keptPackets.push(pk);
      }
      loopRuntime.packets = keptPackets;

      var keptRipples = [];
      for (var r = 0; r < loopRuntime.ripples.length; r += 1) {
        var rp = loopRuntime.ripples[r];
        var ru = Math.max(0, (ts - rp.startTs) / rp.dur);
        if (ru >= 1) {
          if (rp.el && rp.el.parentNode) {
            rp.el.parentNode.removeChild(rp.el);
          }
          continue;
        }
        rp.el.setAttribute('r', (4 + ru * 16).toFixed(1));
        rp.el.setAttribute('opacity', ((1 - ru) * 0.82).toFixed(3));
        keptRipples.push(rp);
      }
      loopRuntime.ripples = keptRipples;

      if (typeof window.requestAnimationFrame === 'function') {
        loopRuntime.rafId = window.requestAnimationFrame(stepFrame);
      }
    }

    if (typeof window.requestAnimationFrame === 'function') {
      loopRuntime.rafId = window.requestAnimationFrame(stepFrame);
    }
  }

  function renderLoopOverlay() {
    clearLoopAnimation();
    loopTracksLayer.textContent = '';
    loopLayer.textContent = '';
    loopRuntime.nodeBox = null;
    loopRuntime.segDoms = [];
    loopRuntime.measSeg = null;
    loopRuntime.actSegs = [];

    var route = routeForView(state.activeLoopId);
    if (state.loopPlaying && !route) stopAutoStep();
    syncTrace();
    var isLoopActive = Boolean(route);
    if (bodySvg) {
      if (bodySvg.classList) {
        bodySvg.classList.toggle('loop-on', isLoopActive);
      }
      bodySvg.setAttribute('data-loop-active', isLoopActive ? '1' : '0');
    }
    if (
      window.FLUCTARA_ANATOMY_CONTROLLER &&
      typeof window.FLUCTARA_ANATOMY_CONTROLLER.syncViewBox === 'function'
    ) {
      window.FLUCTARA_ANATOMY_CONTROLLER.syncViewBox();
    }

    if (!route) return;
    var loop = loopById[state.activeLoopId];
    var routeState = narrowStage && narrowStage.matches ? dockController(route) : route;

    var simRefusal = resolveSimRefusal();
    if (simRefusal) {
      state.loopStep = 1;
      stopAutoStep();
    }
    var step = state.loopStep;
    var inputIds = [loop.from, loop.secondary_from];
    var inputIndex = 0;
    routeState.segments.forEach(function (seg) {
      var source = seg.stage === 0 ? inputIds[inputIndex++] : null;
      var selected = source === measurementId(loop);
      var d = pointsToPathD(seg.pts);
      loopTracksLayer.appendChild(svgEl('path', { class: 'lt-bg', d: d }));
      var active =
        (selected && (step === 0 || step === 1)) || (seg.stage === 2 && step === 2);
      var tr = svgEl('path', {
        class: 'lt lt-' + seg.kind + (active ? ' is-active' : ''),
        d: d,
        'data-stage': seg.stage,
        'data-kind': seg.kind,
      });
      if (source) {
        tr.setAttribute('data-source', source);
        tr.setAttribute('data-selected', String(selected));
      }
      if (seg.arrow) {
        tr.setAttribute('marker-end', 'url(#loop-arrow)');
      }
      loopTracksLayer.appendChild(tr);
      var len = typeof tr.getTotalLength === 'function' ? tr.getTotalLength() : 100;
      var entry = { seg: seg, el: tr, len: len, startPt: seg.pts[0], source: source };
      loopRuntime.segDoms.push(entry);
      if (selected) {
        loopRuntime.measSeg = entry;
      } else if (seg.stage === 2) {
        loopRuntime.actSegs.push(entry);
      }
    });

    var node = routeState.node;
    var bx = node[0];
    var by = node[1];
    var boxW = node[2];
    var boxH = node[3];
    var nodeGroup = svgEl('g', { class: 'loop-node', 'data-loop-id': state.activeLoopId });
    var boxEl = svgEl('rect', {
      class: 'ln-box' + (simRefusal ? ' is-refused' : step === 1 ? ' is-active' : ''),
      x: bx,
      y: by,
      width: boxW,
      height: boxH,
      rx: '6',
    });
    nodeGroup.appendChild(boxEl);
    loopRuntime.nodeBox = boxEl;

    var t1 = svgEl('text', { class: 'ln-title', x: bx + boxW / 2, y: by + 18 });
    t1.textContent = loop.decision_title;
    nodeGroup.appendChild(t1);

    var t2 = svgEl('text', { class: 'ln-sub', x: bx + boxW / 2, y: by + 33 });
    t2.textContent = simRefusal ? "USCITA BLOCCATA" : loop.decision_sub;
    nodeGroup.appendChild(t2);
    loopLayer.appendChild(nodeGroup);
    fitController();

    if (state.loopPlaying && !state.reducedMotion && !simRefusal) {
      startLoopAnimation(state.activeLoopId);
    }
  }

  function drawIllustrativeWave(item, liveState) {
    if (!waveCanvas || !waveCanvas.getContext) {
      return;
    }
    var ctx = waveCanvas.getContext('2d');
    if (!ctx) {
      return;
    }
    // Sample in display space, including on narrow, high-density screens.
    var w = waveCanvas.clientWidth || 460;
    var h = waveCanvas.clientHeight || 54;
    var scale = Math.min(3, Math.max(1, window.devicePixelRatio || 1));
    if (waveCanvas.width !== Math.round(w * scale)) waveCanvas.width = Math.round(w * scale);
    if (waveCanvas.height !== Math.round(h * scale)) waveCanvas.height = Math.round(h * scale);
    ctx.setTransform(waveCanvas.width / w, 0, 0, waveCanvas.height / h, 0, 0);
    ctx.lineJoin = 'round';
    ctx.clearRect(0, 0, w, h);

    var cs = window.getComputedStyle ? window.getComputedStyle(document.documentElement) : null;
    function readVar(name, fallback) {
      var val = cs ? cs.getPropertyValue(name).trim() : '';
      return val || fallback;
    }

    var simRefusal = resolveSimRefusal();
    var simActive = Boolean(state.labSim && state.labSim.enabled && state.activeLoopId);
    var effectiveRefused = liveState === 'refused' || Boolean(simRefusal);
    var ink =
      effectiveRefused
        ? readVar('--state-refused', '#ff6b7a')
        : item.direction === 'acts'
          ? readVar('--dir-act', '#ffbd72')
          : item.status === 'simulated' || liveState === 'simulated'
            ? readVar('--state-simulated', '#c4a7ff')
            : readVar('--dir-measure', '#54dcee');
    var axis = readVar('--border-subtle', 'rgba(149, 213, 221, 0.2)');

    ctx.strokeStyle = axis;
    ctx.globalAlpha = 0.48;
    ctx.lineWidth = 1 / scale;
    ctx.beginPath();
    for (var i = 1; i < 16; i++) {
      var gridX = (w * i) / 16;
      ctx.moveTo(gridX, 0);
      ctx.lineTo(gridX, h);
    }
    for (var j = 1; j < 4; j += 2) {
      ctx.moveTo(0, (h * j) / 4);
      ctx.lineTo(w, (h * j) / 4);
    }
    ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, h / 2);
    ctx.lineTo(w, h / 2);
    ctx.stroke();

    var waveLabel = document.getElementById('wave-label');
    var waveStamp = document.getElementById('wave-stamp');
    if (waveLabel) {
      waveLabel.textContent = item.modality + " · andamento schematico";
    }
    if (waveStamp) {
      waveStamp.textContent =
        effectiveRefused
          ? "RIFIUTATO · tracciato piatto"
          : simActive
            ? "Simulazione interattiva senza telemetria in tempo reale"
            : "Schema illustrativo (nessuna misurazione)";
    }

    ctx.strokeStyle = ink;
    ctx.lineWidth = 1.8;
    ctx.beginPath();

    var freqScale =
      simActive && state.labSim.breathBpm > 0 ? state.labSim.breathBpm / 6.0 : 1.0;
    var ampScale = simActive ? 0.35 + 0.65 * state.labSim.quality : 1.0;
    var noiseAmt = simActive ? state.labSim.noise : 0;

    for (var x = 0; x <= w; x += 0.5) {
      var rawT = x / w;
      var t = simActive ? (rawT * freqScale) % 1 : rawT;
      var y = 0;
      if (effectiveRefused) {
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
      } else if (item.wave_kind === 'pupil') {
        y =
          -0.48 * Math.exp(-Math.pow((t - 0.32) / 0.14, 2)) +
          0.22 * Math.sin(t * Math.PI * 4) +
          0.12;
      } else if (item.wave_kind === 'semg') {
        var burst = Math.exp(-Math.pow((t - 0.45) / 0.14, 2));
        y = (0.12 + 0.72 * burst) * Math.sin(t * Math.PI * 64) * Math.cos(t * Math.PI * 23);
      } else if (item.wave_kind === 'capno') {
        var cph = (t * 3) % 1;
        y =
          cph < 0.18
            ? 0.45
            : cph < 0.28
              ? 0.45 - ((cph - 0.18) / 0.1) * 0.95
              : cph < 0.78
                ? -0.5 - ((cph - 0.28) / 0.5) * 0.14
                : -0.64 + ((cph - 0.78) / 0.22) * 1.09;
      } else if (item.wave_kind === 'scg') {
        var sph = (t * 4) % 1;
        y =
          0.76 *
            Math.exp(-Math.pow((sph - 0.26) / 0.05, 2)) *
            Math.sin((sph - 0.26) * Math.PI * 36) +
          0.32 *
            Math.exp(-Math.pow((sph - 0.62) / 0.06, 2)) *
            Math.sin((sph - 0.62) * Math.PI * 28);
      } else if (item.wave_kind === 'egg') {
        y = 0.62 * Math.sin(t * Math.PI * 6 - 0.4) + 0.14 * Math.sin(t * Math.PI * 12);
      } else if (item.wave_kind === 'cop') {
        y = 0.46 * Math.sin(t * Math.PI * 5) + 0.28 * Math.cos(t * Math.PI * 9 + 0.6);
      } else if (item.wave_kind === 'bcg') {
        var bph = (t * 4) % 1;
        y =
          (0.68 * Math.exp(-Math.pow((bph - 0.3) / 0.045, 2)) -
            0.42 * Math.exp(-Math.pow((bph - 0.22) / 0.04, 2)) -
            0.35 * Math.exp(-Math.pow((bph - 0.39) / 0.045, 2))) *
            -1 +
          0.16 * Math.sin(t * Math.PI * 2);
      } else {
        y = 0.38 * Math.sin(t * Math.PI * 3) + 0.14 * Math.cos(t * Math.PI * 7);
      }
      if (!effectiveRefused && simActive) {
        var ripple =
          noiseAmt *
          0.45 *
          (Math.sin(rawT * Math.PI * 73) * 0.6 + Math.cos(rawT * Math.PI * 131) * 0.4);
        y = Math.max(-1, Math.min(1, y * ampScale + ripple));
      }
      var py = h / 2 + y * (h * 0.42);
      if (x === 0) {
        ctx.moveTo(x, py);
      } else {
        ctx.lineTo(x, py);
      }
    }
    ctx.stroke();
    if (!effectiveRefused) {
      ctx.lineTo(w, h / 2);
      ctx.lineTo(0, h / 2);
      var wash = ctx.createLinearGradient(0, 0, 0, h);
      wash.addColorStop(0, ink);
      wash.addColorStop(0.5, 'transparent');
      wash.addColorStop(1, ink);
      ctx.globalAlpha = 0.28;
      ctx.fillStyle = wash;
      ctx.fill();
      ctx.globalAlpha = 1;
    }
  }

  // A site can list more devices than a phone screen holds. The first ones stay
  // in view, the others open on request and stay open for that site.
  var PHONE_DEVICE_ROWS = 5;
  var openDeviceFold = '';

  function foldDevices(listEl, count, siteId) {
    var holder = document.createElement('li');
    holder.className = 'device-more';
    var fold = document.createElement('details');
    fold.className = 'mobile-fold';
    fold.open = openDeviceFold === siteId;
    fold.addEventListener('toggle', function () {
      openDeviceFold = fold.open ? siteId : '';
    });
    var summary = document.createElement('summary');
    summary.className = 'mobile-fold-summary';
    summary.textContent = "Mostra altri dispositivi ({count})".replace("{count}", count);
    var rest = document.createElement('ul');
    rest.className = 'device-list';
    fold.appendChild(summary);
    fold.appendChild(rest);
    holder.appendChild(fold);
    listEl.appendChild(holder);
    return rest;
  }

  function renderInspector() {
    var item = byId[state.selectedId] || byExtId[state.selectedId] || snapshot.interfaces[0];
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
    dirPill.textContent = item.direction === 'measures' ? "● Misura (ingresso)" : "◆ Agisce (uscita)";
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
          ? "✕ In diretta – Rifiutato"
          : liveState === 'active'
            ? "● In diretta – Attivo"
            : liveState === 'simulated'
              ? "◈ In diretta – Simulato"
              : "○ In diretta – Inattivo";
      badges.appendChild(lp);
    }

    document.getElementById('insp-title').textContent = item.modality;
    document.getElementById('insp-site').textContent =
      "Sede sul corpo – {site} · Viste – {views}".replace("{site}", item.site).replace("{views}", item.views.map((name) => viewNames[name]).join(' / '));
    document.getElementById('insp-desc').textContent = item.summary;

    var devEl = document.getElementById('insp-devices');
    devEl.textContent = '';
    var statusBadgeMap = {
      works_today: ['s-works', snapshot.status_labels.works_today.glyph + ' ' + snapshot.status_labels.works_today.label],
      partial: ['s-partial', "◐ Parziale"],
      simulated: ['s-sim', "◈ Simulato"],
      planned: ['s-planned', "○ In programma"],
    };

    var visibleDevices = devicesForActiveFilter(item);
    var listToRender = visibleDevices.length > 0 ? visibleDevices : item.devices;

    var folded = narrowStage && narrowStage.matches && listToRender.length > PHONE_DEVICE_ROWS + 1;
    var rowsEl = devEl;
    listToRender.forEach(function (dev, index) {
      if (folded && index === PHONE_DEVICE_ROWS) {
        rowsEl = foldDevices(devEl, listToRender.length - index, item.id);
      }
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
      var entry = statusBadgeMap[dev.public_status] || ['s-planned', "○ In programma"];
      st.className = 'device-cat-status ' + entry[0];
      var meta = snapshot.status_labels[dev.public_status];
      var extra = dev.status_plain && (!meta || dev.status_plain !== meta.label);
      var repeatsLabel = extra && meta &&
        dev.status_plain.toLowerCase().indexOf(meta.label.toLowerCase() + ' · ') === 0;
      st.textContent = repeatsLabel
        ? meta.glyph + ' ' + dev.status_plain
        : extra ? entry[1] + ' · ' + dev.status_plain : entry[1];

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
        sum.textContent = "Identificatori tecnici";
        var code = document.createElement('code');
        code.textContent = dev.technical_detail;
        tech.appendChild(sum);
        tech.appendChild(code);
        li.appendChild(tech);
      }
      rowsEl.appendChild(li);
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
          activateLoop(loop.id, 0, !state.reducedMotion);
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
      var simRefusalText = resolveSimRefusal();
      document.querySelectorAll('.step-tab').forEach(function (tb) {
        tb.disabled = Boolean(simRefusalText);
        tb.setAttribute(
          'aria-pressed',
          Number(tb.getAttribute('data-step')) === state.loopStep ? 'true' : 'false'
        );
      });
      showLoopText(
        stepperTextEl,
        active.steps[state.loopStep],
        simRefusalText && "Porta decisionale chiusa. Uscita arrestata."
      );
      showLoopText(stepperGateEl, active.gate, simRefusalText);
      var rhythm = resolveRhythm(active.id);
      showLoopText(ensureStepperRhythmEl(), (rhythm && rhythm.caption) || '', null);
      if (loopPlayBtn) {
        loopPlayBtn.disabled = Boolean(simRefusalText);
        var playing = Boolean(state.loopPlaying && !state.reducedMotion && !simRefusalText);
        loopPlayBtn.setAttribute('aria-pressed', playing ? 'true' : 'false');
        loopPlayBtn.textContent = playing ? "Pausa" : "Riproduci";
      }
    }
  }

  function activateLoop(loopId, stepIdx, autoPlay) {
    clearLoopAnimation();
    state.activeLoopId = loopId;
    state.loopStep = stepIdx;
    state.loopPlaying = Boolean(autoPlay && !state.reducedMotion);
    var loop = loopById[loopId];
    if (loop && !routeForView(loopId)) {
      setBodyView('front');
    }
    if (loop) {
      if (stepIdx === 0) {
        chooseMeasurement(loop, state.selectedId);
        state.selectedId = measurementId(loop);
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
    clearLoopAnimation();
    state.loopPlaying = false;
    if (loopPlayBtn) {
      loopPlayBtn.setAttribute('aria-pressed', 'false');
      loopPlayBtn.textContent = "Riproduci";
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
      c2.textContent = item.direction === 'measures' ? "● Misura" : "◆ Agisce";

      var c3 = document.createElement('td');
      c3.textContent = item.modality;

      var c4 = document.createElement('td');
      var rowDevices = devicesForActiveFilter(item);
      var link = document.createElement('a');
      link.href = inventoryPaths[item.id] || "/it/sensory/devices/#site-" + item.id;
      var total = item.devices.length;
      link.textContent = "Percorsi: {routes}".replace("{routes}", total);
      link.addEventListener('click', function (event) {
        event.stopPropagation();
      });
      c4.appendChild(link);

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
        // The directory link owns its own keyboard activation.
        if (event.target !== tr) return;
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          selectSite(item.id);
          // Selection rebuilds the table. Keep the keyboard on the replacement row.
          var selected = tbodyEl.querySelector('tr.is-selected');
          if (selected) selected.focus({ preventScroll: true });
        }
      });
      tbodyEl.appendChild(tr);
    });

    if (visibleCountEl) {
      visibleCountEl.textContent =
        "Interfacce visualizzate: {visible} su {total}".replace("{visible}", shown).replace("{total}", snapshot.interfaces.length);
    }
  }

  // A catalogue route is a reference association, never a personal placement.
  var preview = null;

  function setMapFilters(direction, status) {
    state.dirFilter = direction;
    state.statusFilter = status;
    document.querySelectorAll('[data-dir]').forEach(function (button) {
      button.setAttribute('aria-pressed', String(button.dataset.dir === direction));
    });
    document.querySelectorAll('[data-status]').forEach(function (button) {
      button.setAttribute('aria-pressed', String(button.dataset.status === status));
    });
  }

  function labelPathways(siteId) {
    var count = 0;
    Array.from(trace.selector.options).forEach(function (option) {
      var loop = loopById[option.value];
      if (!loop) return;
      var match = siteId && usesSite(loop, siteId);
      if (match) count += 1;
      var text = loop.name + (match ? " · Questa parte del corpo" : '');
      if (option.textContent !== text) option.textContent = text;
    });
    return count;
  }

  function syncPreview() {
    if (!preview) return;
    preview.bar.querySelectorAll('[data-preview-site]').forEach(function (button) {
      button.setAttribute('aria-pressed', String(button.dataset.previewSite === state.selectedId));
    });
    var adjusted = state.dirFilter !== preview.direction || state.statusFilter !== preview.status;
    var onSite = preview.sites.indexOf(state.selectedId) >= 0;
    var count = labelPathways(onSite ? state.selectedId : '');
    var message = "Nessun percorso usa questa zona del corpo.";
    if (!onSite) message = "È visualizzata un’altra zona del corpo.";
    else if (count === 1) message = "Un percorso usa questa zona del corpo.";
    else if (count) message = "{count} percorsi usano questa zona del corpo.".replace("{count}", count);
    preview.note.textContent = message + " Solo associazione nel catalogo." +
      (adjusted ? " I filtri della mappa sono stati temporaneamente ampliati." : '');
    document.querySelectorAll('#insp-devices .device-row').forEach(function (row) {
      var shown = row.dataset.deviceType === preview.device;
      row.classList.toggle('is-preview-device', shown);
      var fold = shown && row.closest('details.mobile-fold');
      if (fold) fold.open = true;
    });
  }

  function previewSite(id) {
    var direction = matchesDirection(byId[id]) ? state.dirFilter : 'all';
    var status = state.statusFilter === preview.publicStatus ? state.statusFilter : 'all';
    setMapFilters(direction, status);
    preview.focusRequest = { siteId: id };
    selectSite(id, false);
  }

  function returnToDevice() {
    var previous = preview;
    preview = null;
    previous.bar.remove();
    labelPathways('');
    setMapFilters(previous.direction, previous.status);
    if (previous.selected && byId[state.selectedId] && !matchesFilters(byId[state.selectedId])) {
      selectSite(previous.selected, false);
    } else {
      syncAll();
    }
    var origin = previous.origin;
    if (!origin.isConnected || !origin.getClientRects().length) {
      origin = document.getElementById('guide-search');
      var fold = origin.closest('details.mobile-fold');
      if (fold) fold.open = true;
    }
    origin.focus({ preventScroll: true });
    origin.scrollIntoView({ block: 'center' });
  }

  function inspectDevice(deviceType, siteId, origin) {
    if (!origin || !origin.isConnected || !snapshot.guide) return false;
    var dev = snapshot.guide.device_directory.find(function (entry) {
      return entry.device_type === deviceType;
    });
    if (!dev || dev.site_ids.indexOf(siteId) < 0 || !byId[siteId]) return false;
    var traceBar = document.querySelector('.atlas-trace');
    if (!traceBar) return false;
    var bar = document.createElement('section');
    bar.className = 'device-preview';
    bar.setAttribute('aria-label', "Sedi corporee in catalogo per " + dev.display_name);
    var title = document.createElement('strong');
    title.textContent = dev.display_name;
    bar.appendChild(title);
    var tabs = document.createElement('div');
    tabs.className = 'preview-sites';
    dev.site_ids.forEach(function (id) {
      var button = document.createElement('button');
      button.type = 'button';
      button.dataset.previewSite = id;
      button.textContent = byId[id].short_label;
      button.addEventListener('click', function () { previewSite(id); });
      tabs.appendChild(button);
    });
    bar.appendChild(tabs);
    var back = document.createElement('button');
    back.type = 'button';
    back.className = 'device-return';
    back.textContent = "Torna al dispositivo";
    back.addEventListener('click', returnToDevice);
    bar.appendChild(back);
    var note = document.createElement('span');
    note.setAttribute('role', 'status');
    bar.appendChild(note);
    if (preview) preview.bar.remove();
    preview = {
      device: deviceType, sites: dev.site_ids, publicStatus: dev.public_status,
      bar: bar, origin: origin, note: note,
      direction: preview ? preview.direction : state.dirFilter,
      status: preview ? preview.status : state.statusFilter,
      selected: preview ? preview.selected : state.selectedId,
    };
    traceBar.before(bar);
    previewSite(siteId);
    bar.querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
    bar.scrollIntoView({ block: 'start' });
    return true;
  }

  function selectSite(id, focusMarker) {
    var item = id ? byId[id] || byExtId[id] : null;
    if (!item) {
      return;
    }
    state.selectedId = id;
    if (chooseMeasurement(loopById[state.activeLoopId], id)) state.loopStep = 0;
    if (item.pos && !item.pos[state.view] && Array.isArray(item.views) && item.views[0]) {
      setBodyView(item.views[0]);
    }
    syncAll();
    if (focusMarker && byId[id] && typeof markersLayer.querySelector === 'function') {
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
          ? "Vista anteriore (frontale) · Riferimento anatomico"
          : "Vista posteriore (da dietro) · Riferimenti tattili occipitali e dorsali";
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
      motionBtn.textContent = state.reducedMotion ? "Movimento ridotto attivo" : "Movimento ridotto disattivato";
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
    syncPreview();
    if (typeof CustomEvent === 'function') {
      document.dispatchEvent(new CustomEvent('fluctara:sensory-sync'));
    }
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
      if (preview) preview.direction = state.dirFilter;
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
      if (preview) preview.status = state.statusFilter;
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
      if (typeof CustomEvent === 'function') {
        document.dispatchEvent(new CustomEvent('fluctara:sensory-sync'));
      }
    });
  }

  document.querySelectorAll('.step-tab').forEach(function (tab) {
    tab.addEventListener('click', function () {
      if (!state.activeLoopId || resolveSimRefusal()) {
        return;
      }
      activateLoop(state.activeLoopId, Number(tab.getAttribute('data-step')), false);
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
      if (state.loopPlaying) {
        stopAutoStep();
        applyStageHighlight(state.loopStep);
        return;
      }
      if (state.reducedMotion) {
        return;
      }
      if (!routeForView(state.activeLoopId)) {
        activateLoop(state.activeLoopId, state.loopStep, true);
        return;
      }
      state.loopPlaying = true;
      loopPlayBtn.setAttribute('aria-pressed', 'true');
      loopPlayBtn.textContent = "Pausa";
      startLoopAnimation(state.activeLoopId);
      syncTrace();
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

  function redrawSignature() {
    var selected = byId[state.selectedId] || byExtId[state.selectedId] || snapshot.interfaces[0];
    if (selected) drawIllustrativeWave(selected, liveStatusFor(selected.id));
  }

  // A monitor switch need not change the canvas's CSS size.
  var waveResolution;
  function watchWaveDensity() {
    waveResolution = window.matchMedia('(resolution: ' + window.devicePixelRatio + 'dppx)');
    if (waveResolution.addEventListener) waveResolution.addEventListener('change', displayChanged);
  }

  function displayChanged() {
    if (waveResolution.matches) return;
    if (waveResolution.removeEventListener) waveResolution.removeEventListener('change', displayChanged);
    watchWaveDensity();
    redrawSignature();
  }

  if (waveCanvas && window.matchMedia) {
    watchWaveDensity();
    window.addEventListener('focus', displayChanged);
  }

  if (waveCanvas && typeof ResizeObserver === 'function') {
    new ResizeObserver(redrawSignature).observe(waveCanvas);
  }

  if (bodySvg && typeof ResizeObserver === 'function') {
    new ResizeObserver(fitCaptions).observe(bodySvg);
  }

  if (typeof MutationObserver === 'function') {
    var themeObserver = new MutationObserver(redrawSignature);
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    });
  }

  window.addEventListener('pagehide', stopAutoStep);
  if (document.addEventListener) {
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        clearLoopAnimation();
      } else if (state.activeLoopId && state.loopPlaying && !state.reducedMotion) {
        startLoopAnimation(state.activeLoopId);
      }
    });
  }

  window.FLUCTARA_SENSORY_CONTROLLER = Object.freeze({
    inspectDevice: inspectDevice,
    selectSite: function (siteId) {
      if (byId[siteId] || byExtId[siteId]) {
        if (byId[siteId]) {
          setMapFilters('all', 'all');
        }
        selectSite(siteId, false);
        return true;
      }
      return false;
    },
    selectLoop: function (loopId) {
      if (loopById[loopId]) {
        activateLoop(loopId, 0, !state.reducedMotion);
        return true;
      }
      return false;
    },
    setAnatomyFrame: function (figureId, scaleX, proportionId) {
      var nextFig = typeof figureId === 'string' && figureId ? figureId : state.figureId;
      var nextScale = typeof scaleX === 'number' && scaleX > 0 ? scaleX : state.scaleX;
      var nextProp =
        typeof proportionId === 'string' && proportionId ? proportionId : state.proportionId;
      if (
        state.figureId === nextFig &&
        state.scaleX === nextScale &&
        state.proportionId === nextProp
      ) {
        return false;
      }
      state.figureId = nextFig;
      state.scaleX = nextScale;
      state.proportionId = nextProp;
      renderMarkers();
      renderLoopOverlay();
      return true;
    },
    setLabSimulation: function (cfg) {
      if (!cfg || !cfg.enabled) {
        state.labSim = null;
      } else {
        state.labSim = {
          enabled: true,
          breathBpm: typeof cfg.breathBpm === 'number' ? cfg.breathBpm : 6.0,
          quality: typeof cfg.quality === 'number' ? cfg.quality : 0.9,
          noise: typeof cfg.noise === 'number' ? cfg.noise : 0.1,
          a2dpWireless: Boolean(cfg.a2dpWireless),
        };
      }
      renderLoopOverlay();
      renderLoops();
      renderInspector();
      if (typeof CustomEvent === 'function') {
        document.dispatchEvent(new CustomEvent('fluctara:sensory-sync'));
      }
      return true;
    },
    setRigHighlight: function (siteIds) {
      state.rigSites = Array.isArray(siteIds) && siteIds.length > 0 ? siteIds.slice() : null;
      renderMarkers();
      return true;
    },
    getState: function () {
      return {
        selectedId: state.selectedId,
        activeLoopId: state.activeLoopId,
        view: state.view,
        figureId: state.figureId,
        proportionId: state.proportionId,
        reducedMotion: state.reducedMotion,
        showInternal: state.showInternal,
        labSim: state.labSim
          ? {
              enabled: true,
              breathBpm: state.labSim.breathBpm,
              quality: state.labSim.quality,
              noise: state.labSim.noise,
              a2dpWireless: state.labSim.a2dpWireless,
            }
          : null,
      };
    },
  });

  mountTrace();
  syncMotionUI();
  syncAll();
})();

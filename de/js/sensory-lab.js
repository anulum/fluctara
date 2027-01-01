// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Interactive sensory laboratory features for /sensory/ (strict CSP, zero inline style)
(function () {
  'use strict';

  var snapshot = window.FLUCTARA_BODY_MAP;
  if (!snapshot || !snapshot.lab) {
    return;
  }

  var lab = snapshot.lab;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) {
      node.className = cls;
    }
    if (typeof text === 'string') {
      node.textContent = text;
    }
    return node;
  }

  function svgEl(tag, attrs) {
    var node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        node.setAttribute(k, String(attrs[k]));
      });
    }
    return node;
  }

  function getCtrl() {
    return window.FLUCTARA_SENSORY_CONTROLLER || null;
  }

  function appendIntoFoldOrSection(sectionEl, childEl) {
    if (!sectionEl) {
      return;
    }
    var fold = sectionEl.querySelector(':scope > details.mobile-fold');
    var target = fold || sectionEl;
    var backWrap = target.querySelector(':scope > .back-to-map-wrap');
    if (backWrap) {
      target.insertBefore(childEl, backWrap);
    } else {
      target.appendChild(childEl);
    }
  }

  /* ── Feature 1: Interactive Closed-Loop Simulator ── */
  var simCfg = lab.loop_simulator;
  var simState = {
    enabled: false,
    breathBpm: simCfg.controls.breath_bpm.default,
    quality: simCfg.controls.signal_quality.default,
    noise: simCfg.controls.noise_level.default,
    a2dpWireless: false,
  };
  var simEls = {};

  function updateSimVerdict() {
    if (!simEls.verdict) {
      return;
    }
    var ctrl = getCtrl();
    var activeLoopId =
      ctrl && typeof ctrl.getState === 'function' ? ctrl.getState().activeLoopId : null;
    var loopMeta = activeLoopId && simCfg.loops ? simCfg.loops[activeLoopId] : null;
    var qPct = Math.round(simState.quality * 100);
    var qGatePct = Math.round(simCfg.quality_admit_threshold * 100);
    var sigmaPhi = (0.08 + (1 - simState.quality) * 0.9 + simState.noise * 0.35).toFixed(2);
    var latMs = simState.a2dpWireless ? simCfg.a2dp_latency_ms : simCfg.wired_latency_ms;

    if (!simState.enabled) {
      simEls.verdict.className = 'sim-verdict';
      simEls.verdict.textContent =
        "Ändern Sie eine Einstellung oder wählen Sie „Regelkreis simulieren“, um das Modell auszuprobieren.";
      return;
    }
    if (simState.a2dpWireless && loopMeta && loopMeta.refuses_a2dp) {
      simEls.verdict.className = 'sim-verdict is-refused';
      simEls.verdict.textContent =
        "ABGELEHNT · Bluetooth A2DP in dieser Simulation ({latency} ms · bluetooth_a2dp_refused)".replace("{latency}", latMs);
      return;
    }
    if (simState.quality < simCfg.quality_admit_threshold) {
      simEls.verdict.className = 'sim-verdict is-refused';
      simEls.verdict.textContent =
        "ABGELEHNT · simulierte Qualität {quality}% < {threshold}% · geschätzte Phase {phase} rad".replace("{quality}", qPct).replace("{threshold}", qGatePct).replace("{phase}", sigmaPhi);
      return;
    }
    simEls.verdict.className = 'sim-verdict is-admit';
    simEls.verdict.textContent =
      "ZUGELASSEN · simulierter Signalweg {latency} ms · Qualität {quality}% · geschätzte Phase {phase} rad".replace("{latency}", latMs).replace("{quality}", qPct).replace("{phase}", sigmaPhi);
  }

  function pushSimState() {
    if (simEls.enableBtn) {
      simEls.enableBtn.setAttribute('aria-pressed', simState.enabled ? 'true' : 'false');
      simEls.enableBtn.textContent = simState.enabled ? "Simulation aktiv" : "Regelkreis simulieren";
    }
    if (simEls.breathVal) {
      var hz = (simState.breathBpm / 60).toFixed(2);
      simEls.breathVal.textContent = simState.breathBpm.toFixed(1) + ' bpm (' + hz + ' Hz)';
    }
    if (simEls.qualVal) {
      simEls.qualVal.textContent = Math.round(simState.quality * 100) + '%';
    }
    if (simEls.noiseVal) {
      simEls.noiseVal.textContent = Math.round(simState.noise * 100) + '%';
    }
    if (simEls.a2dpBtn) {
      simEls.a2dpBtn.setAttribute('aria-pressed', simState.a2dpWireless ? 'true' : 'false');
      simEls.a2dpBtn.textContent = simState.a2dpWireless
        ? "Bluetooth A2DP (180 ms)"
        : "Kabelgebundenes Audio (14 ms)";
    }
    updateSimVerdict();
    var ctrl = getCtrl();
    if (ctrl && typeof ctrl.setLabSimulation === 'function') {
      ctrl.setLabSimulation({
        enabled: simState.enabled,
        breathBpm: simState.breathBpm,
        quality: simState.quality,
        noise: simState.noise,
        a2dpWireless: simState.a2dpWireless,
      });
    }
  }

  function mountLoopSimulator() {
    var stepper = document.getElementById('loop-stepper');
    if (!stepper || document.getElementById('loop-sim-box')) {
      return;
    }
    var box = el('div', 'loop-sim');
    box.id = 'loop-sim-box';

    var head = el('div', 'loop-sim-head');
    head.appendChild(el('span', 'loop-sim-title', "Regelkreissimulation"));
    var actions = el('div', 'loop-sim-actions');
    var enableBtn = el('button', 'mini-btn', "Regelkreis simulieren");
    enableBtn.type = 'button';
    enableBtn.id = 'sim-enable-btn';
    enableBtn.setAttribute('aria-pressed', 'false');
    var resetBtn = el('button', 'mini-btn', "Zurücksetzen");
    resetBtn.type = 'button';
    resetBtn.id = 'sim-reset-btn';
    actions.appendChild(enableBtn);
    actions.appendChild(resetBtn);
    head.appendChild(actions);
    box.appendChild(head);

    var grid = el('div', 'loop-sim-grid');

    function makeSliderRow(id, labelText, min, max, step, val, valId) {
      var row = el('label', 'sim-field');
      row.setAttribute('for', id);
      var top = el('span', 'sim-field-top');
      top.appendChild(el('span', '', labelText));
      var out = el('span', 'sim-val');
      out.id = valId;
      top.appendChild(out);
      row.appendChild(top);
      var inp = document.createElement('input');
      inp.type = 'range';
      inp.className = 'sim-range';
      inp.id = id;
      inp.min = String(min);
      inp.max = String(max);
      inp.step = String(step);
      inp.value = String(val);
      row.appendChild(inp);
      return { row: row, input: inp, valEl: out };
    }

    var breath = makeSliderRow(
      'sim-breath',
      "Atemfrequenz",
      simCfg.controls.breath_bpm.min,
      simCfg.controls.breath_bpm.max,
      simCfg.controls.breath_bpm.step,
      simState.breathBpm,
      'sim-breath-val'
    );
    var qual = makeSliderRow(
      'sim-quality',
      "Signalqualität",
      0,
      100,
      5,
      Math.round(simState.quality * 100),
      'sim-quality-val'
    );
    var noise = makeSliderRow(
      'sim-noise',
      "Artefakte und EMG-Rauschen",
      0,
      80,
      5,
      Math.round(simState.noise * 100),
      'sim-noise-val'
    );
    grid.appendChild(breath.row);
    grid.appendChild(qual.row);
    grid.appendChild(noise.row);

    var routeWrap = el('div', 'sim-route-row');
    var a2dpBtn = el('button', 'mini-btn sim-a2dp-btn', "Kabelgebundenes Audio (14 ms)");
    a2dpBtn.type = 'button';
    a2dpBtn.id = 'sim-a2dp-btn';
    a2dpBtn.setAttribute('aria-pressed', 'false');
    routeWrap.appendChild(a2dpBtn);
    grid.appendChild(routeWrap);
    box.appendChild(grid);

    var verdict = el('p', 'sim-verdict');
    verdict.id = 'sim-verdict';
    verdict.setAttribute('aria-live', 'polite');
    box.appendChild(verdict);
    var disclaimer = el('p', 'sim-disclaimer', simCfg.disclaimer);
    disclaimer.lang = 'en';
    disclaimer.translate = false;
    box.appendChild(disclaimer);
    stepper.appendChild(box);

    simEls = {
      enableBtn: enableBtn,
      resetBtn: resetBtn,
      breathInput: breath.input,
      breathVal: breath.valEl,
      qualInput: qual.input,
      qualVal: qual.valEl,
      noiseInput: noise.input,
      noiseVal: noise.valEl,
      a2dpBtn: a2dpBtn,
      verdict: verdict,
    };

    enableBtn.addEventListener('click', function () {
      simState.enabled = !simState.enabled;
      pushSimState();
    });
    resetBtn.addEventListener('click', function () {
      simState.enabled = false;
      simState.breathBpm = simCfg.controls.breath_bpm.default;
      simState.quality = simCfg.controls.signal_quality.default;
      simState.noise = simCfg.controls.noise_level.default;
      simState.a2dpWireless = false;
      breath.input.value = String(simState.breathBpm);
      qual.input.value = String(Math.round(simState.quality * 100));
      noise.input.value = String(Math.round(simState.noise * 100));
      pushSimState();
    });
    breath.input.addEventListener('input', function () {
      simState.enabled = true;
      simState.breathBpm = Number(breath.input.value);
      pushSimState();
    });
    qual.input.addEventListener('input', function () {
      simState.enabled = true;
      simState.quality = Number(qual.input.value) / 100;
      pushSimState();
    });
    noise.input.addEventListener('input', function () {
      simState.enabled = true;
      simState.noise = Number(noise.input.value) / 100;
      pushSimState();
    });
    a2dpBtn.addEventListener('click', function () {
      simState.enabled = true;
      simState.a2dpWireless = !simState.a2dpWireless;
      pushSimState();
    });

    pushSimState();
  }

  /* ── Feature 2: Expanded Cranial Views (fNIRS Optodes, In-Ear EEG & Impedance Map) ── */
  var cranialCfg = lab.cranial_views;
  var cranialState = { mode: 'eeg_10_20', impedance: 'off' };
  var impById = Object.create(null);
  cranialCfg.impedance_presets.forEach(function (p) {
    impById[p.id] = p;
  });

  function drawCranialOutline(svg) {
    svg.appendChild(svgEl('path', { class: 'eeg-nose', d: 'M130 42 L140 24 L150 42' }));
    svg.appendChild(svgEl('path', { class: 'eeg-ear', d: 'M36 126 C26 132 26 156 36 164' }));
    svg.appendChild(svgEl('path', { class: 'eeg-ear', d: 'M244 126 C254 132 254 156 244 164' }));
    svg.appendChild(svgEl('circle', { class: 'eeg-head', cx: '140', cy: '144', r: '104' }));
    svg.appendChild(svgEl('path', {
      class: 'eeg-meridians',
      'aria-hidden': 'true',
      d: 'M140 40 C60 59 60 229 140 248 C220 229 220 59 140 40 Z ' +
         'M36 144 C54 65 226 65 244 144 C226 223 54 223 36 144 Z',
    }));
    svg.appendChild(svgEl('circle', { class: 'eeg-grid', cx: '140', cy: '144', r: '62' }));
    [
      ['NASION', 140, 17],
      ['INION', 140, 271],
      ['L', 18, 148],
      ['R', 262, 148],
    ].forEach(function (lbl) {
      var t = svgEl('text', {
        class: 'eeg-orient',
        x: lbl[1],
        y: lbl[2],
        'text-anchor': 'middle',
      });
      t.textContent = lbl[0];
      svg.appendChild(t);
    });
  }

  function applyImpedanceOverlay() {
    var eegSvg = document.getElementById('eeg-1020-svg');
    var eegMeta = document.getElementById('eeg-meta');
    if (!eegSvg || !eegMeta || cranialState.mode !== 'eeg_10_20') {
      return;
    }
    var preset = impById[cranialState.impedance] || cranialCfg.impedance_presets[0];
    var nodes = eegSvg.querySelectorAll('.eeg-node.is-active');
    nodes.forEach(function (node, idx) {
      node.classList.remove('imp-good', 'imp-warn', 'imp-bad');
      if (cranialState.impedance === 'good') {
        node.classList.add('imp-good');
      } else if (cranialState.impedance === 'marginal') {
        node.classList.add(idx % 2 === 0 ? 'imp-good' : 'imp-warn');
      } else if (cranialState.impedance === 'leadoff') {
        node.classList.add(idx === 0 || idx === nodes.length - 1 ? 'imp-bad' : 'imp-warn');
      }
    });

    var oldBox = document.getElementById('imp-readout');
    if (oldBox && oldBox.parentNode) {
      oldBox.parentNode.removeChild(oldBox);
    }
    if (cranialState.impedance !== 'off' && preset) {
      var box = el('div', 'imp-readout imp-tier-' + preset.id);
      box.id = 'imp-readout';
      box.lang = 'en';
      box.translate = false;
      box.appendChild(
        el('strong', '', 'Impedance preview · ' + preset.label + ' (' + preset.range_kohm + ')')
      );
      box.appendChild(el('p', 'imp-gate', preset.gate_outcome));
      box.appendChild(el('p', 'imp-desc', preset.summary));
      box.appendChild(el('cite', 'cite-src', cranialCfg.impedance_citation));
      eegMeta.insertBefore(box, eegMeta.firstChild);
    }
  }

  function renderFnirsView(eegSvg, eegMeta) {
    var data = cranialCfg.fnirs_optodes;
    eegSvg.textContent = '';
    eegSvg.setAttribute('aria-label', data.title + ' — prefrontal sources and detectors');
    drawCranialOutline(eegSvg);

    var pts = Object.create(null);
    data.sources.forEach(function (s) {
      pts[s.id] = s;
    });
    data.detectors.forEach(function (d) {
      pts[d.id] = d;
    });

    data.arcs.forEach(function (arc) {
      var a = pts[arc.from];
      var b = pts[arc.to];
      if (!a || !b) {
        return;
      }
      var mx = (a.x + b.x) / 2;
      var my = (a.y + b.y) / 2 + (arc.short ? 8 : 20);
      var path = svgEl('path', {
        class: arc.short ? 'fnirs-arc fnirs-arc-short' : 'fnirs-arc',
        d: 'M' + a.x + ' ' + a.y + ' Q' + mx + ' ' + my + ' ' + b.x + ' ' + b.y,
      });
      var title = svgEl('title', {});
      title.textContent = arc.from + ' to ' + arc.to + ' — ' + arc.label;
      path.appendChild(title);
      eegSvg.appendChild(path);
    });

    data.sources.forEach(function (s) {
      var g = svgEl('g', { class: 'fnirs-node fnirs-src', 'data-optode': s.id });
      g.appendChild(
        svgEl('rect', { x: s.x - 10, y: s.y - 10, width: 20, height: 20, rx: '3' })
      );
      var t = svgEl('text', {
        class: 'eeg-lbl-active',
        x: s.x,
        y: s.y + 0.5,
        'text-anchor': 'middle',
        'dominant-baseline': 'central',
      });
      t.textContent = s.id;
      g.appendChild(t);
      var title = svgEl('title', {});
      title.textContent = s.id + ' — ' + s.role;
      g.appendChild(title);
      eegSvg.appendChild(g);
    });

    data.detectors.forEach(function (d) {
      var cls = d.short ? 'fnirs-node fnirs-det-short' : 'fnirs-node fnirs-det';
      var g = svgEl('g', { class: cls, 'data-optode': d.id });
      g.appendChild(svgEl('circle', { cx: d.x, cy: d.y, r: d.short ? 9.5 : 11 }));
      var t = svgEl('text', {
        class: 'eeg-lbl-active',
        x: d.x,
        y: d.y + 0.5,
        'text-anchor': 'middle',
        'dominant-baseline': 'central',
      });
      t.textContent = d.id;
      g.appendChild(t);
      var title = svgEl('title', {});
      title.textContent = d.id + ' — ' + d.role;
      g.appendChild(title);
      eegSvg.appendChild(g);
    });

    eegMeta.textContent = '';
    var head = el('div', 'eeg-meta-head');
    head.appendChild(el('h3', 'eeg-meta-title', data.title));
    head.appendChild(el('span', 'dc s-planned', '○ Planned'));
    eegMeta.appendChild(head);
    eegMeta.appendChild(el('p', 'eeg-meta-stats', data.status_label));
    eegMeta.appendChild(
      el(
        'p',
        'eeg-meta-stats',
        'Wavelengths: ' +
          data.wavelengths_nm.join(' / ') +
          ' nm · Long: ' +
          data.long_separation_mm +
          ' mm · Short regression: ' +
          data.short_separation_mm +
          ' mm'
      )
    );
    eegMeta.appendChild(el('p', 'cite-summary', data.summary));
    data.citations.forEach(function (cite) {
      eegMeta.appendChild(el('cite', 'cite-src', cite));
    });
  }

  function renderInEarView(eegSvg, eegMeta) {
    var data = cranialCfg.in_ear_eeg;
    eegSvg.textContent = '';
    eegSvg.setAttribute('aria-label', data.title + ' — bilateral canal and mastoid contacts');
    drawCranialOutline(eegSvg);

    eegSvg.appendChild(
      svgEl('ellipse', { class: 'ear-canal-ring', cx: '44', cy: '144', rx: '22', ry: '30' })
    );
    eegSvg.appendChild(
      svgEl('ellipse', { class: 'ear-canal-ring', cx: '236', cy: '144', rx: '22', ry: '30' })
    );

    data.electrodes.forEach(function (site) {
      var cls = site.kind === 'ref' ? 'eeg-node is-ref' : 'eeg-node is-active';
      var g = svgEl('g', { class: cls, 'data-ear-electrode': site.id });
      g.appendChild(
        svgEl('circle', {
          class: 'eeg-dot',
          cx: site.x,
          cy: site.y,
          r: site.kind === 'ref' ? 10.5 : 12,
        })
      );
      var t = svgEl('text', {
        class: site.kind === 'ref' ? 'eeg-lbl-ref' : 'eeg-lbl-active',
        x: site.x,
        y: site.y + 0.5,
        'text-anchor': 'middle',
        'dominant-baseline': 'central',
      });
      t.textContent = site.id;
      g.appendChild(t);
      var title = svgEl('title', {});
      title.textContent = site.id + ' — ' + site.role;
      g.appendChild(title);
      eegSvg.appendChild(g);
    });

    eegMeta.textContent = '';
    var head = el('div', 'eeg-meta-head');
    head.appendChild(el('h3', 'eeg-meta-title', data.title));
    head.appendChild(el('span', 'dc s-planned', '○ Planned'));
    eegMeta.appendChild(head);
    eegMeta.appendChild(el('p', 'eeg-meta-stats', data.status_label));
    eegMeta.appendChild(el('p', 'cite-summary', data.summary));
    data.citations.forEach(function (cite) {
      eegMeta.appendChild(el('cite', 'cite-src', cite));
    });
  }

  function renderCranialMode() {
    var heading = document.getElementById('eeg-heading');
    var eegTabs = document.getElementById('eeg-tabs');
    var impBar = document.getElementById('impedance-bar');
    var eegSvg = document.getElementById('eeg-1020-svg');
    var eegMeta = document.getElementById('eeg-meta');

    document.querySelectorAll('[data-cranial-mode]').forEach(function (btn) {
      btn.setAttribute(
        'aria-pressed',
        btn.getAttribute('data-cranial-mode') === cranialState.mode ? 'true' : 'false'
      );
    });
    document.querySelectorAll('[data-imp-preset]').forEach(function (btn) {
      btn.setAttribute(
        'aria-pressed',
        btn.getAttribute('data-imp-preset') === cranialState.impedance ? 'true' : 'false'
      );
    });

    if (cranialState.mode === 'eeg_10_20') {
      if (heading) {
        heading.textContent = 'EEG 10–20 Montages';
      }
      if (eegTabs) {
        eegTabs.hidden = false;
      }
      if (impBar) {
        impBar.hidden = false;
      }
      var activeBtn = eegTabs ? eegTabs.querySelector('.eeg-btn[aria-pressed="true"]') : null;
      var devType = activeBtn ? activeBtn.getAttribute('data-montage') : 'muse_2';
      if (
        window.FLUCTARA_ANATOMY_CONTROLLER &&
        typeof window.FLUCTARA_ANATOMY_CONTROLLER.selectMontage === 'function'
      ) {
        window.FLUCTARA_ANATOMY_CONTROLLER.selectMontage(devType || 'muse_2');
      }
      applyImpedanceOverlay();
    } else if (cranialState.mode === 'fnirs_optodes') {
      if (heading) {
        heading.textContent = cranialCfg.fnirs_optodes.title;
      }
      if (eegTabs) {
        eegTabs.hidden = true;
      }
      if (impBar) {
        impBar.hidden = true;
      }
      if (eegSvg && eegMeta) {
        renderFnirsView(eegSvg, eegMeta);
      }
    } else if (cranialState.mode === 'in_ear_eeg') {
      if (heading) {
        heading.textContent = cranialCfg.in_ear_eeg.title;
      }
      if (eegTabs) {
        eegTabs.hidden = true;
      }
      if (impBar) {
        impBar.hidden = true;
      }
      if (eegSvg && eegMeta) {
        renderInEarView(eegSvg, eegMeta);
      }
    }
  }

  function mountCranialSwitcher() {
    var panel = document.getElementById('eeg-montage-panel');
    var eegTabs = document.getElementById('eeg-tabs');
    if (!panel || !eegTabs || document.getElementById('cranial-mode-bar')) {
      return;
    }
    var modeBar = el('div', 'cranial-mode-bar');
    modeBar.id = 'cranial-mode-bar';
    modeBar.setAttribute('role', 'group');
    modeBar.setAttribute('aria-label', 'Cranial modality view');
    cranialCfg.modes.forEach(function (m) {
      var btn = el('button', 'mini-btn cranial-btn', m.label);
      btn.type = 'button';
      btn.setAttribute('data-cranial-mode', m.id);
      btn.setAttribute('aria-pressed', m.id === 'eeg_10_20' ? 'true' : 'false');
      btn.addEventListener('click', function () {
        cranialState.mode = m.id;
        renderCranialMode();
      });
      modeBar.appendChild(btn);
    });
    panel.insertBefore(modeBar, eegTabs);

    var impBar = el('div', 'impedance-bar');
    impBar.id = 'impedance-bar';
    impBar.setAttribute('role', 'group');
    impBar.setAttribute('aria-label', 'Electrode impedance overlay');
    impBar.appendChild(el('span', 'tool-label', 'Impedance'));
    cranialCfg.impedance_presets.forEach(function (p) {
      var btn = el('button', 'mini-btn imp-btn', p.label);
      btn.type = 'button';
      btn.setAttribute('data-imp-preset', p.id);
      btn.setAttribute('aria-pressed', p.id === 'off' ? 'true' : 'false');
      btn.addEventListener('click', function () {
        cranialState.impedance = p.id;
        cranialState.mode = 'eeg_10_20';
        renderCranialMode();
      });
      impBar.appendChild(btn);
    });
    panel.insertBefore(impBar, eegTabs.nextSibling);

    document.querySelectorAll('.eeg-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        cranialState.mode = 'eeg_10_20';
        if (eegTabs) {
          eegTabs.hidden = false;
        }
        if (impBar) {
          impBar.hidden = false;
        }
        var heading = document.getElementById('eeg-heading');
        if (heading) {
          heading.textContent = 'EEG 10–20 Montages';
        }
        document.querySelectorAll('[data-cranial-mode]').forEach(function (mb) {
          mb.setAttribute(
            'aria-pressed',
            mb.getAttribute('data-cranial-mode') === 'eeg_10_20' ? 'true' : 'false'
          );
        });
        applyImpedanceOverlay();
      });
    });
  }

  /* ── Feature 3: Expandable Qualification Dossiers ── */
  var dossiersByType = lab.qualification_dossiers || {};

  var qualifications = Object.create(null);
  if (snapshot.guide && Array.isArray(snapshot.guide.device_directory)) {
    snapshot.guide.device_directory.forEach(function (device) {
      qualifications[device.device_type] = device.qualification;
    });
  }

  function displayMetric(value, unit) {
    return Number.isFinite(value) ? value + unit : 'Not reported';
  }

  function appendRecord(dl, device, qualification) {
    var url = qualification.record_url;
    if (typeof url !== 'string' || !/^(?:https:\/\/|\/(?![\/\\]))/.test(url)) {
      return;
    }
    var link = el('a', '', 'View qualification record');
    link.href = url;
    link.rel = 'noopener noreferrer';
    link.setAttribute('aria-label', 'View qualification record for ' + device.display_name);
    var value = el('dd');
    value.appendChild(link);
    dl.appendChild(el('dt', '', 'Published record'));
    dl.appendChild(value);
  }

  function buildDossierEl(deviceType) {
    var d = dossiersByType[deviceType];
    if (!d) {
      return null;
    }
    var det = el('details', 'qual-dossier');
    det.setAttribute('data-dossier-device', deviceType);
    var sum = el(
      'summary',
      'qual-dossier-summary',
      'Qualification dossier · ' + d.rung_label
    );
    det.appendChild(sum);

    var dl = el('dl', 'dossier-grid');
    function addRow(k, v) {
      dl.appendChild(el('dt', '', k));
      dl.appendChild(el('dd', '', v));
    }
    addRow('Bench status', d.bench_status_label);
    addRow('V3 stage', d.v3_stage);
    var qualification = qualifications[deviceType];
    if (qualification && qualification.rung === d.rung) {
      if (qualification.unit_received_date) {
        addRow('Unit received', qualification.unit_received_date);
      }
      if (d.rung >= 3) {
        appendRecord(dl, d, qualification);
      }
    }
    if (d.bench_state === 'saved_import') {
      addRow('Signal timing', 'Not applicable to saved records.');
    } else {
      var g = d.acceptance_gates || {};
      addRow(
        'Prespecified gates',
        'p99 <= ' +
          g.latency_p99_max_ms +
          ' ms · jitter <= ' +
          g.jitter_max_ms +
          ' ms · loss <= ' +
          g.packet_loss_max_pct +
          '% · drift <= ' +
          g.sample_rate_drift_max_ppm +
          ' ppm (' +
          g.target_tier +
          ')'
      );
    }
    if (d.verified && d.measured) {
      var m = d.measured;
      addRow(
        'Measured bench',
        'p50 ' +
          displayMetric(m.latency_p50_ms, ' ms') +
          ' · p99 ' +
          displayMetric(m.latency_p99_ms, ' ms') +
          ' · jitter ' +
          displayMetric(m.jitter_ms, ' ms') +
          ' · loss ' +
          displayMetric(m.packet_loss_pct, '%')
      );
      addRow(
        'Environment / FW',
        (m.tested_environment || '—') + ' · ' + (m.firmware_version || '—')
      );
      addRow('Evidence SHA-256', m.evidence_sha256 || '—');
    } else if (d.bench_state === 'awaiting_physical_unit') {
      addRow('Measured bench', 'Pending physical bench unit (no synthetic bench numbers claimed)');
      addRow('Evidence SHA-256', 'Pending bench replay receipt (' + d.schema + ')');
    } else if (d.rung >= 2 && d.bench_state !== 'saved_import') {
      addRow('Measured bench', 'No verified measurements published');
    }
    det.appendChild(dl);
    det.appendChild(el('cite', 'cite-src', d.v3_citation));
    return det;
  }

  function hydrateDossiersIn(container, selector) {
    if (!container) {
      return;
    }
    container.querySelectorAll(selector).forEach(function (node) {
      if (node.querySelector(':scope > details.qual-dossier')) {
        return;
      }
      var dt = node.getAttribute('data-device-type');
      if (!dt || !dossiersByType[dt]) {
        return;
      }
      var dossierEl = buildDossierEl(dt);
      if (dossierEl) {
        node.appendChild(dossierEl);
      }
    });
  }

  function mountQualificationDossiers() {
    var inspList = document.getElementById('insp-devices');
    var dirCards = document.getElementById('device-cards');
    var goalResults = document.getElementById('goal-results');

    function syncAllDossiers() {
      hydrateDossiersIn(inspList, 'li.device-row[data-device-type]');
      hydrateDossiersIn(dirCards, 'article.dev-card[data-device-type]');
      hydrateDossiersIn(goalResults, 'article.dev-card[data-device-type]');
    }

    syncAllDossiers();
    document.addEventListener('fluctara:sensory-sync', syncAllDossiers);
    if (typeof MutationObserver === 'function') {
      [inspList, dirCards, goalResults].forEach(function (box) {
        if (!box) {
          return;
        }
        var obs = new MutationObserver(syncAllDossiers);
        obs.observe(box, { childList: true, subtree: true });
      });
    }
  }

  /* ── Feature 4: Interactive Multi-Sensor Rig Builder ── */
  var rigCfg = lab.rig_builder;
  var rigItemsById = Object.create(null);
  rigCfg.items.forEach(function (item) {
    rigItemsById[item.id] = item;
  });
  var rigState = {
    selected: rigCfg.presets[0] ? rigCfg.presets[0].items.slice() : [],
    highlightOnMap: false,
  };
  var rigEls = {};
  var rigLabels = Object.create(null);
  snapshot.interfaces.forEach(function (site) {
    rigLabels[site.id] = site.short_label;
  });

  function rigOutcome(rule, activeSites, hasWiredAudio) {
    var inputs = [rule.source_site, rule.secondary_source_site].filter(Boolean);
    var outputs = [rule.target_site, rule.secondary_target_site].filter(Boolean);
    var missing = [];
    outputs.forEach(function (id) {
      if (id === 'ears-audio' && rule.requires_wired_audio) {
        if (!hasWiredAudio) missing.push('wired audio');
      } else if (!activeSites.has(id)) {
        missing.push(rigLabels[id]);
      }
    });
    if (!inputs.some(function (id) { return activeSites.has(id); })) {
      var label = inputs.map(function (id) { return rigLabels[id]; }).join(' or ');
      missing.unshift(inputs.length > 1 && missing.length ? '(' + label + ')' : label);
    }
    var reason = 'Components match the illustration';
    if (missing.length) {
      reason = 'Needs ' + missing.join(' + ');
    } else if (rule.requires_somatic_screen) {
      reason = 'Components match · 4/4 somatic screen still required in the app';
    } else if (inputs.length > 1) {
      reason = 'Components match · use one breathing input at a time';
    }
    return {
      id: rule.id,
      name: rule.name,
      unlocked: !missing.length && !rule.requires_somatic_screen,
      reason: reason,
    };
  }

  function isCallibri(id) {
    return id.indexOf('callibri_') === 0;
  }

  function evaluateRig() {
    var chosen = rigState.selected
      .map(function (id) {
        return rigItemsById[id];
      })
      .filter(Boolean);

    var siteIds = [];
    var siteLabels = [];
    var platforms = [];
    var warnings = [];
    var eegCount = 0;
    var hasWiredAudio = false;
    var hasBtA2dp = false;
    var hasTactile = false;
    var activeSites = new Set();
    var bidsLines = [
      '# BIDS v1.9.0 + LSL Session Manifest (Illustrative Rig Plan)',
      'sub-01/ses-01/',
    ];

    chosen.forEach(function (item) {
      if (isCallibri(item.id)) {
        warnings.push('Callibri uses one mode at a time. Selecting another mode replaces it.');
      }
      if (['freeeeg32', 'freeeeg128', 'ironbci_32'].indexOf(item.id) !== -1) {
        warnings.push(item.label + ': this preview assumes the default EEG assignments.');
      }
      if (item.role === 'eeg') {
        eegCount += 1;
      }
      if (item.public_status === 'works_today') {
        var routes = item.source === 'catalog' ? item.loop_site_ids : item.site_ids;
        routes.forEach(function (site) {
          activeSites.add(site);
        });
        if (item.role === 'audio_wired' && !item.a2dp_wireless) {
          hasWiredAudio = true;
        }
      }
      if (item.id === 'acoustic_breath') {
        warnings.push(
          'The app asks for microphone permission and estimates breath phase locally. ' +
            'This plan includes phase only. The page does not open the microphone.'
        );
      }
      if (item.a2dp_wireless) {
        hasBtA2dp = true;
      }
      if (item.role === 'tactile_output') {
        hasTactile = true;
      }
      if (item.public_status === 'planned') {
        warnings.push(
          item.label + ' is Planned (not integrated yet) — excluded from active closed loops today.'
        );
      }
      item.site_ids.forEach(function (sid, idx) {
        if (siteIds.indexOf(sid) === -1) {
          siteIds.push(sid);
          siteLabels.push(item.site_labels[idx] || sid);
        }
      });
      item.platforms.forEach(function (pl) {
        if (platforms.indexOf(pl) === -1) {
          platforms.push(pl);
        }
      });
      var status = snapshot.status_labels[item.public_status];
      var tag = !status || item.public_status === 'planned' ? ' [PLANNED]' : ' [' + status.label + ']';
      bidsLines.push('  - ' + item.bids_file + '  # ' + item.label + tag);
    });

    if (eegCount >= 2) {
      warnings.push(
        'Multiple primary scalp EEG headsets selected: only one EEG stream can drive Slot 0/1.'
      );
    }
    if (hasWiredAudio && hasBtA2dp) {
      warnings.push(
        'Both outputs selected. Tier 1 refuses Bluetooth A2DP. Check the wired route.'
      );
    }
    if (hasBtA2dp && !hasWiredAudio) {
      warnings.push(
        'Tier 1 refuses Bluetooth A2DP regardless of latency. Check a wired route.'
      );
    }
    if (hasTactile) {
      warnings.push(
        '4-ch tactile output requires confirming the 4/4 per-session somatic safety screen.'
      );
    }

    var loopOutcomes = rigCfg.loop_rules.map(function (rule) {
      return rigOutcome(rule, activeSites, hasWiredAudio);
    });

    return {
      siteIds: siteIds,
      siteLabels: siteLabels,
      platforms: platforms,
      warnings: warnings,
      loopOutcomes: loopOutcomes,
      manifest: bidsLines.join('\n'),
    };
  }

  function renderRigBuilder() {
    if (!rigEls.root) {
      return;
    }
    var count = rigState.selected.length;
    var full = count >= rigCfg.max_selection;
    var canSwitch = rigState.selected.some(isCallibri);
    var summary =
      count + ' of ' + rigCfg.max_selection + ' selected' +
      (full ? ' · Remove a component to add another.' : '');
    if (rigEls.selection.textContent !== summary) rigEls.selection.textContent = summary;
    rigEls.root.querySelectorAll('[data-rig-item]').forEach(function (btn) {
      var id = btn.getAttribute('data-rig-item');
      var selected = rigState.selected.indexOf(id) !== -1;
      var disabled = full && !selected && !(canSwitch && isCallibri(id));
      if (btn.getAttribute('aria-pressed') !== String(selected)) {
        btn.setAttribute('aria-pressed', String(selected));
      }
      if (btn.disabled !== disabled) btn.disabled = disabled;
    });
    var result = evaluateRig();

    if (rigEls.sitesOut) {
      rigEls.sitesOut.textContent = result.siteLabels.length
        ? result.siteLabels.join(' · ')
        : 'None selected';
    }
    if (rigEls.hostOut) {
      rigEls.hostOut.textContent = result.platforms.length
        ? result.platforms.join(' · ')
        : 'Select 2–6 components to inspect browser and host requirements.';
    }
    if (rigEls.warningsOut) {
      rigEls.warningsOut.textContent = '';
      if (!count) {
        rigEls.warningsOut.appendChild(el('li', 'rig-warn-ok', 'Select a component to check it.'));
      } else if (result.warnings.length === 0) {
        rigEls.warningsOut.appendChild(
          el('li', 'rig-warn-ok', 'No transport conflicts detected for the active selection.')
        );
      } else {
        result.warnings.forEach(function (w) {
          var item = el('li', 'rig-warn-item', w);
          item.lang = 'en';
          item.translate = false;
          rigEls.warningsOut.appendChild(item);
        });
      }
    }
    if (rigEls.loopsOut) {
      rigEls.loopsOut.textContent = '';
      result.loopOutcomes.forEach(function (lp) {
        var li = el('li', 'rig-loop-row ' + (lp.unlocked ? 'is-unlocked' : 'is-gated'));
        li.setAttribute('data-rig-loop', lp.id);
        li.appendChild(
          el('span', 'rig-loop-badge', lp.unlocked ? '✓ ' + lp.name : '○ ' + lp.name)
        );
        li.appendChild(el('span', 'rig-loop-reason', lp.reason));
        rigEls.loopsOut.appendChild(li);
      });
    }
    if (rigEls.manifest) {
      rigEls.manifest.textContent = result.manifest;
    }
    if (rigEls.highlightBtn) {
      rigEls.highlightBtn.setAttribute('aria-pressed', rigState.highlightOnMap ? 'true' : 'false');
      rigEls.highlightBtn.textContent = rigState.highlightOnMap
        ? 'Highlighting ' + result.siteIds.length + ' sites on body map'
        : 'Highlight rig on body map';
    }
    var ctrl = getCtrl();
    if (ctrl && typeof ctrl.setRigHighlight === 'function') {
      ctrl.setRigHighlight(rigState.highlightOnMap ? result.siteIds : null);
    }
  }

  function mountRigBuilder() {
    var guideSec = document.getElementById('device-guide');
    if (!guideSec || document.getElementById('rig-builder')) {
      return;
    }
    var wrap = el('div', 'rig-builder');
    wrap.id = 'rig-builder';
    wrap.setAttribute('aria-labelledby', 'rig-heading');

    var head = el('div', 'rig-head');
    var h3 = el('h3', 'rig-heading', 'Build my sensor rig · Multi-Sensor Configurator');
    h3.id = 'rig-heading';
    head.appendChild(h3);
    head.appendChild(
      el(
        'p',
        'rig-lede',
        'Combine 2–6 sensors and outputs to highlight body sites, check pathways and preview ' +
          'a BIDS v1.9.0 / LSL manifest. This illustration neither connects devices nor ' +
          'completes session checks.'
      )
    );
    wrap.appendChild(head);

    var presetBar = el('div', 'rig-presets');
    presetBar.setAttribute('role', 'group');
    presetBar.setAttribute('aria-label', 'Starter rig presets');
    presetBar.appendChild(el('span', 'tool-label', 'Presets'));
    rigCfg.presets.forEach(function (pr) {
      var btn = el('button', 'mini-btn rig-preset-btn', pr.label);
      btn.type = 'button';
      btn.setAttribute('data-rig-preset', pr.id);
      btn.title = pr.summary;
      btn.addEventListener('click', function () {
        rigState.selected = pr.items.slice();
        renderRigBuilder();
      });
      presetBar.appendChild(btn);
    });
    var hlBtn = el('button', 'mini-btn rig-hl-btn', 'Highlight rig on body map');
    hlBtn.type = 'button';
    hlBtn.id = 'rig-highlight-btn';
    hlBtn.setAttribute('aria-pressed', 'false');
    hlBtn.addEventListener('click', function () {
      rigState.highlightOnMap = !rigState.highlightOnMap;
      renderRigBuilder();
    });
    presetBar.appendChild(hlBtn);
    var clrBtn = el('button', 'mini-btn', 'Clear rig');
    clrBtn.type = 'button';
    clrBtn.id = 'rig-clear-btn';
    clrBtn.addEventListener('click', function () {
      rigState.selected = [];
      rigState.highlightOnMap = false;
      renderRigBuilder();
    });
    presetBar.appendChild(clrBtn);
    wrap.appendChild(presetBar);

    var selection = el('p', 'rig-val');
    selection.id = 'rig-selection';
    selection.setAttribute('role', 'status');
    selection.setAttribute('aria-atomic', 'true');
    wrap.appendChild(selection);

    var picker = el('div', 'rig-picker');
    picker.setAttribute('role', 'group');
    picker.setAttribute('aria-label', 'Selectable rig components');
    picker.setAttribute('aria-describedby', selection.id);
    rigCfg.items.forEach(function (item) {
      var badge = item.public_status === 'planned' ? ' ○' : ' ✓';
      var btn = el('button', 'seg-btn rig-item-btn', item.label + badge);
      btn.type = 'button';
      btn.setAttribute('data-rig-item', item.id);
      btn.setAttribute('data-rig-status', item.public_status);
      btn.addEventListener('click', function () {
        var idx = rigState.selected.indexOf(item.id);
        if (idx !== -1) {
          rigState.selected.splice(idx, 1);
        } else {
          if (isCallibri(item.id)) {
            rigState.selected = rigState.selected.filter(function (id) {
              return !isCallibri(id);
            });
          }
          if (rigState.selected.length < rigCfg.max_selection) rigState.selected.push(item.id);
        }
        renderRigBuilder();
      });
      picker.appendChild(btn);
    });
    wrap.appendChild(picker);

    var summary = el('div', 'rig-summary-grid');
    var leftCol = el('div', 'rig-col');
    leftCol.appendChild(el('h4', 'rig-subhead', 'Selected body sites'));
    var sitesOut = el('p', 'rig-val');
    sitesOut.id = 'rig-sites-out';
    leftCol.appendChild(sitesOut);
    leftCol.appendChild(el('h4', 'rig-subhead', 'Required browser & host'));
    var hostOut = el('p', 'rig-val');
    hostOut.id = 'rig-host-out';
    leftCol.appendChild(hostOut);
    leftCol.appendChild(el('h4', 'rig-subhead', 'Compatibility & gate checks'));
    var warningsOut = el('ul', 'rig-warn-list');
    warningsOut.id = 'rig-warnings';
    leftCol.appendChild(warningsOut);

    var rightCol = el('div', 'rig-col');
    rightCol.appendChild(el('h4', 'rig-subhead', 'Closed-loop pathways'));
    var loopsOut = el('ul', 'rig-loop-list');
    loopsOut.id = 'rig-loops-out';
    rightCol.appendChild(loopsOut);

    var bidsHead = el('div', 'rig-bids-head');
    bidsHead.appendChild(el('h4', 'rig-subhead', rigCfg.bids_standard));
    var copyBtn = el('button', 'mini-btn', 'Copy manifest');
    copyBtn.type = 'button';
    copyBtn.id = 'rig-copy-btn';
    bidsHead.appendChild(copyBtn);
    rightCol.appendChild(bidsHead);

    var manifestPre = el('pre', 'rig-manifest');
    manifestPre.id = 'rig-bids-manifest';
    rightCol.appendChild(manifestPre);

    copyBtn.addEventListener('click', function () {
      var text = manifestPre.textContent || '';
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        navigator.clipboard.writeText(text).then(
          function () {
            copyBtn.textContent = 'Copied manifest';
          },
          function () {
            copyBtn.textContent = 'Select & copy above';
          }
        );
      } else {
        copyBtn.textContent = 'Select & copy above';
      }
    });

    summary.appendChild(leftCol);
    summary.appendChild(rightCol);
    wrap.appendChild(summary);
    appendIntoFoldOrSection(guideSec, wrap);

    rigEls = {
      root: wrap,
      selection: selection,
      sitesOut: sitesOut,
      hostOut: hostOut,
      warningsOut: warningsOut,
      loopsOut: loopsOut,
      manifest: manifestPre,
      highlightBtn: hlBtn,
    };
    renderRigBuilder();
  }

  /* ── Feature 5: Somatic Mechanoreceptor Layer & Safety Supervisor Boundaries ── */
  var safetyCfg = lab.haptics_and_safety;
  var mechById = Object.create(null);
  safetyCfg.mechanoreceptors.forEach(function (band) {
    mechById[band.id] = band;
  });
  var activeMechId = safetyCfg.mechanoreceptors[2]
    ? safetyCfg.mechanoreceptors[2].id
    : safetyCfg.mechanoreceptors[0].id;

  function renderMechDetail(detailEl) {
    var band = mechById[activeMechId] || safetyCfg.mechanoreceptors[0];
    if (!detailEl || !band) {
      return;
    }
    document.querySelectorAll('[data-mech-band]').forEach(function (btn) {
      btn.setAttribute(
        'aria-pressed',
        btn.getAttribute('data-mech-band') === band.id ? 'true' : 'false'
      );
    });
    detailEl.textContent = '';
    var top = el('div', 'mech-detail-head');
    top.appendChild(el('strong', '', band.name + ' · ' + band.band_hz));
    var locBtn = el('button', 'mini-btn', 'Locate on body map');
    locBtn.type = 'button';
    locBtn.addEventListener('click', function () {
      var ctrl = getCtrl();
      if (ctrl && typeof ctrl.selectSite === 'function') {
        ctrl.selectSite(band.site_id);
      }
    });
    top.appendChild(locBtn);
    detailEl.appendChild(top);
    detailEl.appendChild(
      el('p', 'mech-stats', 'Peak sensitivity: ' + band.peak_hz + ' · Zones: ' + band.zones)
    );
    detailEl.appendChild(el('p', 'cite-summary', band.role));
    detailEl.appendChild(el('cite', 'cite-src', band.citation));
  }

  function mountSomaticAndSafetyPanel() {
    var notesCol = document.querySelector('#anatomy-reference .anat-notes-col');
    if (!notesCol || document.getElementById('somatic-safety-panel')) {
      return;
    }
    var panel = el('div', 'somatic-safety-panel');
    panel.id = 'somatic-safety-panel';

    panel.appendChild(
      el('h3', 'goal-subhead', 'Somatic haptics · Cutaneous mechanoreceptor bands')
    );
    var mechBar = el('div', 'mech-tabs');
    mechBar.setAttribute('role', 'group');
    mechBar.setAttribute('aria-label', 'Cutaneous mechanoreceptor bands');
    var detailEl = el('div', 'mech-detail');
    detailEl.id = 'mech-detail';
    detailEl.setAttribute('aria-live', 'polite');

    safetyCfg.mechanoreceptors.forEach(function (band) {
      var btn = el('button', 'mini-btn mech-btn', band.band_hz + ' · ' + band.name.split(' ')[0]);
      btn.type = 'button';
      btn.setAttribute('data-mech-band', band.id);
      btn.addEventListener('click', function () {
        activeMechId = band.id;
        renderMechDetail(detailEl);
      });
      mechBar.appendChild(btn);
    });
    panel.appendChild(mechBar);
    panel.appendChild(detailEl);
    renderMechDetail(detailEl);

    panel.appendChild(
      el('h3', 'goal-subhead', 'Physiological & regulatory safety supervisor (fail-closed)')
    );
    var grid = el('div', 'safety-supervisor-grid');
    grid.id = 'safety-supervisor-grid';
    grid.lang = 'en';
    grid.translate = false;
    safetyCfg.safety_boundaries.forEach(function (rule) {
      var card = el('article', 'safety-rule-card');
      card.setAttribute('data-safety-rule', rule.id);
      card.appendChild(el('strong', 'safety-rule-title', rule.title));
      card.appendChild(el('p', 'safety-rule-limit', rule.limit));
      card.appendChild(el('p', 'cite-summary', rule.mechanism));
      if (rule.id === 'tactile_safe_zero') {
        var more = el('p', 'cite-summary');
        var link = el('a', 'cta-link', 'Read somatic & haptic safety guidance \u2192');
        link.href = "/de/safety/";
        more.appendChild(link);
        card.appendChild(more);
      }
      grid.appendChild(card);
    });
    panel.appendChild(grid);
    appendIntoFoldOrSection(notesCol, panel);
  }

  mountLoopSimulator();
  mountCranialSwitcher();
  mountQualificationDossiers();
  mountRigBuilder();
  mountSomaticAndSafetyPanel();

  document.addEventListener('fluctara:sensory-sync', function () {
    updateSimVerdict();
  });
})();

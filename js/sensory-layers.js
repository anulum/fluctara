// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Five-system physiological layer switcher and live organ dynamics (strict CSP)
(function () {
  'use strict';

  var snapshot = window.FLUCTARA_BODY_MAP;
  if (!snapshot || !snapshot.layers) {
    return;
  }

  var layersCfg = snapshot.layers;
  var bodySvg = document.getElementById('body-svg');
  var internalFront = document.getElementById('internal-front');
  var internalBack = document.getElementById('internal-back');
  var legacyFrontOrgans = document.getElementById('internal-front-organs');
  var legacyBackOrgans = document.getElementById('internal-back-organs');
  var stageCard = document.querySelector('#body-atlas .stage-card');
  var svgStage = stageCard ? stageCard.querySelector('.svg-stage') : null;
  var overlayToggleBtn = document.getElementById('overlay-toggle-btn');

  if (!bodySvg || !internalFront || !internalBack || !stageCard || !svgStage) {
    return;
  }

  var modesById = Object.create(null);
  layersCfg.modes.forEach(function (mode) {
    modesById[mode.id] = mode;
  });

  var motionMedia = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  var dynamicsCfg = layersCfg.dynamics || {};
  var DEFAULT_BREATH_BPM = Number(dynamicsCfg.default_breath_bpm) || 6.0;
  var DEFAULT_PULSE_BPM = Number(dynamicsCfg.default_pulse_bpm) || 66.0;
  var MAX_PULSE_OPACITY = Math.min(Number(dynamicsCfg.max_pulse_opacity) || 0.78, 0.82);
  var MAX_DIAPHRAGM_DY = Number(dynamicsCfg.max_diaphragm_excursion) || 2.2;

  var state = {
    modeId: layersCfg.default_mode || 'composite',
    figureId: bodySvg.getAttribute('data-figure') || 'neutral',
    view: 'front',
  };

  var rafId = 0;
  var animRunning = false;
  var animStartMs = 0;
  var activeTrackSamples = [];
  var animNodes = {
    diaphragm: null,
    lungs: null,
    heart: null,
    saDot: null,
    pulseDots: [],
  };
  var uiNodes = {
    bar: null,
    buttons: [],
    title: null,
    cadence: null,
    summary: null,
    chips: null,
    sensorNote: null,
    citation: null,
  };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (typeof text === 'string') {
      node.textContent = text;
    }
    return node;
  }

  function svgEl(tag, attrs, titleText) {
    var node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        node.setAttribute(k, String(attrs[k]));
      });
    }
    if (titleText) {
      var titleNode = document.createElementNS('http://www.w3.org/2000/svg', 'title');
      titleNode.textContent = titleText;
      node.appendChild(titleNode);
    }
    return node;
  }

  function getSensoryState() {
    if (
      window.FLUCTARA_SENSORY_CONTROLLER &&
      typeof window.FLUCTARA_SENSORY_CONTROLLER.getState === 'function'
    ) {
      return window.FLUCTARA_SENSORY_CONTROLLER.getState();
    }
    return null;
  }

  function isReducedMotion() {
    var attr = document.documentElement.getAttribute('data-motion');
    if (attr === 'reduced') {
      return true;
    }
    if (attr === 'normal') {
      return false;
    }
    return Boolean(motionMedia && motionMedia.matches);
  }

  function getBreathBpm() {
    var st = getSensoryState();
    if (st && st.labSim && st.labSim.enabled && typeof st.labSim.breathBpm === 'number') {
      return Math.max(3.0, Math.min(24.0, st.labSim.breathBpm));
    }
    return DEFAULT_BREATH_BPM;
  }

  function buildTrackMetrics(points) {
    var segs = [];
    var total = 0;
    for (var i = 0; i < points.length - 1; i++) {
      var ax = points[i][0];
      var ay = points[i][1];
      var bx = points[i + 1][0];
      var by = points[i + 1][1];
      var len = Math.hypot(bx - ax, by - ay);
      if (len > 0) {
        segs.push({ ax: ax, ay: ay, bx: bx, by: by, len: len, start: total });
        total += len;
      }
    }
    return { segs: segs, total: total || 1 };
  }

  function sampleTrack(metric, u) {
    var target = Math.max(0, Math.min(1, u)) * metric.total;
    for (var i = 0; i < metric.segs.length; i++) {
      var seg = metric.segs[i];
      if (target <= seg.start + seg.len || i === metric.segs.length - 1) {
        var frac = seg.len > 0 ? Math.max(0, Math.min(1, (target - seg.start) / seg.len)) : 0;
        return [seg.ax + (seg.bx - seg.ax) * frac, seg.ay + (seg.by - seg.ay) * frac];
      }
    }
    return [230, 216];
  }

  function ensureLayerContainer(parentEl, id, insertBeforeEl) {
    var existing = document.getElementById(id);
    if (existing) {
      return existing;
    }
    var g = svgEl('g', { id: id, class: 'physio-layers' });
    if (insertBeforeEl && insertBeforeEl.parentNode === parentEl) {
      parentEl.insertBefore(g, insertBeforeEl);
    } else {
      parentEl.appendChild(g);
    }
    return g;
  }

  function modeHasSystem(mode, sysId) {
    return mode.active_systems.indexOf(sysId) !== -1;
  }

  function renderFrontLayers(container, geom, mode) {
    container.textContent = '';
    var isComposite = mode.id === 'composite';
    container.setAttribute('data-layer-mode', mode.id);

    animNodes = { diaphragm: null, lungs: null, heart: null, saDot: null, pulseDots: [] };
    activeTrackSamples = [];

    if (modeHasSystem(mode, 'skeletal')) {
      var sk = geom.skeletal;
      var skGroup = svgEl('g', {
        class: 'physio-sys layer-skeletal' + (isComposite ? ' is-subtle' : ''),
        'data-system': 'skeletal',
      });
      skGroup.appendChild(svgEl('path', { class: 'skel-ribs', d: sk.ribs }, 'Thoracic ribcage (ribs 1–10)'));
      skGroup.appendChild(svgEl('path', { class: 'skel-axial', d: sk.axial }, 'Cranium, clavicles, sternum, xiphoid & pelvis'));
      skGroup.appendChild(svgEl('path', { class: 'skel-limb', d: sk.appendicular }, 'Appendicular skeletal landmarks'));
      if (Array.isArray(sk.landmarks) && !isComposite) {
        sk.landmarks.forEach(function (lm) {
          skGroup.appendChild(
            svgEl(
              'circle',
              { class: 'skel-fiducial', cx: lm[0], cy: lm[1], r: '2.6' },
              String(lm[2] || 'Osseous landmark')
            )
          );
        });
      }
      container.appendChild(skGroup);
    }

    if (modeHasSystem(mode, 'muscular')) {
      var mu = geom.muscular;
      var muGroup = svgEl('g', {
        class: 'physio-sys layer-muscular',
        'data-system': 'muscular',
      });
      muGroup.appendChild(svgEl('path', { class: 'musc-belly', d: mu.bellies }, 'Surface myography (sEMG) muscle bellies'));
      muGroup.appendChild(svgEl('path', { class: 'musc-fiber', d: mu.fibers }, 'Muscle pennation & striation axes'));
      muGroup.appendChild(
        svgEl(
          'path',
          { class: 'musc-artefact', d: mu.artefact_zones },
          'Craniofacial EMG artefact zones (frontalis, temporalis, masseter)'
        )
      );
      container.appendChild(muGroup);
    }

    if (modeHasSystem(mode, 'cutaneous')) {
      var cu = geom.cutaneous;
      var cuGroup = svgEl('g', {
        class: 'physio-sys layer-cutaneous',
        'data-system': 'cutaneous',
      });
      cuGroup.appendChild(svgEl('path', { class: 'cut-ct-zone', d: cu.zones }, 'Hairy-skin C-tactile afferent territories'));
      cuGroup.appendChild(svgEl('path', { class: 'cut-eda-peak', d: cu.hotspots }, 'Glabrous eccrine sweat-gland EDA hotspots'));
      cuGroup.appendChild(svgEl('path', { class: 'cut-ppg-win', d: cu.ppg_windows }, 'High-perfusion optical PPG windows'));
      container.appendChild(cuGroup);
    }

    if (modeHasSystem(mode, 'cardiovascular')) {
      var cv = geom.cardiovascular;
      var cvGroup = svgEl('g', {
        class: 'physio-sys layer-cardiovascular' + (isComposite ? ' is-composite' : ''),
        'data-system': 'cardiovascular',
      });
      var lungsPath = svgEl(
        'path',
        { id: 'physio-lungs-front', class: 'cv-lungs', d: cv.lungs, opacity: '0.52' },
        'Paired pulmonary lobes'
      );
      cvGroup.appendChild(lungsPath);
      cvGroup.appendChild(svgEl('path', { class: 'cv-bronchi', d: cv.bronchi }, 'Trachea & primary bronchial tree'));
      var diaphragmPath = svgEl(
        'path',
        { id: 'physio-diaphragm-front', class: 'cv-diaphragm', d: cv.diaphragm, transform: 'translate(0 0)' },
        'Thoracic diaphragm dome'
      );
      cvGroup.appendChild(diaphragmPath);
      cvGroup.appendChild(svgEl('path', { class: 'cv-arteries', d: cv.arteries }, 'Systemic arterial tree & Pulse Transit Time conduit'));
      var heartPath = svgEl(
        'path',
        { id: 'physio-heart-front', class: 'cv-heart', d: cv.heart, transform: 'translate(0 0)' },
        'Four-chamber heart silhouette'
      );
      cvGroup.appendChild(heartPath);

      var saNode = Array.isArray(cv.sa_node) ? cv.sa_node : [223, 218];
      var saDot = svgEl(
        'circle',
        { id: 'physio-sa-node', class: 'cv-sa-node', cx: saNode[0], cy: saNode[1], r: '3.2', opacity: '0.72' },
        'Sinoatrial (SA) pacemaker node'
      );
      cvGroup.appendChild(saDot);

      var pulseGroup = svgEl('g', { id: 'physio-ptt-waves', class: 'cv-ptt-waves', 'aria-hidden': 'true' });
      var pulseDots = [];
      if (Array.isArray(cv.pulse_tracks)) {
        cv.pulse_tracks.forEach(function (track, idx) {
          var metric = buildTrackMetrics(track);
          activeTrackSamples.push(metric);
          var startPt = track[0] || [231, 213];
          var dot = svgEl('circle', {
            class: 'ptt-pulse-dot',
            'data-track': String(idx),
            cx: startPt[0],
            cy: startPt[1],
            r: '2.8',
            opacity: '0',
          });
          pulseGroup.appendChild(dot);
          pulseDots.push(dot);
        });
      }
      cvGroup.appendChild(pulseGroup);
      container.appendChild(cvGroup);

      animNodes.diaphragm = diaphragmPath;
      animNodes.lungs = lungsPath;
      animNodes.heart = heartPath;
      animNodes.saDot = saDot;
      animNodes.pulseDots = pulseDots;
    }

    if (modeHasSystem(mode, 'nervous')) {
      var nv = geom.nervous;
      var nvGroup = svgEl('g', {
        class: 'physio-sys layer-nervous' + (isComposite ? ' is-subtle' : ''),
        'data-system': 'nervous',
      });
      nvGroup.appendChild(svgEl('path', { class: 'nerv-peripheral', d: nv.peripheral }, 'Brachial plexus & peripheral nerve trunks'));
      nvGroup.appendChild(svgEl('path', { class: 'nerv-cns', d: nv.cns }, 'Cerebral cortex & brainstem (NTS / locus coeruleus)'));
      nvGroup.appendChild(svgEl('path', { class: 'nerv-vagus', d: nv.vagus }, 'Bilateral cranial nerve X (vagus) & auricular branch (ABVN)'));
      container.appendChild(nvGroup);
    }
  }

  function renderBackLayers(container, geom, mode) {
    container.textContent = '';
    var isComposite = mode.id === 'composite';
    container.setAttribute('data-layer-mode', mode.id);

    if (modeHasSystem(mode, 'skeletal')) {
      var sk = geom.skeletal;
      var skGroup = svgEl('g', {
        class: 'physio-sys layer-skeletal' + (isComposite ? ' is-subtle' : ''),
        'data-system': 'skeletal',
      });
      skGroup.appendChild(svgEl('path', { class: 'skel-ribs', d: sk.ribs }, 'Posterior ribcage'));
      skGroup.appendChild(svgEl('path', { class: 'skel-axial', d: sk.axial }, 'Occiput, C1–L5 spine, scapulae & sacrum'));
      skGroup.appendChild(svgEl('path', { class: 'skel-limb', d: sk.appendicular }, 'Posterior limb bones & calcaneus'));
      if (Array.isArray(sk.c7_ring)) {
        skGroup.appendChild(
          svgEl(
            'circle',
            { class: 'skel-fiducial', cx: sk.c7_ring[0], cy: sk.c7_ring[1], r: '3.4' },
            'C7 vertebra prominens landmark'
          )
        );
      }
      container.appendChild(skGroup);
    }

    if (modeHasSystem(mode, 'muscular')) {
      var mu = geom.muscular;
      var muGroup = svgEl('g', { class: 'physio-sys layer-muscular', 'data-system': 'muscular' });
      muGroup.appendChild(svgEl('path', { class: 'musc-belly', d: mu.bellies }, 'Posterior sEMG muscle bellies (trapezius, latissimus, erector spinae, gluteals, gastrocnemius)'));
      muGroup.appendChild(svgEl('path', { class: 'musc-fiber', d: mu.fibers }, 'Dorsal muscle fiber orientation'));
      container.appendChild(muGroup);
    }

    if (modeHasSystem(mode, 'cutaneous')) {
      var cu = geom.cutaneous;
      var cuGroup = svgEl('g', { class: 'physio-sys layer-cutaneous', 'data-system': 'cutaneous' });
      cuGroup.appendChild(svgEl('path', { class: 'cut-ct-zone', d: cu.zones }, 'Dorsal C-tactile afferent field'));
      cuGroup.appendChild(svgEl('path', { class: 'cut-eda-peak', d: cu.hotspots }, 'Plantar & palmar glabrous zones'));
      cuGroup.appendChild(svgEl('path', { class: 'cut-ppg-win', d: cu.ppg_windows }, 'Posterior pinna & wrist optical windows'));
      container.appendChild(cuGroup);
    }

    if (modeHasSystem(mode, 'cardiovascular')) {
      var cv = geom.cardiovascular;
      var cvGroup = svgEl('g', {
        class: 'physio-sys layer-cardiovascular' + (isComposite ? ' is-composite' : ''),
        'data-system': 'cardiovascular',
      });
      cvGroup.appendChild(svgEl('path', { class: 'cv-lungs', d: cv.lungs, opacity: '0.45' }, 'Posterior pulmonary fields'));
      cvGroup.appendChild(svgEl('path', { class: 'cv-arteries', d: cv.arteries }, 'Descending aorta & posterior limb arteries'));
      container.appendChild(cvGroup);
    }

    if (modeHasSystem(mode, 'nervous')) {
      var nv = geom.nervous;
      var nvGroup = svgEl('g', {
        class: 'physio-sys layer-nervous' + (isComposite ? ' is-subtle' : ''),
        'data-system': 'nervous',
      });
      nvGroup.appendChild(svgEl('path', { class: 'nerv-peripheral', d: nv.peripheral }, 'Dorsal brachial & lumbosacral sciatic trunks'));
      nvGroup.appendChild(svgEl('path', { class: 'nerv-cns', d: nv.cns }, 'Occipital cortex, cerebellum & spinal cord'));
      nvGroup.appendChild(svgEl('path', { class: 'nerv-vagus', d: nv.sympathetic }, 'Paravertebral sympathetic chain (T1–L2)'));
      container.appendChild(nvGroup);
    }
  }

  function resetOrganPose() {
    if (animNodes.diaphragm) {
      animNodes.diaphragm.setAttribute('transform', 'translate(0 0)');
    }
    if (animNodes.lungs) {
      animNodes.lungs.setAttribute('opacity', '0.52');
    }
    if (animNodes.heart) {
      animNodes.heart.setAttribute('transform', 'translate(0 0)');
    }
    if (animNodes.saDot) {
      animNodes.saDot.setAttribute('r', '3.2');
      animNodes.saDot.setAttribute('opacity', '0.72');
    }
    animNodes.pulseDots.forEach(function (dot) {
      dot.setAttribute('opacity', '0');
    });
  }

  function stopAnimation() {
    if (rafId) {
      window.cancelAnimationFrame(rafId);
      rafId = 0;
    }
    animRunning = false;
    resetOrganPose();
  }

  function canAnimate() {
    if (isReducedMotion() || document.hidden) {
      return false;
    }
    if (state.view !== 'front' || internalFront.classList.contains('is-hidden')) {
      return false;
    }
    return Boolean(animNodes.diaphragm && animNodes.pulseDots.length > 0);
  }

  function updateCadenceBadge() {
    if (!uiNodes.cadence) {
      return;
    }
    var bpm = getBreathBpm();
    var hz = (bpm / 60).toFixed(2);
    if (isReducedMotion()) {
      uiNodes.cadence.className = 'layer-cadence is-paused';
      uiNodes.cadence.textContent = 'Organ motion paused (reduced motion)';
      return;
    }
    if (internalFront.classList.contains('is-hidden')) {
      uiNodes.cadence.className = 'layer-cadence is-paused';
      uiNodes.cadence.textContent = 'Internal overlay hidden · relief contours active';
      return;
    }
    if (state.view === 'back') {
      uiNodes.cadence.className = 'layer-cadence';
      uiNodes.cadence.textContent = 'Posterior atlas view · anatomical contour & spine';
      return;
    }
    if (animNodes.diaphragm) {
      uiNodes.cadence.className = 'layer-cadence is-live';
      uiNodes.cadence.textContent =
        'Diaphragm ' + bpm.toFixed(1) + ' bpm (' + hz + ' Hz) · PTT arterial wave active';
      return;
    }
    uiNodes.cadence.className = 'layer-cadence';
    uiNodes.cadence.textContent = 'Static anatomical system layer';
  }

  function tickAnimation(nowMs) {
    if (!canAnimate()) {
      stopAnimation();
      updateCadenceBadge();
      return;
    }
    if (!animStartMs) {
      animStartMs = nowMs;
    }
    var elapsedSec = Math.max(0, (nowMs - animStartMs) / 1000.0);
    var breathHz = getBreathBpm() / 60.0;
    var breathPhase = Math.sin(2.0 * Math.PI * breathHz * elapsedSec);
    var diaphragmDy = Number((breathPhase * MAX_DIAPHRAGM_DY).toFixed(2));
    var lungOpacity = Number((0.50 + 0.14 * (0.5 + 0.5 * breathPhase)).toFixed(3));

    if (animNodes.diaphragm) {
      animNodes.diaphragm.setAttribute('transform', 'translate(0 ' + diaphragmDy + ')');
    }
    if (animNodes.lungs) {
      animNodes.lungs.setAttribute('opacity', String(lungOpacity));
    }

    var pulsePeriod = 60.0 / DEFAULT_PULSE_BPM;
    var beatFrac = (elapsedSec % pulsePeriod) / pulsePeriod;
    var saPulse = Math.exp(-Math.pow((beatFrac - 0.12) / 0.07, 2));
    if (animNodes.saDot) {
      animNodes.saDot.setAttribute('r', (3.0 + 1.5 * saPulse).toFixed(2));
      animNodes.saDot.setAttribute('opacity', Math.min(MAX_PULSE_OPACITY, 0.52 + 0.26 * saPulse).toFixed(3));
    }
    if (animNodes.heart) {
      var heartDy = Number((-0.85 * saPulse).toFixed(2));
      animNodes.heart.setAttribute('transform', 'translate(0 ' + heartDy + ')');
    }

    for (var i = 0; i < animNodes.pulseDots.length; i++) {
      var dot = animNodes.pulseDots[i];
      var metric = activeTrackSamples[i];
      if (!metric) {
        continue;
      }
      var waveU = (beatFrac + i * 0.03) % 1.0;
      var pt = sampleTrack(metric, waveU);
      var env = Math.sin(Math.PI * waveU);
      var op = Math.min(MAX_PULSE_OPACITY, env * MAX_PULSE_OPACITY);
      dot.setAttribute('cx', pt[0].toFixed(1));
      dot.setAttribute('cy', pt[1].toFixed(1));
      dot.setAttribute('r', (2.3 + 1.1 * env).toFixed(2));
      dot.setAttribute('opacity', op.toFixed(3));
    }

    rafId = window.requestAnimationFrame(tickAnimation);
  }

  function syncAnimation() {
    if (!canAnimate()) {
      stopAnimation();
      updateCadenceBadge();
      return;
    }
    updateCadenceBadge();
    if (!animRunning) {
      animRunning = true;
      animStartMs = 0;
      rafId = window.requestAnimationFrame(tickAnimation);
    }
  }

  function renderReadout(mode) {
    if (!uiNodes.bar) {
      return;
    }
    uiNodes.buttons.forEach(function (btn) {
      var active = btn.getAttribute('data-layer-mode') === mode.id;
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    uiNodes.title.textContent = mode.label + ' — Anatomical System Overlay';
    uiNodes.summary.textContent = mode.summary;
    uiNodes.chips.textContent = '';
    mode.landmarks.forEach(function (item) {
      uiNodes.chips.appendChild(el('span', 'layer-landmark-chip', item));
    });
    uiNodes.sensorNote.textContent = mode.sensor_note;
    uiNodes.citation.textContent = mode.citation;
    updateCadenceBadge();
  }

  function renderAllLayers() {
    var mode = modesById[state.modeId] || layersCfg.modes[0];
    var variantGeom = layersCfg.variants[state.figureId] || layersCfg.variants.neutral;
    if (!mode || !variantGeom) {
      return;
    }
    if (legacyFrontOrgans) {
      legacyFrontOrgans.classList.add('is-superseded');
    }
    if (legacyBackOrgans) {
      legacyBackOrgans.classList.add('is-superseded');
    }
    var frontContainer = ensureLayerContainer(
      internalFront,
      'physio-layers-front',
      document.getElementById('variant-landmarks-front')
    );
    var backContainer = ensureLayerContainer(
      internalBack,
      'physio-layers-back',
      document.getElementById('variant-landmarks-back')
    );

    renderFrontLayers(frontContainer, variantGeom.front, mode);
    renderBackLayers(backContainer, variantGeom.back, mode);
    bodySvg.setAttribute('data-layer-mode', mode.id);
    renderReadout(mode);
    syncAnimation();
  }

  function selectMode(modeId) {
    if (!modesById[modeId]) {
      return false;
    }
    state.modeId = modeId;
    if (overlayToggleBtn && overlayToggleBtn.getAttribute('aria-pressed') === 'false') {
      overlayToggleBtn.click();
    }
    renderAllLayers();
    return true;
  }

  function mountLayerBar() {
    if (document.getElementById('anatomy-layer-bar')) {
      return;
    }
    var bar = el('div', 'anatomy-layer-bar');
    bar.id = 'anatomy-layer-bar';

    var topRow = el('div', 'layer-bar-top');
    topRow.appendChild(el('span', 'tool-label', 'Anatomical Systems'));
    var btnGroup = el('div', 'layer-btn-group');
    btnGroup.setAttribute('role', 'group');
    btnGroup.setAttribute('aria-label', 'Anatomical system layers');

    var buttons = [];
    layersCfg.modes.forEach(function (mode) {
      var btn = el('button', 'mini-btn layer-btn', mode.label);
      btn.type = 'button';
      btn.setAttribute('data-layer-mode', mode.id);
      btn.setAttribute('aria-pressed', mode.id === state.modeId ? 'true' : 'false');
      btn.addEventListener('click', function () {
        selectMode(mode.id);
      });
      btnGroup.appendChild(btn);
      buttons.push(btn);
    });
    topRow.appendChild(btnGroup);
    bar.appendChild(topRow);

    var readout = el('div', 'anatomy-layer-readout');
    readout.id = 'anatomy-layer-readout';
    readout.setAttribute('aria-live', 'polite');

    var metaRow = el('div', 'layer-readout-head');
    var titleEl = el('strong', 'layer-readout-title', '');
    var cadenceEl = el('span', 'layer-cadence', '');
    cadenceEl.id = 'physio-cadence-badge';
    metaRow.appendChild(titleEl);
    metaRow.appendChild(cadenceEl);
    readout.appendChild(metaRow);

    var summaryEl = el('p', 'layer-readout-summary', '');
    readout.appendChild(summaryEl);

    var chipsEl = el('div', 'layer-landmark-chips');
    readout.appendChild(chipsEl);

    var sensorEl = el('p', 'layer-readout-note', '');
    readout.appendChild(sensorEl);

    var citeEl = el('cite', 'cite-src layer-readout-cite', '');
    readout.appendChild(citeEl);

    bar.appendChild(readout);
    svgStage.insertAdjacentElement('afterend', bar);

    uiNodes = {
      bar: bar,
      buttons: buttons,
      title: titleEl,
      cadence: cadenceEl,
      summary: summaryEl,
      chips: chipsEl,
      sensorNote: sensorEl,
      citation: citeEl,
    };
  }

  function syncFromControllers() {
    var nextFig = bodySvg.getAttribute('data-figure') || state.figureId;
    var nextView = state.view;
    var sensorySt = getSensoryState();
    if (sensorySt && (sensorySt.view === 'front' || sensorySt.view === 'back')) {
      nextView = sensorySt.view;
    }
    var changed = nextFig !== state.figureId || nextView !== state.view;
    state.figureId = nextFig;
    state.view = nextView;
    if (changed) {
      renderAllLayers();
    } else {
      syncAnimation();
    }
  }

  document.addEventListener('fluctara:anatomy-sync', syncFromControllers);
  document.addEventListener('fluctara:sensory-sync', syncFromControllers);
  document.addEventListener('visibilitychange', syncAnimation);
  window.addEventListener('pagehide', stopAnimation);

  if (motionMedia && motionMedia.addEventListener) {
    motionMedia.addEventListener('change', syncAnimation);
  }
  if (typeof MutationObserver === 'function') {
    var motionObserver = new MutationObserver(syncAnimation);
    motionObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-motion'],
    });
  }

  window.FLUCTARA_LAYERS_CONTROLLER = Object.freeze({
    selectMode: selectMode,
    getMode: function () {
      return state.modeId;
    },
    isAnimating: function () {
      return animRunning;
    },
  });

  mountLayerBar();
  syncFromControllers();
  renderAllLayers();
})();

// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Clinical figure variants, placement notes & EEG 10-20 montage controller
(function () {
  'use strict';

  var snapshot = window.FLUCTARA_BODY_MAP;
  if (!snapshot || !snapshot.anatomy) {
    return;
  }

  var anatomy = snapshot.anatomy;
  var bodySvg = document.getElementById('body-svg');
  var bodySil = document.getElementById('body-sil');
  var internalFrontOrgans = document.getElementById('internal-front-organs');
  var internalBackOrgans = document.getElementById('internal-back-organs');
  var frontLandmarks = document.getElementById('variant-landmarks-front');
  var backLandmarks = document.getElementById('variant-landmarks-back');
  var spineBackEl = document.getElementById('variant-spine-back');
  var strapPathEl = document.getElementById('chest-strap-line');
  var viewFrontEl = document.getElementById('view-front');
  var viewBackEl = document.getElementById('view-back');
  var figureReadoutEl = document.getElementById('figure-alt-readout');
  var placeListEl = document.getElementById('placement-notes-list');
  var physListEl = document.getElementById('physiology-notes-list');
  var altsListEl = document.getElementById('figure-alts');
  var eegSvg = document.getElementById('eeg-1020-svg');
  var eegMetaEl = document.getElementById('eeg-meta');
  var mobileStripEl = document.getElementById('mobile-site-strip');

  var figuresById = Object.create(null);
  anatomy.figures.forEach(function (fig) {
    figuresById[fig.id] = fig;
  });

  var propsById = Object.create(null);
  anatomy.proportions.forEach(function (prop) {
    propsById[prop.id] = prop;
  });

  var montagesById = Object.create(null);
  anatomy.eeg_montages.forEach(function (m) {
    montagesById[m.device_type] = m;
  });

  var state = {
    view: 'front',
    figureId: anatomy.default_figure || 'neutral',
    proportionId: anatomy.default_proportion || 'standard',
    montageId: anatomy.eeg_montages[0] ? anatomy.eeg_montages[0].device_type : 'muse_2',
  };

  function loadStoredPreference() {
    try {
      var raw = window.localStorage && window.localStorage.getItem(anatomy.storage_key);
      if (!raw) {
        return;
      }
      var parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') {
        if (parsed.figure && figuresById[parsed.figure]) {
          state.figureId = parsed.figure;
        }
        if (parsed.proportion && propsById[parsed.proportion]) {
          state.proportionId = parsed.proportion;
        }
      }
    } catch (_err) {
      /* Degrade safely when storage is blocked or private browsing refuses writes. */
    }
  }

  function savePreference() {
    try {
      if (window.localStorage) {
        window.localStorage.setItem(
          anatomy.storage_key,
          JSON.stringify({ figure: state.figureId, proportion: state.proportionId })
        );
      }
    } catch (_err) {
      /* Ignore storage quota or private-mode refusal. */
    }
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

  function renderPlacementNotes() {
    if (!placeListEl) {
      return;
    }
    var sorted = anatomy.placement_notes.slice().sort(function (a, b) {
      var aMatch = a.variants.indexOf(state.figureId) !== -1 ? 0 : 1;
      var bMatch = b.variants.indexOf(state.figureId) !== -1 ? 0 : 1;
      return aMatch - bMatch;
    });
    placeListEl.textContent = '';
    sorted.forEach(function (note) {
      var active = note.variants.indexOf(state.figureId) !== -1;
      var li = el('li', 'cite-item' + (active ? ' is-variant-match' : ''));
      li.setAttribute('data-note-id', note.id);
      var head = el('div', 'cite-head');
      head.appendChild(el('strong', '', note.title));
      if (active) {
        var figObj = figuresById[state.figureId];
        var tagText = figObj ? figObj.short_label + " · совпадение" : "Активно";
        head.appendChild(el('span', 'cite-badge', tagText));
      }
      li.appendChild(head);
      li.appendChild(el('p', 'cite-summary', note.summary));
      li.appendChild(el('cite', 'cite-src', note.citation));
      placeListEl.appendChild(li);
    });
  }

  function renderPhysiologyAndAlts() {
    if (physListEl) {
      physListEl.textContent = '';
      anatomy.physiology_notes.forEach(function (note) {
        var li = el('li', 'cite-item');
        li.setAttribute('data-phys-id', note.id);
        li.appendChild(el('strong', '', note.topic));
        li.appendChild(el('p', 'cite-summary', note.summary));
        li.appendChild(el('cite', 'cite-src', note.citation));
        physListEl.appendChild(li);
      });
    }
    if (altsListEl) {
      altsListEl.textContent = '';
      anatomy.figures.forEach(function (fig) {
        var li = el('li', 'cite-item');
        li.appendChild(el('strong', '', fig.label + ': '));
        li.appendChild(document.createTextNode(fig.text_alternative));
        altsListEl.appendChild(li);
      });
    }
  }

  function renderInternalGroup(target, organPath, zones) {
    if (!target) {
      return;
    }
    target.textContent = '';
    if (organPath) {
      target.appendChild(svgEl('path', { class: 'anatomy-organ', d: organPath }));
    }
    if (Array.isArray(zones)) {
      zones.forEach(function (rect) {
        if (Array.isArray(rect) && rect.length === 4) {
          target.appendChild(
            svgEl('rect', {
              class: 'anatomy-tactile-zone',
              x: rect[0],
              y: rect[1],
              width: rect[2],
              height: rect[3],
              rx: '6',
            })
          );
        }
      });
    }
  }

  function ensureReliefPath(viewEl, id, dValue) {
    if (!viewEl) {
      return;
    }
    var pathEl = document.getElementById(id);
    if (!pathEl) {
      pathEl = svgEl('path', { id: id, class: 'anatomy-relief', 'aria-hidden': 'true', d: '' });
      var internalEl = viewEl.querySelector('[data-internal="1"]');
      if (internalEl) {
        viewEl.insertBefore(pathEl, internalEl);
      } else {
        viewEl.appendChild(pathEl);
      }
    }
    pathEl.setAttribute('d', dValue || '');
  }

  function applyFigure() {
    var fig = figuresById[state.figureId] || anatomy.figures[0];
    var prop = propsById[state.proportionId] || anatomy.proportions[0];
    if (!fig || !prop) {
      return;
    }
    if (bodySil) {
      var silPath =
        state.view === 'back' && fig.silhouette_back_path
          ? fig.silhouette_back_path
          : fig.silhouette_path;
      bodySil.setAttribute('d', silPath);
    }
    ensureReliefPath(viewFrontEl, 'anatomy-relief-front', fig.relief_front);
    ensureReliefPath(viewBackEl, 'anatomy-relief-back', fig.relief_back);
    if (frontLandmarks) {
      frontLandmarks.setAttribute('d', fig.front_landmarks);
    }
    if (backLandmarks) {
      backLandmarks.setAttribute('d', fig.back_landmarks);
    }
    if (spineBackEl && fig.spine_back) {
      spineBackEl.setAttribute('d', fig.spine_back);
    }
    if (strapPathEl) {
      strapPathEl.setAttribute('d', fig.strap_path);
    }
    var zones = fig.tactile_zones || {};
    renderInternalGroup(internalFrontOrgans, fig.internal_front, zones.front);
    renderInternalGroup(internalBackOrgans, fig.internal_back, zones.back);
    var tx = 'translate(230 0) scale(' + prop.scale_x + ' 1) translate(-230 0)';
    if (viewFrontEl) {
      viewFrontEl.setAttribute('transform', tx);
    }
    if (viewBackEl) {
      viewBackEl.setAttribute('transform', tx);
    }
    if (bodySvg) {
      bodySvg.setAttribute('data-figure', fig.id);
      bodySvg.setAttribute('data-proportion', prop.id);
      bodySvg.setAttribute(
        'aria-label',
        fig.text_alternative + " Пропорции тела – " + prop.label + '.'
      );
    }
    if (figureReadoutEl) {
      figureReadoutEl.textContent =
        fig.short_label + ' · ' + prop.label + ' — ' + fig.strap_label;
    }
    document.querySelectorAll('.fig-btn').forEach(function (btn) {
      var pressed = btn.getAttribute('data-figure') === fig.id ? 'true' : 'false';
      btn.setAttribute('aria-pressed', pressed);
    });
    document.querySelectorAll('.prop-btn').forEach(function (btn) {
      var pressed = btn.getAttribute('data-proportion') === prop.id ? 'true' : 'false';
      btn.setAttribute('aria-pressed', pressed);
    });
    renderPlacementNotes();
    if (
      window.FLUCTARA_SENSORY_CONTROLLER &&
      typeof window.FLUCTARA_SENSORY_CONTROLLER.setAnatomyFrame === 'function'
    ) {
      window.FLUCTARA_SENSORY_CONTROLLER.setAnatomyFrame(fig.id, prop.scale_x, prop.id);
    }
    if (typeof CustomEvent === 'function') {
      document.dispatchEvent(
        new CustomEvent('fluctara:anatomy-sync', {
          detail: { figureId: fig.id, proportionId: prop.id, view: state.view },
        })
      );
    }
  }

  function renderEegMontage() {
    var montage = montagesById[state.montageId] || anatomy.eeg_montages[0];
    if (!montage || !eegSvg || !eegMetaEl) {
      return;
    }
    document.querySelectorAll('.eeg-btn').forEach(function (btn) {
      var pressed = btn.getAttribute('data-montage') === montage.device_type ? 'true' : 'false';
      btn.setAttribute('aria-pressed', pressed);
    });

    eegSvg.textContent = '';
    eegSvg.setAttribute(
      'aria-label',
      montage.label +
        " Международная схема расположения электродов на голове 10–20 – " +
        montage.electrodes.join(', ') +
        '. ' +
        montage.reference_label
    );

    // Clinical cranial contour: nasion nose marker, bilateral ears/mastoids, 10-20 guides.
    eegSvg.appendChild(svgEl('path', { class: 'eeg-nose', d: 'M130 42 L140 24 L150 42' }));
    eegSvg.appendChild(
      svgEl('path', { class: 'eeg-ear', d: 'M36 126 C26 132 26 156 36 164' })
    );
    eegSvg.appendChild(
      svgEl('path', { class: 'eeg-ear', d: 'M244 126 C254 132 254 156 244 164' })
    );
    eegSvg.appendChild(
      svgEl('circle', { class: 'eeg-head', cx: '140', cy: '144', r: '104' })
    );
    eegSvg.appendChild(svgEl('path', {
      class: 'eeg-meridians',
      'aria-hidden': 'true',
      d: 'M140 40 C60 59 60 229 140 248 C220 229 220 59 140 40 Z ' +
         'M36 144 C54 65 226 65 244 144 C226 223 54 223 36 144 Z',
    }));
    eegSvg.appendChild(
      svgEl('circle', { class: 'eeg-grid', cx: '140', cy: '144', r: '62' })
    );
    eegSvg.appendChild(
      svgEl('line', { class: 'eeg-grid', x1: '140', y1: '40', x2: '140', y2: '248' })
    );
    eegSvg.appendChild(
      svgEl('line', { class: 'eeg-grid', x1: '36', y1: '144', x2: '244', y2: '144' })
    );

    var orientLabels = [
      ['NASION', 140, 17, 'middle'],
      ['INION', 140, 271, 'middle'],
      ['L', 18, 119, 'middle'],
      ['R', 262, 119, 'middle'],
    ];
    orientLabels.forEach(function (item) {
      var t = svgEl('text', {
        class: 'eeg-orient',
        x: item[1],
        y: item[2],
        'text-anchor': item[3],
      });
      t.textContent = item[0];
      eegSvg.appendChild(t);
    });

    var coords = anatomy.eeg_10_20_coords;
    var activeSet = Object.create(null);
    montage.electrodes.forEach(function (name, idx) {
      activeSet[name] = idx + 1;
    });
    var refSet = Object.create(null);
    montage.reference.forEach(function (name) {
      refSet[name] = true;
    });

    // A temporal electrode has one position, even when the board uses its older name.
    Object.keys(coords).forEach(function (position) {
      var pt = coords[position];
      var alias = position === 'T7' ? 'T3' : position === 'T8' ? 'T4' : null;
      var site = alias && (activeSet[alias] || refSet[alias]) ? alias : position;
      var isActive = Boolean(activeSet[site]);
      var isRef = Boolean(refSet[site]);
      var cls = 'eeg-node' + (isActive ? ' is-active' : isRef ? ' is-ref' : '');
      var g = svgEl('g', { class: cls, 'data-electrode': site });
      var r = isActive ? 12.5 : isRef ? 10.5 : 4;
      g.appendChild(svgEl('circle', { class: 'eeg-dot', cx: pt.x, cy: pt.y, r: r }));
      if (isActive || isRef) {
        var lbl = svgEl('text', {
          class: isActive ? 'eeg-lbl-active' : 'eeg-lbl-ref',
          x: pt.x,
          y: pt.y + 0.5,
          'text-anchor': 'middle',
          'dominant-baseline': 'central',
        });
        lbl.textContent = site;
        g.appendChild(lbl);
      }
      var title = svgEl('title', {});
      title.textContent =
        site +
        (isActive
          ? " — Активный канал " + activeSet[site]
          : isRef
            ? " — Место референсного электрода или электрода смещения"
            : " — Стандартная точка системы 10–20");
      g.appendChild(title);
      eegSvg.appendChild(g);
    });

    eegMetaEl.textContent = '';
    var titleRow = el('div', 'eeg-meta-head');
    titleRow.appendChild(el('h3', 'eeg-meta-title', montage.display_name));
    titleRow.appendChild(
      el(
        'span',
        'cite-badge',
        montage.configurable ? "Настраиваемая схема 10–20 (показан стандартный вариант)" : "Фиксированная схема датчиков"
      )
    );
    eegMetaEl.appendChild(titleRow);

    eegMetaEl.appendChild(
      el(
        'p',
        'eeg-meta-stats',
        montage.channel_count +
          " каналов ЭЭГ · " +
          montage.sample_rate +
          ' Hz · ' +
          montage.reference_label
      )
    );

    var chipBox = el('div', 'eeg-chips');
    montage.electrodes.forEach(function (site, idx) {
      chipBox.appendChild(el('span', 'eeg-chip', "Канал " + (idx + 1) + ': ' + site));
    });
    eegMetaEl.appendChild(chipBox);

    if (montage.note) {
      eegMetaEl.appendChild(el('p', 'eeg-meta-note', montage.note));
    }
    eegMetaEl.appendChild(el('cite', 'cite-src', montage.citation));

    var devLink = el('a', 'cta-link eeg-jump', "Открыть {device} в руководстве".replace("{device}", montage.display_name));
    devLink.href = '#' + montage.device_type;
    eegMetaEl.appendChild(devLink);
  }

  function renderMobileSiteStrip() {
    if (!mobileStripEl) {
      return;
    }
    mobileStripEl.textContent = '';
    snapshot.interfaces.forEach(function (item) {
      var btn = el('button', 'mini-btn mob-site-btn', item.short_label);
      btn.type = 'button';
      btn.setAttribute('data-mob-site', item.id);
      btn.addEventListener('click', function () {
        if (window.FLUCTARA_SENSORY_CONTROLLER) {
          window.FLUCTARA_SENSORY_CONTROLLER.selectSite(item.id);
        }
        mobileStripEl.querySelectorAll('.mob-site-btn').forEach(function (other) {
          other.setAttribute('aria-pressed', other === btn ? 'true' : 'false');
        });
      });
      mobileStripEl.appendChild(btn);
    });
  }

  var mobileMedia = window.matchMedia ? window.matchMedia('(max-width: 640px)') : null;

  var framing = null;
  var crops = { head: '130 25 200 155', chest: '100 126 260 234' };

  function mountFraming() {
    var bar = document.querySelector('.atlas-trace');
    if (!bar) {
      return;
    }
    framing = el('select', 'atlas-framing');
    framing.setAttribute('aria-label', "Анатомическая деталь");
    ["Всё тело", "Голова", "Грудная клетка"].forEach(function (label, index) {
      var option = el('option', '', label);
      option.value = ['body', 'head', 'chest'][index];
      framing.appendChild(option);
    });
    bar.appendChild(framing);
    framing.addEventListener('change', syncResponsiveViewBox);
    // If keyboard focus leaves the crop, restore the full map before drawing its focus ring.
    bodySvg.addEventListener('focusin', function (event) {
      if (!crops[framing.value] || !event.target.querySelector) {
        return;
      }
      var hit = event.target.querySelector('.marker-hit');
      if (hit) {
        var frame = bodySvg.viewBox.baseVal;
        var y = Number(hit.getAttribute('cy'));
        var x = Number(hit.getAttribute('cx'));
        if (y < frame.y || y > frame.y + frame.height || x < frame.x || x > frame.x + frame.width) {
          framing.value = 'body';
          syncResponsiveViewBox();
        }
      }
    });
  }

  function syncResponsiveViewBox() {
    if (!bodySvg) {
      return;
    }
    var loopOn = bodySvg.getAttribute('data-loop-active') === '1';
    if (framing) {
      framing.hidden = loopOn;
      if (loopOn) {
        framing.value = 'body';
      }
      bodySvg.setAttribute('data-frame', framing.value);
      if (crops[framing.value]) {
        bodySvg.setAttribute('viewBox', crops[framing.value]);
        return;
      }
    }
    var compactFrame = loopOn ? '0 14 460 730' : '24 22 412 714';
    bodySvg.setAttribute('viewBox', mobileMedia && mobileMedia.matches ? compactFrame : '-166 0 792 760');
  }

  document.querySelectorAll('.fig-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var next = btn.getAttribute('data-figure');
      if (next && figuresById[next]) {
        state.figureId = next;
        savePreference();
        applyFigure();
      }
    });
  });

  document.querySelectorAll('.prop-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var next = btn.getAttribute('data-proportion');
      if (next && propsById[next]) {
        state.proportionId = next;
        savePreference();
        applyFigure();
      }
    });
  });

  document.querySelectorAll('.eeg-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var next = btn.getAttribute('data-montage');
      if (next && montagesById[next]) {
        state.montageId = next;
        renderEegMontage();
      }
    });
  });

  if (mobileMedia && mobileMedia.addEventListener) {
    mobileMedia.addEventListener('change', syncResponsiveViewBox);
  }

  function syncHashMontage() {
    var raw = (window.location.hash || '').replace(/^#/, '').trim().replace(/-/g, '_');
    if (montagesById[raw]) {
      state.montageId = raw;
      renderEegMontage();
    }
  }

  window.FLUCTARA_ANATOMY_CONTROLLER = Object.freeze({
    syncView: function (view) {
      if (view === 'front' || view === 'back') {
        state.view = view;
        applyFigure();
        return true;
      }
      return false;
    },
    selectFigure: function (figId) {
      if (figuresById[figId]) {
        state.figureId = figId;
        savePreference();
        applyFigure();
        return true;
      }
      return false;
    },
    selectProportion: function (propId) {
      if (propsById[propId]) {
        state.proportionId = propId;
        savePreference();
        applyFigure();
        return true;
      }
      return false;
    },
    selectMontage: function (deviceType) {
      if (montagesById[deviceType]) {
        state.montageId = deviceType;
        renderEegMontage();
        return true;
      }
      return false;
    },
    syncViewBox: syncResponsiveViewBox,
    getState: function () {
      return {
        view: state.view,
        figureId: state.figureId,
        proportionId: state.proportionId,
      };
    },
  });

  // Use the same posterior illustration as Devices. Keep the inline planes
  // beneath it for standalone documents that cannot load external symbols.
  function posteriorRelief() {
    var group = svgEl('g', {
      class: 'surface-relief',
      'clip-path': 'url(#surface-outline)',
      'aria-hidden': 'true',
    });
    var gradient = svgEl('radialGradient', { id: 'back-light', fx: '30%', fy: '27%', r: '62%' });
    ['#76d5e0', '#4289a4', '#295975', '#17384e', '#102d43'].forEach(function (ink, i) {
      gradient.appendChild(svgEl('stop', { offset: i / 4, 'stop-color': ink }));
    });
    group.appendChild(gradient);
    group.appendChild(svgEl('use', { href: '#body-sil', fill: '#102d43' }));
    group.appendChild(svgEl('ellipse', {
      cx: 230, cy: 85, rx: 38, ry: 48, fill: 'url(#tone-surface)',
    }));
    var planes = [
      'M230 105 Q202 140 146 170 Q179 176 226 255 Z',
      'M161 172 Q193 179 211 182 L207 239 Q174 212 161 172 Z',
      'M160 185 Q182 215 215 240 Q213 281 223 325 Q185 306 160 185 Z',
      'M217 196 Q206 275 219 326 L228 349 L227 239 Z',
      'M168 170 Q130 163 132 239 L161 207 Z',
      'M158 205 Q137 226 121 292 Q147 295 158 205 Z',
      'M121 292 Q104 307 98 391 Q130 331 134 293 Z',
      'M99 382 Q74 417 87 456 Q109 438 114 393 Z',
      'M167 322 Q218 302 228 367 Q227 408 167 383 Q154 352 167 322 Z',
      'M163 373 Q165 463 189 518 Q208 452 185 388 Z',
      'M188 390 Q205 458 211 514 Q227 451 225 374 Z',
      'M186 522 Q158 573 201 644 Q207 584 186 522 Z',
      'M209 517 Q225 569 203 635 Q183 568 209 517 Z',
      'M197 589 Q201 685 212 704 Q222 690 197 589 Z',
      'M183 695 Q199 682 214 698 L222 733 L181 733 Z',
    ];
    var side = svgEl('g', { id: 'back-planes', fill: 'url(#back-light)' });
    planes.forEach(function (d) { side.appendChild(svgEl('path', { d: d })); });
    group.appendChild(side);
    group.appendChild(svgEl('use', { href: '#back-planes', transform: 'translate(460 0) scale(-1 1)' }));
    group.appendChild(svgEl('use', {
      href: "/assets/sensory-relief.svg#posterior",
      width: 460,
      height: 760,
    }));
    return group;
  }

  // The same outline and frame transform clip the relief for all eighteen poses.
  function mountRelief() {
    if (!bodySvg || !bodySil || !viewFrontEl || !viewBackEl) {
      return;
    }
    // Share the paint servers across views and keep the static map intact.
    function tone(name, radius, ink, stops) {
      var gradient = svgEl('radialGradient', {
        id: 'tone-' + name, r: radius, fx: '32%', fy: '23%', color: 'var(--' + ink + ')',
      });
      stops.forEach(function (stop) {
        gradient.appendChild(svgEl('stop', { offset: stop[0], 'stop-opacity': stop[1] }));
      });
      bodySil.parentNode.appendChild(gradient);
    }
    tone('surface', '61%', 'dir-measure', [[0, .22], [.68, .06], [1, .26]]);
    tone('lung', '74%', 'dir-measure', [[0, .65], [1, .06]]);
    tone('heart', '74%', 'state-refused', [[0, 1], [1, .06]]);
    tone('muscle', '74%', 'dir-act', [[0, .35], [1, .06]]);
    var clip = svgEl('clipPath', { id: 'surface-outline' });
    clip.appendChild(svgEl('use', { href: '#body-sil' }));
    bodySil.parentNode.appendChild(clip);
    [viewFrontEl, viewBackEl].forEach(function (view) {
      var relief = view === viewBackEl ? posteriorRelief() : svgEl('image', {
        href: "/assets/sensory-relief.svg",
        width: 460,
        height: 760,
        'clip-path': 'url(#surface-outline)',
        'aria-hidden': 'true',
        class: 'surface-relief',
      });
      view.insertBefore(relief, view.querySelector('[data-internal="1"]'));
    });
  }

  mountRelief();
  mountFraming();
  loadStoredPreference();
  applyFigure();
  renderPhysiologyAndAlts();
  renderEegMontage();
  renderMobileSiteStrip();
  syncResponsiveViewBox();
  syncHashMontage();
  window.addEventListener('hashchange', syncHashMontage);
})();

// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Regional anatomical zoom plates & 32-site explorer (strict CSP, zero inline style)
(function () {
  'use strict';

  var snapshot = window.FLUCTARA_BODY_MAP;
  if (!snapshot || !snapshot.insets) {
    return;
  }

  var insets = snapshot.insets;
  var stageCard = document.querySelector('#body-atlas .stage-card');
  var internalFront = document.getElementById('internal-front');
  if (!stageCard) {
    return;
  }

  var wholeById = Object.create(null);
  snapshot.interfaces.forEach(function (item) {
    wholeById[item.id] = item;
  });

  var regionalById = Object.create(null);
  insets.regional_sites.forEach(function (item) {
    regionalById[item.id] = item;
  });

  var platesById = Object.create(null);
  insets.plates.forEach(function (plate) {
    platesById[plate.id] = plate;
  });

  var state = {
    activePlateId: null,
    selectedSiteId: null,
    lastTriggerBtn: null,
  };

  var ui = {
    bar: null,
    openBtns: Object.create(null),
    drawer: null,
    title: null,
    orient: null,
    closeBtn: null,
    svg: null,
    pills: null,
    readout: null,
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

  function getSiteRecord(siteId) {
    return regionalById[siteId] || wholeById[siteId] || null;
  }

  function mountWholeBodyReticles() {
    if (!internalFront || document.getElementById('inset-reticles-front')) {
      return;
    }
    var g = svgEl('g', {
      id: 'inset-reticles-front',
      class: 'inset-reticles',
      'aria-hidden': 'true',
    });
    if (Array.isArray(insets.reticles_front)) {
      insets.reticles_front.forEach(function (r) {
        g.appendChild(
          svgEl('ellipse', {
            class: 'inset-reticle-ring',
            'data-reticle-plate': r.plate_id,
            cx: r.cx,
            cy: r.cy,
            rx: r.rx,
            ry: r.ry,
          })
        );
      });
    }
    internalFront.appendChild(g);
  }

  function updateReticleHighlight() {
    document.querySelectorAll('#inset-reticles-front .inset-reticle-ring').forEach(function (ring) {
      var active = ring.getAttribute('data-reticle-plate') === state.activePlateId;
      ring.classList.toggle('is-active', active);
    });
  }

  function renderPinReadout(plate, siteId) {
    if (!ui.readout) {
      return;
    }
    ui.readout.textContent = '';
    var site = siteId ? getSiteRecord(siteId) : null;
    if (!site) {
      ui.readout.appendChild(el('strong', 'zoom-readout-title', plate.title));
      ui.readout.appendChild(el('p', 'zoom-readout-desc', plate.summary));
      ui.readout.appendChild(el('cite', 'cite-src', plate.citation));
      return;
    }
    var isReg = Boolean(regionalById[site.id]);
    var head = el('div', 'zoom-readout-head');
    head.appendChild(el('strong', 'zoom-readout-title', site.modality + ' — ' + site.site));
    head.appendChild(
      el(
        'span',
        'cite-badge' + (isReg ? ' is-regional-tag' : ''),
        isReg ? 'Regional / Ambient · Planned' : 'Whole-Body Anchor · ' + site.callout_status
      )
    );
    ui.readout.appendChild(head);
    ui.readout.appendChild(el('p', 'zoom-readout-desc', site.landmark_detail || site.summary));
    if (site.citation) {
      ui.readout.appendChild(el('cite', 'cite-src', site.citation));
    }
  }

  function selectSiteOnPlate(siteId, syncInspector) {
    var plate = state.activePlateId ? platesById[state.activePlateId] : null;
    if (!plate || !getSiteRecord(siteId)) {
      return false;
    }
    state.selectedSiteId = siteId;
    if (syncInspector && window.FLUCTARA_SENSORY_CONTROLLER) {
      window.FLUCTARA_SENSORY_CONTROLLER.selectSite(siteId);
    }
    if (ui.svg) {
      ui.svg.querySelectorAll('.inset-pin').forEach(function (pinEl) {
        var active = pinEl.getAttribute('data-inset-site') === siteId;
        pinEl.classList.toggle('is-selected', active);
        pinEl.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
    }
    if (ui.pills) {
      ui.pills.querySelectorAll('.zoom-site-pill').forEach(function (pillEl) {
        var active = pillEl.getAttribute('data-zoom-pill') === siteId;
        pillEl.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
    }
    renderPinReadout(plate, siteId);
    return true;
  }

  function renderActivePlate() {
    var plate = state.activePlateId ? platesById[state.activePlateId] : null;
    Object.keys(ui.openBtns).forEach(function (pid) {
      ui.openBtns[pid].setAttribute('aria-pressed', pid === state.activePlateId ? 'true' : 'false');
    });
    updateReticleHighlight();

    if (!plate || !ui.drawer || !ui.svg) {
      if (ui.drawer) {
        ui.drawer.hidden = true;
      }
      return;
    }

    ui.drawer.hidden = false;
    ui.drawer.setAttribute('data-active-plate', plate.id);
    ui.title.textContent = plate.title;
    ui.orient.textContent = plate.orientation;

    ui.svg.textContent = '';
    ui.svg.setAttribute('viewBox', plate.viewBox || '0 0 460 320');
    ui.svg.setAttribute('aria-label', plate.title + '. ' + plate.summary);

    var bgGroup = svgEl('g', { class: 'inset-anatomy', 'aria-hidden': 'true' });
    bgGroup.appendChild(svgEl('path', { class: 'inset-contour', d: plate.outline_path }));
    bgGroup.appendChild(svgEl('path', { class: 'inset-outline', d: plate.outline_path }));
    bgGroup.appendChild(svgEl('path', { class: 'inset-internal', d: plate.internal_path }));
    bgGroup.appendChild(svgEl('path', { class: 'inset-vessel', d: plate.vessel_nerve_path }));
    bgGroup.appendChild(svgEl('path', { class: 'inset-accent', d: plate.accent_path }));
    ui.svg.appendChild(bgGroup);

    var pinsGroup = svgEl('g', { class: 'inset-pins-layer' });
    ui.pills.textContent = '';

    plate.pins.forEach(function (pin) {
      var site = getSiteRecord(pin.site_id);
      var isActs = site && site.direction === 'acts';
      var isSelected = pin.site_id === state.selectedSiteId;
      var elbowX = pin.align === 'end' ? 136 : 324;
      var endX = pin.align === 'end' ? pin.lx + 4 : pin.lx - 4;
      var pts = pin.x + ',' + pin.y + ' ' + elbowX + ',' + pin.ly + ' ' + endX + ',' + pin.ly;

      var g = svgEl(
        'g',
        {
          class:
            'inset-pin' +
            (isActs ? ' is-acts' : ' is-measures') +
            (pin.is_regional ? ' is-regional' : ' is-whole') +
            (isSelected ? ' is-selected' : ''),
          'data-inset-site': pin.site_id,
          role: 'button',
          tabindex: '0',
          'aria-pressed': isSelected ? 'true' : 'false',
          'aria-label': pin.label + (site ? ' — ' + site.modality : ''),
        },
        pin.label + (site ? ' — ' + site.site : '')
      );
      g.appendChild(svgEl('polyline', { class: 'inset-leader', points: pts }));

      if (isActs) {
        g.appendChild(
          svgEl('rect', {
            class: 'inset-dot',
            x: (pin.x - 4.5).toFixed(1),
            y: (pin.y - 4.5).toFixed(1),
            width: '9',
            height: '9',
            transform: 'rotate(45 ' + pin.x + ' ' + pin.y + ')',
          })
        );
      } else {
        g.appendChild(
          svgEl('circle', {
            class: 'inset-dot',
            cx: pin.x,
            cy: pin.y,
            r: '5',
          })
        );
      }

      g.appendChild(
        svgEl('circle', {
          class: 'inset-hit',
          cx: pin.x,
          cy: pin.y,
          r: '11',
        })
      );

      var labelEl = svgEl('text', {
        class: 'inset-pin-label' + (pin.is_regional ? ' is-regional-lbl' : ''),
        x: pin.lx,
        y: (pin.ly + 3.2).toFixed(1),
        'text-anchor': pin.align,
      });
      labelEl.textContent = pin.label;
      g.appendChild(labelEl);

      g.addEventListener('click', function () {
        selectSiteOnPlate(pin.site_id, true);
      });
      g.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          selectSiteOnPlate(pin.site_id, true);
        }
      });
      pinsGroup.appendChild(g);

      var pill = el(
        'button',
        'mini-btn zoom-site-pill' + (pin.is_regional ? ' is-regional-pill' : ''),
        (pin.is_regional ? '○ ' : '● ') + pin.label
      );
      pill.type = 'button';
      pill.setAttribute('data-zoom-pill', pin.site_id);
      pill.setAttribute('aria-pressed', isSelected ? 'true' : 'false');
      pill.addEventListener('click', function () {
        selectSiteOnPlate(pin.site_id, true);
      });
      ui.pills.appendChild(pill);
    });

    ui.svg.appendChild(pinsGroup);
    renderPinReadout(plate, state.selectedSiteId);
  }

  function openPlate(plateId, triggerBtn, initialSiteId) {
    if (!platesById[plateId]) {
      return false;
    }
    if (triggerBtn) {
      state.lastTriggerBtn = triggerBtn;
    } else if (ui.openBtns[plateId]) {
      state.lastTriggerBtn = ui.openBtns[plateId];
    }
    state.activePlateId = plateId;
    var plate = platesById[plateId];
    var validInPlate =
      initialSiteId &&
      plate.pins.some(function (p) {
        return p.site_id === initialSiteId;
      });
    state.selectedSiteId = validInPlate ? initialSiteId : null;
    renderActivePlate();
    if (validInPlate) {
      selectSiteOnPlate(initialSiteId, true);
    }
    return true;
  }

  function closeDrawer(restoreFocus) {
    if (!state.activePlateId) {
      return false;
    }
    var targetBtn = state.lastTriggerBtn || ui.openBtns[state.activePlateId] || null;
    state.activePlateId = null;
    state.selectedSiteId = null;
    renderActivePlate();
    if (restoreFocus && targetBtn && typeof targetBtn.focus === 'function') {
      targetBtn.focus();
    }
    return true;
  }

  function selectRegionalSite(siteId) {
    var reg = regionalById[siteId];
    if (!reg) {
      return false;
    }
    return openPlate(reg.plate_id, ui.openBtns[reg.plate_id], reg.id);
  }

  function mountRegionalWorkbench() {
    if (document.getElementById('regional-zoom-bar')) {
      return;
    }
    var anchorAfter =
      document.getElementById('anatomy-layer-bar') || stageCard.querySelector('.svg-stage');
    if (!anchorAfter) {
      return;
    }

    var bar = el('div', 'regional-zoom-bar');
    bar.id = 'regional-zoom-bar';

    var counts = insets.counts || { whole_body: 19, regional_and_ambient: 13, total_mapped: 32 };
    var label = el(
      'span',
      'tool-label',
      'Regional Zoom (' +
        counts.total_mapped +
        ' Sites: ' +
        counts.whole_body +
        ' Whole-Body + ' +
        counts.regional_and_ambient +
        ' Regional / Ambient)'
    );
    bar.appendChild(label);

    var btnGroup = el('div', 'zoom-btn-group');
    btnGroup.setAttribute('role', 'group');
    btnGroup.setAttribute('aria-label', 'Open regional anatomical zoom plate');

    insets.plates.forEach(function (plate) {
      var btn = el('button', 'mini-btn inset-open-btn', 'Zoom: ' + plate.short_title);
      btn.type = 'button';
      btn.setAttribute('data-inset-open', plate.id);
      btn.setAttribute('aria-pressed', 'false');
      btn.addEventListener('click', function () {
        if (state.activePlateId === plate.id) {
          closeDrawer(false);
        } else {
          openPlate(plate.id, btn, null);
        }
      });
      btnGroup.appendChild(btn);
      ui.openBtns[plate.id] = btn;
    });
    bar.appendChild(btnGroup);

    var drawer = el('section', 'regional-zoom-drawer');
    drawer.id = 'regional-zoom-drawer';
    drawer.hidden = true;
    drawer.setAttribute('aria-labelledby', 'zoom-drawer-title');

    var head = el('div', 'zoom-drawer-head');
    var titles = el('div', 'zoom-drawer-titles');
    var titleEl = el('h3', 'zoom-drawer-title', '');
    titleEl.id = 'zoom-drawer-title';
    var orientEl = el('span', 'zoom-drawer-orient', '');
    titles.appendChild(titleEl);
    titles.appendChild(orientEl);
    head.appendChild(titles);

    var closeBtn = el('button', 'mini-btn zoom-close-btn', 'Close Zoom (Esc)');
    closeBtn.type = 'button';
    closeBtn.id = 'zoom-close-btn';
    closeBtn.addEventListener('click', function () {
      closeDrawer(true);
    });
    head.appendChild(closeBtn);
    drawer.appendChild(head);

    var svgWrap = el('div', 'zoom-svg-stage');
    var zoomSvg = svgEl('svg', {
      id: 'regional-zoom-svg',
      class: 'regional-zoom-svg',
      viewBox: '0 0 460 320',
      role: 'group',
      'aria-label': 'Regional anatomical zoom plate',
    });
    svgWrap.appendChild(zoomSvg);
    drawer.appendChild(svgWrap);

    var pillsEl = el('div', 'zoom-site-pills');
    pillsEl.setAttribute('role', 'group');
    pillsEl.setAttribute('aria-label', 'Select site on regional zoom plate');
    drawer.appendChild(pillsEl);

    var readoutEl = el('div', 'zoom-pin-readout');
    readoutEl.id = 'zoom-pin-readout';
    readoutEl.setAttribute('aria-live', 'polite');
    drawer.appendChild(readoutEl);

    drawer.appendChild(el('p', 'zoom-disclaimer', insets.disclaimer));

    anchorAfter.insertAdjacentElement('afterend', bar);
    bar.insertAdjacentElement('afterend', drawer);

    ui.bar = bar;
    ui.drawer = drawer;
    ui.title = titleEl;
    ui.orient = orientEl;
    ui.closeBtn = closeBtn;
    ui.svg = zoomSvg;
    ui.pills = pillsEl;
    ui.readout = readoutEl;
  }

  function mountRegionalDirectoryIndex() {
    var notesCol = document.querySelector('#anatomy-reference .anat-notes-col');
    if (!notesCol || document.getElementById('regional-sites-summary')) {
      return;
    }
    var fold = notesCol.querySelector(':scope > details.mobile-fold');
    var target = fold || notesCol;
    var details = el('details', 'device-tech regional-sites-details');
    details.id = 'regional-sites-summary';
    details.appendChild(
      el(
        'summary',
        '',
        'Extended regional & contactless ambient sites (+' +
          insets.regional_sites.length +
          ' planned · ' +
          insets.counts.total_mapped +
          ' total mapped)'
      )
    );
    var list = el('ul', 'cite-list');
    insets.regional_sites.forEach(function (site) {
      var li = el('li', 'cite-item');
      var link = el('a', 'cta-link zoom-index-link', site.modality);
      link.href = '#' + site.id;
      link.addEventListener('click', function (ev) {
        ev.preventDefault();
        selectRegionalSite(site.id);
        if (ui.drawer && typeof ui.drawer.scrollIntoView === 'function') {
          ui.drawer.scrollIntoView({ behavior: 'auto', block: 'nearest' });
        }
      });
      li.appendChild(link);
      li.appendChild(document.createTextNode(' — ' + site.site + ' (○ Planned). '));
      li.appendChild(el('cite', 'cite-src', site.citation));
      list.appendChild(li);
    });
    details.appendChild(list);
    target.appendChild(details);
  }

  function syncFromHash() {
    var raw = (window.location.hash || '').replace(/^#/, '').trim();
    if (!raw) {
      return;
    }
    if (regionalById[raw]) {
      selectRegionalSite(raw);
      return;
    }
    var hyphenated = raw.replace(/_/g, '-');
    if (regionalById[hyphenated]) {
      selectRegionalSite(hyphenated);
      return;
    }
    if (raw.indexOf('plate-') === 0) {
      var pid = raw.slice('plate-'.length);
      if (platesById[pid]) {
        openPlate(pid, ui.openBtns[pid], null);
      }
    }
  }

  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && state.activePlateId) {
      ev.preventDefault();
      closeDrawer(true);
    }
  });

  window.addEventListener('hashchange', syncFromHash);

  window.FLUCTARA_INSETS_CONTROLLER = Object.freeze({
    openPlate: function (plateId) {
      return openPlate(plateId, ui.openBtns[plateId], null);
    },
    closeDrawer: function () {
      return closeDrawer(true);
    },
    selectRegionalSite: selectRegionalSite,
    getActivePlate: function () {
      return state.activePlateId;
    },
  });

  mountWholeBodyReticles();
  mountRegionalWorkbench();
  mountRegionalDirectoryIndex();
  syncFromHash();
})();

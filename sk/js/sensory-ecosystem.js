// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Universal manufacturer ecosystem & modality reference explorer (strict CSP)
(function () {
  'use strict';

  var snapshot = window.FLUCTARA_BODY_MAP;
  if (!snapshot || !snapshot.ecosystem) {
    return;
  }

  var eco = snapshot.ecosystem;
  var counts = eco.summary_counts;
  var PAGE_SIZE = 12;

  var tierById = Object.create(null);
  eco.access_tiers.forEach(function (t) {
    tierById[t.id] = t;
  });

  var segById = Object.create(null);
  eco.segments.forEach(function (s) {
    segById[s.id] = s;
  });

  var regionalSiteIds = Object.create(null);
  if (snapshot.insets && Array.isArray(snapshot.insets.regional_sites)) {
    snapshot.insets.regional_sites.forEach(function (site) {
      regionalSiteIds[site.id] = true;
    });
  }

  var state = {
    query: '',
    tier: 'all',
    segment: 'all',
    shown: PAGE_SIZE,
    modTab: 'sensing',
  };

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

  function locateOnBodyMap(siteId) {
    var insetsCtrl = window.FLUCTARA_INSETS_CONTROLLER;
    var mapCtrl = window.FLUCTARA_SENSORY_CONTROLLER;
    if (regionalSiteIds[siteId] && insetsCtrl && typeof insetsCtrl.selectRegionalSite === 'function') {
      insetsCtrl.selectRegionalSite(siteId);
      var drawer = document.getElementById('regional-zoom-drawer');
      if (drawer && typeof drawer.scrollIntoView === 'function') {
        drawer.scrollIntoView({ behavior: 'auto', block: 'center' });
      }
      return;
    }
    if (mapCtrl && typeof mapCtrl.selectSite === 'function') {
      mapCtrl.selectSite(siteId);
    }
    var atlas = document.getElementById('body-atlas');
    if (atlas && typeof atlas.scrollIntoView === 'function') {
      atlas.scrollIntoView({ behavior: 'auto', block: 'start' });
    }
  }

  function mountTargetContainer() {
    var sec = document.getElementById('for-researchers');
    if (!sec) {
      return null;
    }
    var fold = sec.querySelector(':scope > details.mobile-fold');
    return fold || sec;
  }

  function tierClass(tierId) {
    if (tierId === 'works_today') {
      return 'eco-tier-works';
    }
    if (tierId === 'open_bridge') {
      return 'eco-tier-bridge';
    }
    if (tierId === 'excluded_boundary') {
      return 'eco-tier-excluded';
    }
    return 'eco-tier-planned';
  }

  function modStatusLabel(status) {
    if (status === 'works_today') {
      return snapshot.status_labels.works_today.glyph + ' ' + snapshot.status_labels.works_today.label;
    }
    if (status === 'excluded_boundary') {
      return "⊘ Mimo rozsahu (vymedzenie hranice)";
    }
    return "○ Plánované";
  }

  function buildEcosystemExplorer() {
    var wrap = el('section', 'eco-explorer');
    wrap.id = 'ecosystem-explorer';
    wrap.setAttribute('aria-labelledby', 'eco-heading');

    var head = el('div', 'table-section-head');
    var titleBox = el('div', '');
    var h3 = el(
      'h3',
      'eco-title',
      "Senzorika a svetový prehľad výrobcov ({all} výrobcov · metódy snímania: {sensing} · metódy pôsobenia: {actuation})".replace("{all}", counts.total_manufacturers).replace("{sensing}", counts.sensing_modalities).replace("{actuation}", counts.actuation_modalities)
    );
    h3.id = 'eco-heading';
    titleBox.appendChild(h3);
    head.appendChild(titleBox);
    var countOut = el('span', 'count-status', '');
    countOut.id = 'eco-count';
    countOut.setAttribute('aria-live', 'polite');
    head.appendChild(countOut);
    wrap.appendChild(head);

    wrap.appendChild(el('p', 'eco-disclaimer', eco.disclaimer));

    var stats = el('div', 'eco-stats-strip');
    [
      ["Výrobcovia", String(counts.total_manufacturers)],
      ["Metódy snímania", String(counts.sensing_modalities)],
      ["Metódy pôsobenia", String(counts.actuation_modalities)],
      ["Rozsah neinvazívneho snímania", String(counts.in_sensory_scope)],
      ["Mimo rozsahu (vymedzenie hranice)", String(counts.excluded_boundary)],
    ].forEach(function (pair) {
      var chip = el('div', 'eco-stat');
      chip.appendChild(el('span', 'eco-stat-k', pair[0]));
      chip.appendChild(el('strong', 'eco-stat-v', pair[1]));
      stats.appendChild(chip);
    });
    wrap.appendChild(stats);

    var controls = el('div', 'eco-controls');
    var searchWrap = el('label', 'facet-search-wrap');
    searchWrap.setAttribute('for', 'eco-search');
    searchWrap.appendChild(el('span', 'sr-only', "Hľadať v prehľade výrobcov"));
    var searchInp = document.createElement('input');
    searchInp.type = 'search';
    searchInp.id = 'eco-search';
    searchInp.className = 'facet-search';
    searchInp.placeholder = "Hľadať medzi viac ako 150 výrobcami, modelmi, protokolmi či metódami…";
    searchWrap.appendChild(searchInp);
    controls.appendChild(searchWrap);

    var filterRow = el('div', 'eco-filter-row');

    var tierGroup = el('div', 'eco-pill-group');
    tierGroup.setAttribute('role', 'group');
    tierGroup.setAttribute('aria-label', "Filtrovať podľa stavu integrácie alebo rozsahu");
    var allTierBtn = el(
      'button',
      'mini-btn eco-tier-btn',
      "Všetci ({all})".replace("{all}", counts.total_manufacturers)
    );
    allTierBtn.type = 'button';
    allTierBtn.setAttribute('data-eco-tier', 'all');
    allTierBtn.setAttribute('aria-pressed', 'true');
    tierGroup.appendChild(allTierBtn);
    eco.access_tiers.forEach(function (tier) {
      var btn = el(
        'button',
        'mini-btn eco-tier-btn',
        tier.short_label + ' (' + counts.by_access_tier[tier.id] + ')'
      );
      btn.type = 'button';
      btn.setAttribute('data-eco-tier', tier.id);
      btn.setAttribute('aria-pressed', 'false');
      tierGroup.appendChild(btn);
    });
    filterRow.appendChild(tierGroup);

    var segLabel = el('label', 'ff eco-seg-wrap');
    segLabel.appendChild(el('span', '', "Skupina"));
    var segSelect = document.createElement('select');
    segSelect.id = 'eco-segment';
    var allOpt = document.createElement('option');
    allOpt.value = 'all';
    allOpt.textContent = "Všetkých 10 skupín hardvéru";
    segSelect.appendChild(allOpt);
    eco.segments.forEach(function (seg) {
      var opt = document.createElement('option');
      opt.value = seg.id;
      opt.textContent = seg.label;
      segSelect.appendChild(opt);
    });
    segLabel.appendChild(segSelect);
    filterRow.appendChild(segLabel);

    var resetBtn = el('button', 'mini-btn', "Zrušiť filtre");
    resetBtn.type = 'button';
    resetBtn.id = 'eco-reset';
    filterRow.appendChild(resetBtn);

    controls.appendChild(filterRow);
    wrap.appendChild(controls);

    var cardsEl = el('div', 'eco-cards');
    cardsEl.id = 'eco-cards';
    cardsEl.setAttribute('aria-live', 'polite');
    wrap.appendChild(cardsEl);

    var pager = el('div', 'dir-pager');
    pager.id = 'eco-pager';
    pager.hidden = true;
    var moreBtn = el('button', 'mini-btn', "Zobraziť ďalších výrobcov");
    moreBtn.type = 'button';
    moreBtn.id = 'eco-more-btn';
    pager.appendChild(moreBtn);
    wrap.appendChild(pager);

    var modDetails = document.createElement('details');
    modDetails.className = 'eco-mod-details';
    modDetails.id = 'eco-modality-matrix';
    var modSummary = document.createElement('summary');
    modSummary.textContent =
      "Úplné členenie metód (biofyzikálne snímanie: {sensing} · senzorické pôsobenie vrátane vylúčených metód: {actuation})".replace("{sensing}", counts.sensing_modalities).replace("{actuation}", counts.actuation_modalities);
    modDetails.appendChild(modSummary);

    var modBody = el('div', 'eco-mod-body');
    var modTabs = el('div', 'eco-pill-group');
    modTabs.setAttribute('role', 'group');
    modTabs.setAttribute('aria-label', "Kategória metód");
    var senseTab = el(
      'button',
      'mini-btn eco-mod-tab',
      "Metódy snímania ({sensing})".replace("{sensing}", counts.sensing_modalities)
    );
    senseTab.type = 'button';
    senseTab.setAttribute('data-eco-mod-tab', 'sensing');
    senseTab.setAttribute('aria-pressed', 'true');
    var actTab = el(
      'button',
      'mini-btn eco-mod-tab',
      "Metódy pôsobenia ({actuation})".replace("{actuation}", counts.actuation_modalities)
    );
    actTab.type = 'button';
    actTab.setAttribute('data-eco-mod-tab', 'actuation');
    actTab.setAttribute('aria-pressed', 'false');
    modTabs.appendChild(senseTab);
    modTabs.appendChild(actTab);
    modBody.appendChild(modTabs);

    var modTableWrap = el('div', 'table-wrap');
    var modTable = el('table', 'sensory-table eco-mod-table');
    modTable.appendChild(el('caption', 'sr-only', "Metódy biofyzikálneho snímania a pôsobenia"));
    var thead = document.createElement('thead');
    var headTr = document.createElement('tr');
    ["Trieda", "Metóda", "Frekvencia a jednotka SI", "Stav", "Rozsah a miesto na tele"].forEach(function (col) {
      var th = el('th', '', col);
      th.setAttribute('scope', 'col');
      headTr.appendChild(th);
    });
    thead.appendChild(headTr);
    modTable.appendChild(thead);
    var modTbody = document.createElement('tbody');
    modTbody.id = 'eco-mod-tbody';
    modTable.appendChild(modTbody);
    modTableWrap.appendChild(modTable);
    modBody.appendChild(modTableWrap);
    modDetails.appendChild(modBody);
    wrap.appendChild(modDetails);

    function renderModalityTable() {
      var rows = state.modTab === 'actuation' ? eco.actuation_modalities : eco.sensing_modalities;
      senseTab.setAttribute('aria-pressed', state.modTab === 'sensing' ? 'true' : 'false');
      actTab.setAttribute('aria-pressed', state.modTab === 'actuation' ? 'true' : 'false');
      modTbody.textContent = '';
      rows.forEach(function (row) {
        var tr = document.createElement('tr');
        tr.setAttribute('data-mod-status', row.status);
        tr.appendChild(el('td', 'tm', row.biophysical_class));
        var th = el('th', '', row.name);
        th.setAttribute('scope', 'row');
        tr.appendChild(th);
        tr.appendChild(el('td', 'tm', row.rate_and_unit));
        var stTd = document.createElement('td');
        stTd.appendChild(
          el(
            'span',
            'eco-badge ' +
              (row.status === 'works_today'
                ? 'eco-tier-works'
                : row.status === 'excluded_boundary'
                  ? 'eco-tier-excluded'
                  : 'eco-tier-planned'),
            modStatusLabel(row.status)
          )
        );
        tr.appendChild(stTd);
        var noteTd = document.createElement('td');
        noteTd.appendChild(el('span', 'eco-mod-note', row.boundary_note + ' '));
        var loc = el('button', 'mini-btn eco-loc-inline', "Nájsť miesto");
        loc.type = 'button';
        loc.addEventListener('click', function () {
          locateOnBodyMap(row.site_id);
        });
        noteTd.appendChild(loc);
        tr.appendChild(noteTd);
        modTbody.appendChild(tr);
      });
    }

    function matches(item) {
      if (state.tier !== 'all' && item.access_tier !== state.tier) {
        return false;
      }
      if (state.segment !== 'all' && item.segment !== state.segment) {
        return false;
      }
      if (state.query) {
        var hay = (
          item.name +
          ' ' +
          item.region +
          ' ' +
          item.models +
          ' ' +
          item.modalities.join(' ') +
          ' ' +
          item.transports.join(' ') +
          ' ' +
          item.qualification_note +
          ' ' +
          (segById[item.segment] ? segById[item.segment].label : '')
        ).toLowerCase();
        if (hay.indexOf(state.query) === -1) {
          return false;
        }
      }
      return true;
    }

    function renderManufacturers() {
      var filtered = eco.manufacturers.filter(matches);
      var visible = filtered.slice(0, state.shown);
      countOut.textContent =
        "Zobrazené výsledky: {visible} z {total} (spolu {all} výrobcov)".replace("{visible}", visible.length).replace("{total}", filtered.length).replace("{all}", counts.total_manufacturers);

      cardsEl.textContent = '';
      if (!visible.length) {
        cardsEl.appendChild(
          el('p', 'dir-empty', "Zvoleným filtrom nevyhovuje žiadny výrobca. Všetkých zobrazíte zrušením filtrov.")
        );
      } else {
        visible.forEach(function (item) {
          var isExcluded = item.access_tier === 'excluded_boundary';
          var card = el('article', 'eco-card' + (isExcluded ? ' eco-card-excluded' : ''));
          card.setAttribute('data-eco-mfr', item.id);
          card.setAttribute('data-eco-tier', item.access_tier);

          var top = el('div', 'eco-card-top');
          top.appendChild(el('h4', 'eco-card-name', item.name));
          top.appendChild(el('span', 'eco-region', item.region));
          card.appendChild(top);

          var badges = el('div', 'eco-card-badges');
          var tierInfo = tierById[item.access_tier];
          badges.appendChild(
            el(
              'span',
              'eco-badge ' + tierClass(item.access_tier),
              tierInfo ? tierInfo.short_label : item.access_tier
            )
          );
          var segInfo = segById[item.segment];
          if (segInfo) {
            badges.appendChild(el('span', 'eco-badge eco-seg-tag', segInfo.label));
          }
          card.appendChild(badges);

          card.appendChild(el('p', 'eco-models', item.models));
          card.appendChild(
            el(
              'p',
              'eco-meta',
              "Modality – " +
                item.modalities.join(' · ') +
                " | Prenos – " +
                item.transports.join(', ')
            )
          );
          card.appendChild(el('p', 'eco-qual', item.qualification_note));

          var actions = el('div', 'eco-card-actions');
          var locBtn = el('button', 'mini-btn eco-loc-btn', "Nájsť na mape tela");
          locBtn.type = 'button';
          locBtn.setAttribute('data-eco-locate', item.site_ids[0]);
          locBtn.addEventListener('click', function () {
            locateOnBodyMap(item.site_ids[0]);
          });
          actions.appendChild(locBtn);

          if (Array.isArray(item.catalog_device_types) && item.catalog_device_types.length) {
            item.catalog_device_types.forEach(function (key) {
              var model = snapshot.catalog_devices[key];
              var label = model.display_name;
              if (model.public_status === 'planned') {
                label += ' · ' + snapshot.status_labels.planned.label;
              }
              var anchor = el('a', 'eco-cat-link', label + ' ↓');
              anchor.href = '#' + key;
              actions.appendChild(anchor);
            });
          }
          card.appendChild(actions);
          cardsEl.appendChild(card);
        });
      }

      var remaining = filtered.length - visible.length;
      pager.hidden = remaining <= 0;
      if (remaining > 0) {
        moreBtn.textContent = "Zobraziť ďalších výrobcov (zostáva {remaining})".replace("{remaining}", remaining);
      }

      tierGroup.querySelectorAll('.eco-tier-btn').forEach(function (b) {
        b.setAttribute(
          'aria-pressed',
          b.getAttribute('data-eco-tier') === state.tier ? 'true' : 'false'
        );
      });
    }

    searchInp.addEventListener('input', function () {
      state.query = searchInp.value.trim().toLowerCase();
      state.shown = PAGE_SIZE;
      renderManufacturers();
    });
    tierGroup.addEventListener('click', function (ev) {
      var btn = ev.target.closest('.eco-tier-btn');
      if (!btn) {
        return;
      }
      state.tier = btn.getAttribute('data-eco-tier') || 'all';
      state.shown = PAGE_SIZE;
      renderManufacturers();
    });
    segSelect.addEventListener('change', function () {
      state.segment = segSelect.value || 'all';
      state.shown = PAGE_SIZE;
      renderManufacturers();
    });
    resetBtn.addEventListener('click', function () {
      state.query = '';
      state.tier = 'all';
      state.segment = 'all';
      state.shown = PAGE_SIZE;
      searchInp.value = '';
      segSelect.value = 'all';
      renderManufacturers();
    });
    moreBtn.addEventListener('click', function () {
      state.shown += PAGE_SIZE;
      renderManufacturers();
    });
    senseTab.addEventListener('click', function () {
      state.modTab = 'sensing';
      renderModalityTable();
    });
    actTab.addEventListener('click', function () {
      state.modTab = 'actuation';
      renderModalityTable();
    });

    renderManufacturers();
    renderModalityTable();
    return wrap;
  }

  function handleHash() {
    var hash = (window.location.hash || '').replace(/^#/, '');
    if (hash !== 'ecosystem-explorer' && hash !== 'eco-modality-matrix') {
      return;
    }
    var sec = document.getElementById('for-researchers');
    if (sec) {
      var fold = sec.querySelector(':scope > details.mobile-fold');
      if (fold) {
        fold.open = true;
      }
    }
    var target = document.getElementById(hash);
    if (target && typeof target.scrollIntoView === 'function') {
      target.scrollIntoView({ behavior: 'auto', block: 'start' });
    }
  }

  function mount() {
    var target = mountTargetContainer();
    if (!target || document.getElementById('ecosystem-explorer')) {
      return;
    }
    var missingCta = target.querySelector('#missing-device');
    var explorer = buildEcosystemExplorer();
    if (missingCta) {
      target.insertBefore(explorer, missingCta);
    } else {
      target.appendChild(explorer);
    }
    var jumpBar = document.getElementById('sensory-jump-bar');
    if (jumpBar && !jumpBar.querySelector('a[href="#ecosystem-explorer"]')) {
      var jumpLink = el('a', '', "Ekosystém zariadení");
      jumpLink.href = '#ecosystem-explorer';
      var invLink = jumpBar.querySelector('a[href="#table-heading"]');
      if (invLink) {
        jumpBar.insertBefore(jumpLink, invLink);
      } else {
        jumpBar.appendChild(jumpLink);
      }
    }
    handleHash();
  }

  mount();
  window.addEventListener('hashchange', handleHash);
})();

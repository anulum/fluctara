// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Sensory device guide, 7-facet catalogue search, qualification ladder, and deep links
(function () {
  'use strict';

  var snapshot = window.FLUCTARA_BODY_MAP;
  if (!snapshot || !snapshot.guide || !Array.isArray(snapshot.guide.device_directory)) {
    return;
  }

  var guide = snapshot.guide;
  var directory = guide.device_directory;
  var byDeviceType = Object.create(null);
  directory.forEach(function (dev) {
    byDeviceType[dev.device_type] = dev;
  });

  var loopById = Object.create(null);
  if (Array.isArray(snapshot.loops)) {
    snapshot.loops.forEach(function (lp) {
      if (lp && lp.id) {
        loopById[lp.id] = lp;
      }
    });
  }

  function resolveLoopId(rawId) {
    if (rawId.indexOf('loop-') !== 0) {
      return '';
    }
    var candidate = rawId.slice(5);
    return loopById[candidate] ? candidate : '';
  }

  var goalById = Object.create(null);
  guide.goals.forEach(function (g) {
    goalById[g.id] = g;
  });

  var statusMeta = {
    works_today: { cls: 's-works', label: snapshot.status_labels.works_today.glyph + ' ' + snapshot.status_labels.works_today.label },
    simulated: { cls: 's-sim', label: "◈ Simulato" },
    planned: { cls: 's-planned', label: "○ In programma" },
  };

  var mobileMedia = window.matchMedia ? window.matchMedia('(max-width: 640px)') : null;
  function isPhone() {
    return Boolean(mobileMedia && mobileMedia.matches);
  }
  function defaultPageSize() {
    return isPhone() ? 6 : 24;
  }

  var state = {
    activeGoalId: guide.goals[0] ? guide.goals[0].id : '',
    query: '',
    modality: 'all',
    site: 'all',
    manufacturer: 'all',
    transport: 'all',
    platform: 'all',
    status: 'all',
    price: 'all',
    limit: defaultPageSize(),
    deepTarget: '',
  };

  var goalResultsEl = document.getElementById('goal-results');
  var cardsEl = document.getElementById('device-cards');
  var countEl = document.getElementById('dir-count');
  var pagerEl = document.getElementById('dir-pager');
  var moreBtn = document.getElementById('dir-more-btn');
  var searchEl = document.getElementById('guide-search');
  var resetBtn = document.getElementById('facet-reset');

  var facetEls = {
    modality: document.getElementById('facet-modality'),
    site: document.getElementById('facet-site'),
    manufacturer: document.getElementById('facet-manufacturer'),
    transport: document.getElementById('facet-transport'),
    platform: document.getElementById('facet-platform'),
    status: document.getElementById('facet-status'),
    price: document.getElementById('facet-price'),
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

  function makeVendorLink(dev) {
    var mfr = dev.manufacturer;
    if (!mfr || !mfr.url) {
      return null;
    }
    var a = el('a', 'mfr-link');
    a.href = mfr.url;
    a.rel = 'noopener';
    a.target = '_blank';
    a.setAttribute(
      'aria-label',
      dev.display_name + ' — ' + mfr.manufacturer + ' (' + mfr.hint + ')'
    );
    a.appendChild(document.createTextNode(mfr.manufacturer + ' '));
    var hint = el('span', 'mfr-hint', '(' + mfr.hint + ')');
    a.appendChild(hint);
    return a;
  }

  function makeQualLadder(qual) {
    var wrap = el('div', 'qual-ladder');
    wrap.setAttribute('aria-label', "Fasi di qualifica – " + qual.label);
    var bar = el('div', 'qual-bar');
    for (var i = 1; i <= qual.total_rungs; i += 1) {
      var pip = el('span', 'qual-pip' + (i <= qual.rung ? ' is-reached' : ''));
      pip.setAttribute('aria-hidden', 'true');
      bar.appendChild(pip);
    }
    wrap.appendChild(bar);
    wrap.appendChild(el('span', 'qual-label', qual.label));
    return wrap;
  }

  function makeLoopChips(dev) {
    if (!dev.loops || dev.loops.length === 0) {
      return el('p', 'dev-loops-empty', "Non ancora integrato in un circuito chiuso.");
    }
    var box = el('div', 'dev-loops');
    dev.loops.forEach(function (lp) {
      var a = el('a', 'loop-chip', '⟶ ' + lp.name + ' (' + lp.role + ')');
      a.href = '#' + lp.anchor_id;
      a.title = lp.requirement;
      a.addEventListener('click', function () {
        if (window.FLUCTARA_SENSORY_CONTROLLER) {
          window.FLUCTARA_SENSORY_CONTROLLER.selectLoop(lp.id);
        }
      });
      box.appendChild(a);
      box.appendChild(el('span', 'loop-req', lp.requirement));
    });
    return box;
  }

  // The shortlist belongs to this page only. Filtering must not discard either device.
  var pair = [];
  var tray = el('div', 'compare-tray');
  var names = el('span', 'compare-names');
  var review = el('button', 'mini-btn', "Confronta");
  var clear = el('button', 'mini-btn', "Cancella selezione");
  var panel = el('dialog', 'device-comparison');

  function updatePair() {
    tray.hidden = !pair.length;
    review.disabled = pair.length !== 2;
    names.textContent = pair.map(function (dev) {
      return dev.display_name;
    }).join('  /  ') + (pair.length === 1 ? " · Seleziona un altro dispositivo" : '');
    cardsEl.querySelectorAll('.compare-toggle').forEach(function (button) {
      var dev = byDeviceType[button.closest('article').dataset.deviceType];
      var selected = pair.indexOf(dev) !== -1;
      button.setAttribute('aria-pressed', String(selected));
      button.textContent = selected ? "✓ Selezionato" : "+ Confronta";
      button.disabled = pair.length === 2 && !selected;
    });
  }

  function compareButton(dev) {
    var button = el('button', 'mini-btn compare-toggle');
    button.type = 'button';
    button.setAttribute('aria-label', "Confronta " + dev.display_name);
    button.addEventListener('click', function () {
      var index = pair.indexOf(dev);
      if (index !== -1) {
        pair.splice(index, 1);
      } else if (pair.length < 2) {
        pair.push(dev);
      }
      updatePair();
    });
    return button;
  }

  function showComparison() {
    panel.textContent = '';
    var header = el('div', 'compare-head');
    var close = el('button', 'mini-btn', "Chiudi");
    close.type = 'button';
    close.addEventListener('click', function () { panel.close(); });
    header.appendChild(el('h2', '', "Confronto tra dispositivi"));
    header.appendChild(close);
    panel.appendChild(header);
    var table = el('table', 'compare-table');
    var head = table.createTHead().insertRow();
    pair.forEach(function (dev) {
      var th = el('th', '', dev.display_name);
      th.scope = 'col';
      head.appendChild(th);
    });
    var body = table.createTBody();
    function field(label, value) {
      var group = el('th', '', label);
      group.colSpan = 2;
      body.insertRow().appendChild(group);
      var row = body.insertRow();
      pair.forEach(function (dev) {
        var cell = row.insertCell();
        cell.textContent = value(dev);
        cell.setAttribute('aria-label', dev.display_name + ' · ' + label + ' · ' + cell.textContent);
      });
    }
    field("Stato", function (dev) { return statusMeta[dev.public_status].label; });
    field("Stato della qualifica", function (dev) { return dev.qualification.label; });
    field("Modalità", function (dev) { return dev.modality_label; });
    field("Zona del corpo", function (dev) { return dev.body_sites.join(', ') || "Generale"; });
    field("Prezzo", function (dev) { return dev.price_label; });
    field("Tipo di connessione", function (dev) { return dev.transport_labels.join(', '); });
    field("Piattaforme", function (dev) { return dev.platforms.join(', '); });
    field("Circuiti di retroazione", function (dev) {
      return (dev.loops || []).map(function (loop) {
        return loop.name + ' · ' + loop.role + '\n' + loop.requirement;
      }).join('\n\n') || "Non ancora integrato in un circuito chiuso.";
    });
    field("Dettagli dell’integrazione", function (dev) { return dev.detail; });
    panel.appendChild(table);
    panel.showModal();
    panel.scrollTop = 0;
  }

  function initComparison() {
    if (!cardsEl || !panel.showModal) return;
    panel.setAttribute('aria-label', "Confronto tra dispositivi");
    tray.hidden = true;
    names.setAttribute('role', 'status');
    review.type = clear.type = 'button';
    review.addEventListener('click', showComparison);
    clear.addEventListener('click', function () {
      pair.length = 0;
      updatePair();
      searchEl.focus();
    });
    tray.appendChild(names);
    tray.appendChild(review);
    tray.appendChild(clear);
    cardsEl.parentNode.appendChild(tray);
    cardsEl.parentNode.appendChild(panel);
  }

  function fact(list, label, value) {
    list.appendChild(el('dt', '', label));
    list.appendChild(el('dd', '', value));
  }

  function buildDeviceCard(dev, compact) {
    var deepCls = state.deepTarget === dev.device_type ? ' is-deep-target' : '';
    var card = el('article', 'dev-card' + deepCls);
    card.setAttribute('data-device-type', dev.device_type);
    card.setAttribute('data-public-status', dev.public_status);

    var head = el('div', 'dev-card-head');
    var titleLink = el('a', 'dev-card-title', dev.display_name);
    titleLink.href = '#' + dev.anchor_id;
    titleLink.addEventListener('click', function () {
      focusDevice(dev.device_type, false);
    });
    head.appendChild(titleLink);

    var sm = statusMeta[dev.public_status] || statusMeta.planned;
    head.appendChild(el('span', 'dc ' + sm.cls, sm.label));
    card.appendChild(head);

    var meta = el('dl', 'dev-card-meta');
    fact(meta, "Segnale", dev.modality_label);
    if (dev.site_ids.length && window.FLUCTARA_SENSORY_CONTROLLER) {
      meta.appendChild(el('dt', '', "Mappa"));
      var sites = el('dd', 'device-sites');
      dev.site_ids.forEach(function (id, index) {
        var button = el('button', 'device-site', dev.body_sites[index]);
        button.type = 'button';
        button.setAttribute('aria-label', "Mostra sulla mappa la sede {site} per {device}".replace("{site}", dev.body_sites[index]).replace("{device}", dev.display_name));
        button.addEventListener('click', function () {
          window.FLUCTARA_SENSORY_CONTROLLER.inspectDevice(dev.device_type, id, button);
        });
        sites.appendChild(button);
      });
      meta.appendChild(sites);
    } else {
      fact(meta, "Sede sul corpo", dev.body_sites.join(', ') || "Generale");
    }
    fact(meta, "Prezzo", dev.price_label);
    card.appendChild(meta);
    card.appendChild(makeQualLadder(dev.qualification));
    if (!compact && panel.showModal) card.appendChild(compareButton(dev));

    var vLink = makeVendorLink(dev);
    if (vLink) {
      var vWrap = el('div', 'dev-card-vendor');
      vWrap.appendChild(vLink);
      if (dev.manufacturer.model_note) {
        vWrap.appendChild(el('span', 'mn', dev.manufacturer.model_note));
      }
      card.appendChild(vWrap);
    }

    var transp = el('dl', 'dev-card-transports');
    fact(transp, "Tipo di connessione", dev.transport_labels.join(', '));
    fact(transp, "Piattaforme", dev.platforms.join(', '));
    card.appendChild(transp);

    card.appendChild(makeLoopChips(dev));

    if (!compact) {
      var integration = el('details', 'device-tech integration-notes');
      integration.appendChild(el('summary', '', "Dettagli dell’integrazione"));
      integration.appendChild(el('p', 'dev-card-detail', dev.detail));
      card.appendChild(integration);
      var det = el('details', 'device-tech');
      det.appendChild(el('summary', '', "Identificatori tecnici"));
      det.appendChild(el('code', '', dev.technical_detail));
      card.appendChild(det);
    }

    return card;
  }

  function renderGoals() {
    if (!goalResultsEl) {
      return;
    }
    var goal = goalById[state.activeGoalId] || guide.goals[0];
    if (!goal) {
      return;
    }
    document.querySelectorAll('.goal-btn').forEach(function (btn) {
      var pressed = btn.getAttribute('data-goal') === goal.id ? 'true' : 'false';
      btn.setAttribute('aria-pressed', pressed);
    });

    goalResultsEl.textContent = '';
    goalResultsEl.appendChild(el('p', 'goal-summary', goal.summary));

    var recHeading = el(
      'h3',
      'goal-subhead',
      "Adattatori disponibili ({available} · hardware non verificato)".replace("{available}", goal.recommended.length)
    );
    goalResultsEl.appendChild(recHeading);

    if (goal.recommended.length === 0) {
      goalResultsEl.appendChild(
        el(
          'p',
          'goal-empty',
          "Per questo obiettivo non è disponibile un adattatore dedicato al dispositivo. I canali tattili collegati all’audio e il feedback aptico restano disponibili durante la sessione."
        )
      );
    } else {
      var recGrid = el('div', 'goal-rec-grid');
      goal.recommended.forEach(function (dt) {
        var dev = byDeviceType[dt];
        if (dev) {
          recGrid.appendChild(buildDeviceCard(dev, true));
        }
      });
      goalResultsEl.appendChild(recGrid);
    }

    if (goal.planned.length > 0) {
      var planWrap = el('div', 'goal-planned-wrap');
      planWrap.appendChild(
        el(
          'h3',
          'goal-subhead',
          "In programma per questo obiettivo ({planned} · uso in tempo reale non disponibile)".replace("{planned}", goal.planned.length)
        )
      );
      var ul = el('ul', 'goal-planned-list');
      goal.planned.forEach(function (dt) {
        var dev = byDeviceType[dt];
        if (!dev) {
          return;
        }
        var li = el('li', 'goal-planned-item');
        var a = el('a', '', dev.display_name);
        a.href = '#' + dev.anchor_id;
        li.appendChild(a);
        li.appendChild(document.createTextNode(' '));
        li.appendChild(el('span', 'dc s-planned', "○ In programma"));
        var vl = makeVendorLink(dev);
        if (vl) {
          li.appendChild(document.createTextNode(' '));
          li.appendChild(vl);
        }
        ul.appendChild(li);
      });
      planWrap.appendChild(ul);
      goalResultsEl.appendChild(planWrap);
    }
  }

  function populateSelect(selectEl, pairs) {
    if (!selectEl) {
      return;
    }
    var seen = Object.create(null);
    pairs.forEach(function (pair) {
      var val = pair[0];
      var lbl = pair[1];
      if (!val || seen[val]) {
        return;
      }
      seen[val] = true;
      var opt = document.createElement('option');
      opt.value = val;
      opt.textContent = lbl;
      selectEl.appendChild(opt);
    });
  }

  function initFacets() {
    var mods = [];
    var sites = [];
    var mfrs = [];
    var trans = [];
    var plats = [];
    var prices = [];
    directory.forEach(function (dev) {
      mods.push([dev.modality_label, dev.modality_label]);
      dev.body_sites.forEach(function (s, idx) {
        sites.push([dev.site_ids[idx], s]);
      });
      mfrs.push([dev.manufacturer_name, dev.manufacturer_name]);
      dev.transports.forEach(function (t, idx) {
        trans.push([t, dev.transport_labels[idx]]);
      });
      dev.platforms.forEach(function (p) {
        plats.push([p, p]);
      });
      prices.push([dev.price_class, dev.price_label]);
    });
    mfrs.sort(function (a, b) {
      return a[1].localeCompare(b[1]);
    });
    populateSelect(facetEls.modality, mods);
    populateSelect(facetEls.site, sites);
    populateSelect(facetEls.manufacturer, mfrs);
    populateSelect(facetEls.transport, trans);
    populateSelect(facetEls.platform, plats);
    populateSelect(facetEls.price, prices);
  }

  function matchesDevice(dev) {
    if (state.modality !== 'all' && dev.modality_label !== state.modality) {
      return false;
    }
    if (state.site !== 'all' && dev.site_ids.indexOf(state.site) === -1) {
      return false;
    }
    if (state.manufacturer !== 'all' && dev.manufacturer_name !== state.manufacturer) {
      return false;
    }
    if (state.transport !== 'all' && dev.transports.indexOf(state.transport) === -1) {
      return false;
    }
    if (state.platform !== 'all' && dev.platforms.indexOf(state.platform) === -1) {
      return false;
    }
    if (state.status !== 'all' && dev.public_status !== state.status) {
      return false;
    }
    if (state.price !== 'all' && dev.price_class !== state.price) {
      return false;
    }
    if (state.query) {
      var haystack = [
        dev.display_name,
        dev.device_type,
        dev.manufacturer_name,
        dev.modality_label,
        dev.body_sites.join(' '),
        dev.transport_labels.join(' '),
        dev.platforms.join(' '),
        dev.detail,
        dev.loops
          .map(function (l) {
            return l.name + ' ' + l.id;
          })
          .join(' '),
      ]
        .join(' ')
        .toLowerCase();
      if (haystack.indexOf(state.query) === -1) {
        return false;
      }
    }
    return true;
  }

  function renderDirectory() {
    if (!cardsEl) {
      return;
    }
    var filtered = directory.filter(matchesDevice);
    if (countEl) {
      countEl.textContent =
        "Visualizzati {visible} su {total}".replace("{visible}", Math.min(filtered.length, state.limit)).replace("{total}", filtered.length) +
        (filtered.length === directory.length ? " · dispositivi a catalogo" : " · risultati");
    }
    cardsEl.textContent = '';
    if (filtered.length === 0) {
      cardsEl.appendChild(
        el('p', 'dir-empty', "Nessun dispositivo a catalogo corrisponde alla ricerca e ai filtri attivi.")
      );
      if (pagerEl) {
        pagerEl.hidden = true;
      }
      return;
    }
    var slice = filtered.slice(0, state.limit);
    slice.forEach(function (dev) {
      cardsEl.appendChild(buildDeviceCard(dev, false));
    });
    updatePair();
    if (pagerEl && moreBtn) {
      var remaining = filtered.length - slice.length;
      pagerEl.hidden = remaining <= 0;
      if (remaining > 0) {
        moreBtn.textContent = "Mostra altri dispositivi (ne restano {remaining})".replace("{remaining}", remaining);
      }
    }
  }

  function resetFacets() {
    state.query = '';
    state.modality = 'all';
    state.site = 'all';
    state.manufacturer = 'all';
    state.transport = 'all';
    state.platform = 'all';
    state.status = 'all';
    state.price = 'all';
    state.limit = defaultPageSize();
    if (searchEl) {
      searchEl.value = '';
    }
    Object.keys(facetEls).forEach(function (k) {
      if (facetEls[k]) {
        facetEls[k].value = 'all';
      }
    });
  }

  function focusDevice(deviceType, shouldScroll) {
    var dev = byDeviceType[deviceType];
    if (!dev) {
      return false;
    }
    openFoldFor('device-directory');
    resetFacets();
    state.deepTarget = dev.device_type;
    state.limit = directory.length;
    renderDirectory();
    if (window.FLUCTARA_SENSORY_CONTROLLER && dev.primary_site_id) {
      window.FLUCTARA_SENSORY_CONTROLLER.selectSite(dev.primary_site_id);
    }
    if (shouldScroll) {
      var card = cardsEl && cardsEl.querySelector('[data-device-type="' + dev.device_type + '"]');
      var anchor = card || document.getElementById(dev.anchor_id);
      if (anchor && typeof anchor.scrollIntoView === 'function') {
        anchor.scrollIntoView({ behavior: 'auto', block: 'center' });
      }
    }
    return true;
  }

  function openFoldFor(elOrId) {
    var node = typeof elOrId === 'string' ? document.getElementById(elOrId) : elOrId;
    if (!node) {
      return;
    }
    var cur = node;
    while (cur && cur !== document.body) {
      if (cur.tagName && cur.tagName.toLowerCase() === 'details') {
        cur.open = true;
      }
      cur = cur.parentNode;
    }
    if (typeof node.querySelectorAll === 'function') {
      node.querySelectorAll('details.mobile-fold').forEach(function (d) {
        d.open = true;
      });
    }
    var sec = typeof node.closest === 'function' ? node.closest('section') : null;
    if (sec) {
      var secFold = sec.querySelector(':scope > details.mobile-fold');
      if (secFold) {
        secFold.open = true;
      }
    }
  }

  function wrapFold(container, skipCount, summaryLabel) {
    if (!container || container.querySelector(':scope > details.mobile-fold')) {
      return null;
    }
    var kids = Array.prototype.slice.call(container.children).slice(skipCount);
    if (!kids.length) {
      return null;
    }
    var det = el('details', 'mobile-fold');
    det.open = !isPhone();
    var sum = el('summary', 'mobile-fold-summary', summaryLabel);
    det.appendChild(sum);
    kids.forEach(function (child) {
      det.appendChild(child);
    });
    container.appendChild(det);
    return det;
  }

  function enhanceMobileStructure() {
    var folds = [
      wrapFold(
        document.querySelector('#anatomy-reference .anat-notes-col'),
        1,
        "Mostra le note su posizionamento e fisiologia con le fonti"
      ),
      wrapFold(
        document.getElementById('compatibility'),
        1,
        "Mostra la matrice di compatibilità dei browser e delle connessioni"
      ),
      wrapFold(
        document.getElementById('device-guide'),
        1,
        "Mostra la scelta dell’obiettivo («Quale dispositivo mi serve?»)"
      ),
      wrapFold(
        document.getElementById('device-directory'),
        1,
        "Sfoglia e filtra tutti i {devices} dispositivi a catalogo".replace("{devices}", directory.length)
      ),
      wrapFold(
        document.getElementById('for-researchers'),
        1,
        "Mostra i dettagli sulle esportazioni per la ricerca e sul prestito di dispositivi"
      ),
      wrapFold(
        document.querySelector('.table-section'),
        1,
        "Mostra il riepilogo sensoriale di {sites} zone del corpo e i collegamenti ai dispositivi".replace("{sites}", snapshot.interfaces.length)
      ),
    ].filter(Boolean);

    function syncFolds() {
      var openDesktop = !isPhone();
      folds.forEach(function (det) {
        if (openDesktop) {
          det.open = true;
        }
      });
    }

    if (mobileMedia && mobileMedia.addEventListener) {
      mobileMedia.addEventListener('change', function () {
        syncFolds();
        if (!state.deepTarget && state.limit !== directory.length) {
          state.limit = defaultPageSize();
          renderDirectory();
        }
      });
    }

    [
      document.getElementById('anatomy-reference'),
      document.getElementById('compatibility'),
      document.getElementById('device-guide'),
      document.getElementById('device-directory'),
      document.getElementById('for-researchers'),
      document.querySelector('.table-section'),
    ].forEach(function (sec) {
      if (!sec || sec.querySelector('.back-to-map')) {
        return;
      }
      var wrap = el('p', 'back-to-map-wrap');
      var link = el('a', 'back-to-map', "↑ Torna alla mappa del corpo");
      link.href = '#body-atlas';
      wrap.appendChild(link);
      sec.appendChild(wrap);
    });

    var mainEl = document.querySelector('.sensory-main');
    if (mainEl) {
      mainEl.addEventListener(
        'click',
        function (ev) {
          var link = ev.target && ev.target.closest ? ev.target.closest('a[href^="#"]') : null;
          if (!link || ev.defaultPrevented) {
            return;
          }
          if (link.classList && link.classList.contains('zoom-index-link')) {
            return;
          }
          if (ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) {
            ev.stopPropagation();
            return;
          }
          var id = (link.getAttribute('href') || '').slice(1).trim();
          if (!id) {
            return;
          }
          ev.preventDefault();
          ev.stopPropagation();
          openFoldFor(id);
          if (window.location.hash !== '#' + id) {
            window.location.hash = '#' + id;
          } else {
            window.dispatchEvent(new Event('hashchange'));
          }
          var exact = byDeviceType[id] ? id : id.replace(/-/g, '_');
          if (!resolveLoopId(id) && !byDeviceType[exact]) {
            var target = document.getElementById(id);
            if (target && typeof target.scrollIntoView === 'function') {
              target.scrollIntoView({ behavior: 'auto', block: 'start' });
            }
          }
        },
        true
      );
    }
  }

  function applyHash() {
    var raw = (window.location.hash || '').replace(/^#/, '').trim();
    if (!raw) {
      return;
    }
    openFoldFor(raw);
    var matchedLoopId = resolveLoopId(raw);
    if (matchedLoopId) {
      var ctrl = window.FLUCTARA_SENSORY_CONTROLLER;
      if (ctrl && ctrl.selectLoop(matchedLoopId)) {
        var loopBtn = document.getElementById('loop-' + matchedLoopId);
        if (loopBtn && typeof loopBtn.scrollIntoView === 'function') {
          loopBtn.scrollIntoView({ behavior: 'auto', block: 'center' });
        }
      }
      return;
    }
    var exact = byDeviceType[raw] ? raw : raw.replace(/-/g, '_');
    if (byDeviceType[exact]) {
      focusDevice(exact, true);
    }
  }

  document.querySelectorAll('.goal-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      state.activeGoalId = btn.getAttribute('data-goal') || '';
      renderGoals();
    });
  });

  if (searchEl) {
    searchEl.addEventListener('input', function () {
      state.query = searchEl.value.trim().toLowerCase();
      state.limit = defaultPageSize();
      renderDirectory();
    });
  }

  Object.keys(facetEls).forEach(function (key) {
    var sel = facetEls[key];
    if (!sel) {
      return;
    }
    sel.addEventListener('change', function () {
      state[key] = sel.value;
      state.limit = defaultPageSize();
      renderDirectory();
    });
  });

  if (resetBtn) {
    resetBtn.addEventListener('click', function () {
      state.deepTarget = '';
      resetFacets();
      renderDirectory();
    });
  }

  if (moreBtn) {
    moreBtn.addEventListener('click', function () {
      state.limit += defaultPageSize();
      renderDirectory();
    });
  }

  function renderIosBleWorkaroundNote() {
    var note = guide.ios_ble_workaround_note;
    var compat = document.getElementById('compatibility');
    if (typeof note !== 'string' || !note || !compat) {
      return;
    }
    if (document.getElementById('ios-ble-workaround-note')) {
      return;
    }
    var p = el('p', 'cite-summary', note);
    p.id = 'ios-ble-workaround-note';
    compat.appendChild(p);
  }

  renderIosBleWorkaroundNote();
  initFacets();
  initComparison();
  renderGoals();
  renderDirectory();
  enhanceMobileStructure();
  applyHash();
  window.addEventListener('hashchange', applyHash);
})();

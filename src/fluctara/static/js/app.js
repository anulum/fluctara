// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Dashboard panel navigation

let activePanel = null;
const panelMenu = document.getElementById('panel-menu');

function panelMenuExpanded() {
    return panelMenu.getAttribute('aria-expanded') === 'true';
}

function preparePanelMenu() {
    panelMenu.addEventListener('click', () => {
        panelMenu.setAttribute('aria-expanded', String(!panelMenuExpanded()));
    });
    document.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || !panelMenuExpanded()) return;
        panelMenu.setAttribute('aria-expanded', 'false');
        panelMenu.focus();
    });
    // Do not reopen the menu after a rotation through the desktop layout.
    matchMedia('(max-width: 768px)').addEventListener('change', () => {
        panelMenu.setAttribute('aria-expanded', 'false');
    });
}

const panels = {
    dashboard: window.dashboardPanel,
    audio: window.audioPanel,
    entrainment: window.entrainmentPanel,
    evs: window.evsPanel,
    scpn: window.scpnPanel,
    ssgf: window.ssgfPanel,
    biometrics: window.biometricsPanel,
    monitor: window.monitorPanel,
    devices: window.devicesPanel,
    closedloop: window.closedloopPanel,
    sessions: window.sessionsPanel,
    clinical: window.clinicalPanel,
    intelligence: window.intelligencePanel,
    auth: window.authPanel,
    protocols: window.protocolsPanel,
    analytics: window.analyticsPanel,
    content: window.contentPanel,
    cymatics: window.cymaticsPanel,
    sleep: window.sleepPanel,
    immersive: window.immersivePanel,
    voiceai: window.voiceaiPanel,
    datacollection: window.datacollectionPanel,
    hub: window.hubPanel,
    multitenant: window.multitenantPanel,
    expansion: window.expansionPanel,
    protocolgen: window.protocolgenPanel,
    reporting: window.reportingPanel,
    realtime: window.realtimePanel,
    predictive: window.predictivePanel,
    notifications: window.notificationsPanel,
    marketplace: window.marketplacePanel,
    federated: window.federatedPanel,
    webxr: window.webxrPanel,
    research: window.researchPanel,
    sdkadmin: window.sdkadminPanel,
    i18nui: window.i18nuiPanel,
    voicecmd: window.voicecmdPanel,
    researchcollab: window.researchcollabPanel,
    globalexp: window.globalexpPanel,
    advancedai: window.advancedaiPanel,
    community: window.communityPanel,
    clinicalcert: window.clinicalcertPanel,
    hardwarev2: window.hardwarev2Panel,
    enterprise: window.enterprisePanel,
    mobile: window.mobilePanel,
    therapy: window.therapyPanel,
    fnirs: window.fnirsPanel,
    gamification: window.gamificationPanel,
    clinicalvalidation: window.clinicalvalidationPanel,
    wellnessai: window.wellnessaiPanel,
};

function showPanel(name) {
    if (activePanel && panels[activePanel]?.deactivate) panels[activePanel].deactivate();
    document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
    document.querySelectorAll('.nav-item.active').forEach(item => {
        item.classList.remove('active');
        item.removeAttribute('aria-current');
    });
    const el = document.getElementById(`panel-${name}`);
    if (el) el.classList.add('active');
    const nav = document.querySelector(`.nav-item[data-panel="${name}"]`);
    if (nav) {
        nav.classList.add('active');
        nav.setAttribute('aria-current', 'true');
    }
    if (panelMenuExpanded()) {
        panelMenu.setAttribute('aria-expanded', 'false');
        const heading = el?.querySelector('h2');
        if (heading) {
            heading.tabIndex = -1;
            heading.focus({ preventScroll: true });
            document.querySelector('.main-content').scrollTop = 0;
        } else panelMenu.focus();
    }
    activePanel = name;
    if (panels[name]?.activate) panels[name].activate();
}

document.addEventListener('DOMContentLoaded', async () => {
    preparePanelMenu();
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', () => showPanel(item.dataset.panel));
    });

    try {
        const h = await api.get('/health');
        document.getElementById('header-version').textContent = `v${h.version}`;
        document.getElementById('header-status-dot').className = 'status-dot';
    } catch {
        document.getElementById('header-status-dot').className = 'status-dot offline';
    }

    // A slow health check must not undo a user's first selection.
    if (activePanel === null) showPanel('dashboard');
});

window.addEventListener('auth-expired', () => {
    toast('Session expired, please log in again', 'warn');
    showPanel('auth');
});

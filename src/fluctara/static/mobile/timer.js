// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Local preset timer
(() => {
    const form = document.querySelector('form');
    const preset = document.getElementById('preset');
    const duration = document.getElementById('duration');
    const remaining = document.getElementById('remaining');
    const state = document.getElementById('state');
    const submit = form.querySelector('[type=submit]');
    let interval;
    let deadline;
    let left = duration.valueAsNumber * 1000;

    function render() {
        const seconds = Math.ceil(left / 1000);
        remaining.textContent = [Math.floor(seconds / 60), seconds % 60]
            .map(value => String(value).padStart(2, '0')).join(':');
    }

    function stop(message, label) {
        clearInterval(interval);
        interval = undefined;
        duration.disabled = false;
        preset.disabled = preset.options.length === 1;
        state.textContent = message;
        submit.textContent = label;
    }

    function tick() {
        left = Math.max(0, deadline - performance.now());
        render();
        if (!left) stop('Complete', 'Start');
    }

    function reset() {
        stop('Ready', 'Start');
        left = duration.checkValidity() ? duration.valueAsNumber * 1000 : 0;
        render();
    }

    form.addEventListener('reset', event => {
        event.preventDefault();
        reset();
    });
    preset.addEventListener('change', () => {
        duration.value = preset.value;
        reset();
    });
    duration.addEventListener('input', () => {
        preset.value = '';
        reset();
    });
    form.addEventListener('submit', event => {
        event.preventDefault();
        if (interval) {
            stop('Paused', 'Resume');
            tick();
            return;
        }
        if (!left) reset();
        duration.disabled = true;
        preset.disabled = true;
        deadline = performance.now() + left;
        state.textContent = 'Running';
        submit.textContent = 'Pause';
        interval = setInterval(tick, 200);
    });

    fetch('presets.json').then(response => response.json()).then(({ presets }) => {
        for (const item of presets) preset.add(new Option(item.name, item.duration));
        preset.value = duration.value;
        preset.disabled = duration.disabled;
    }).catch(console.warn);


    navigator.serviceWorker?.register('worker.js').then(() => navigator.serviceWorker.ready)
        .then(() => { document.getElementById('offline').textContent = 'Timer available offline.'; })
        .catch(console.warn);
})();

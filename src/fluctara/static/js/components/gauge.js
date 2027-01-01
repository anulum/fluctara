// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Circular gauge and value display

/** Display a fraction of the arc. Only the numeric label is rounded. */
function createGauge(container, { label = '', size = 140, mini = false, decimals } = {}) {
    const r = (size / 2) - 10;
    const circumference = 2 * Math.PI * r * 0.75; // 270 degrees
    const svgClass = mini ? 'mini-gauge-svg' : 'gauge-svg';
    const textClass = mini ? 'gauge-text mini-gauge-text' : 'gauge-text';

    const centre = size / 2;
    const circle = {
        cx: centre, cy: centre, r,
        'stroke-dasharray': circumference,
        transform: `rotate(135 ${centre} ${centre})`,
    };
    const track = panelSvg('circle', {
        ...circle, class: 'gauge-track', 'stroke-dashoffset': -circumference * 0.125,
    });
    const fill = panelSvg('circle', {
        ...circle, class: 'gauge-fill', 'stroke-dashoffset': circumference,
    });
    const text = panelSvg('text', { class: textClass, x: centre, y: centre }, '0');
    const svg = panelSvg('svg', { class: svgClass, viewBox: `0 0 ${size} ${size}` }, track, fill, text);
    const wrap = panelNode('div', 'gauge-container', svg);
    if (label) wrap.append(panelNode('span', 'gauge-label', label));
    container.append(wrap);

    return {
        update(value, max = 100) {
            const pct = Math.max(0, Math.min(1, value / max));
            const offset = circumference * (1 - pct);
            fill.style.strokeDashoffset = offset;

            if (pct < 0.3) fill.style.stroke = 'var(--accent-red)';
            else if (pct < 0.6) fill.style.stroke = 'var(--accent-amber)';
            else fill.style.stroke = 'var(--accent-green)';

            text.textContent = typeof value === 'number'
                ? value.toFixed(decimals ?? (Number.isInteger(value) ? 0 : 1)) : value;
        },
        el: wrap,
    };
}

window.createGauge = createGauge;

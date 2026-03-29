function createGauge(container, { label = '', size = 140, mini = false } = {}) {
    const r = (size / 2) - 10;
    const circumference = 2 * Math.PI * r * 0.75; // 270 degrees
    const svgClass = mini ? 'mini-gauge-svg' : 'gauge-svg';
    const textClass = mini ? 'gauge-text mini-gauge-text' : 'gauge-text';

    const wrap = document.createElement('div');
    wrap.className = 'gauge-container';
    wrap.innerHTML = `
        <svg class="${svgClass}" viewBox="0 0 ${size} ${size}">
            <circle class="gauge-track" cx="${size/2}" cy="${size/2}" r="${r}"
                stroke-dasharray="${circumference}" stroke-dashoffset="${-circumference * 0.125}"
                transform="rotate(135 ${size/2} ${size/2})" />
            <circle class="gauge-fill" cx="${size/2}" cy="${size/2}" r="${r}"
                stroke-dasharray="${circumference}" stroke-dashoffset="${circumference}"
                transform="rotate(135 ${size/2} ${size/2})" />
            <text class="${textClass}" x="${size/2}" y="${size/2}">0</text>
        </svg>
        ${label ? `<span class="gauge-label">${label}</span>` : ''}
    `;
    container.appendChild(wrap);

    const fill = wrap.querySelector('.gauge-fill');
    const text = wrap.querySelector('text');

    return {
        update(value, max = 100) {
            const pct = Math.max(0, Math.min(1, value / max));
            const offset = circumference * (1 - pct);
            fill.style.strokeDashoffset = offset;

            if (pct < 0.3) fill.style.stroke = 'var(--accent-red)';
            else if (pct < 0.6) fill.style.stroke = 'var(--accent-amber)';
            else fill.style.stroke = 'var(--accent-green)';

            text.textContent = typeof value === 'number' ? (value % 1 === 0 ? value : value.toFixed(1)) : value;
        },
        el: wrap,
    };
}

window.createGauge = createGauge;

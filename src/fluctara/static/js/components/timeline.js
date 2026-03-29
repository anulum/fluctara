function createTimeline(canvas, { maxPoints = 100, lineColor = 'var(--accent-cyan)', label = '' } = {}) {
    const ctx = canvas.getContext('2d');
    const data = [];

    function draw() {
        const w = canvas.width = canvas.offsetWidth * (window.devicePixelRatio || 1);
        const h = canvas.height = canvas.offsetHeight * (window.devicePixelRatio || 1);
        ctx.scale(window.devicePixelRatio || 1, window.devicePixelRatio || 1);
        const dw = canvas.offsetWidth;
        const dh = canvas.offsetHeight;

        ctx.clearRect(0, 0, dw, dh);

        if (data.length < 2) return;
        const min = Math.min(...data) * 0.9;
        const max = Math.max(...data) * 1.1 || 1;

        ctx.strokeStyle = '#1e293b';
        ctx.lineWidth = 0.5;
        for (let i = 0; i < 4; i++) {
            const y = (dh * (i + 1)) / 5;
            ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(dw, y); ctx.stroke();
        }

        const style = getComputedStyle(document.documentElement);
        const resolved = lineColor.startsWith('var(')
            ? style.getPropertyValue(lineColor.slice(4, -1)).trim() || '#06b6d4'
            : lineColor;

        ctx.strokeStyle = resolved;
        ctx.lineWidth = 2;
        ctx.lineJoin = 'round';
        ctx.beginPath();
        data.forEach((v, i) => {
            const x = (i / (data.length - 1)) * dw;
            const y = dh - ((v - min) / (max - min)) * (dh - 10) - 5;
            i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        });
        ctx.stroke();

        if (label) {
            ctx.font = '10px sans-serif';
            ctx.fillStyle = '#64748b';
            ctx.fillText(label, 4, 12);
        }
    }

    return {
        push(value) {
            data.push(value);
            if (data.length > maxPoints) data.shift();
            draw();
        },
        clear() { data.length = 0; draw(); },
        el: canvas,
    };
}

window.createTimeline = createTimeline;

(function() {
    let container;
    function ensureContainer() {
        if (!container) {
            container = document.createElement('div');
            container.style.cssText = 'position:fixed;top:64px;right:16px;z-index:9999;display:flex;flex-direction:column;gap:8px;';
            document.body.appendChild(container);
        }
    }

    window.toast = function(msg, type = 'info', duration = 3000) {
        ensureContainer();
        const el = document.createElement('div');
        const colors = {
            info: 'var(--accent-blue)', success: 'var(--accent-green)',
            error: 'var(--accent-red)', warn: 'var(--accent-amber)'
        };
        el.style.cssText = `
            padding:10px 16px;background:var(--bg-card);border:1px solid ${colors[type] || colors.info};
            border-radius:8px;color:var(--text-primary);font-size:0.85rem;max-width:360px;
            box-shadow:0 4px 12px rgba(0,0,0,.3);opacity:0;transform:translateX(20px);
            transition:all 0.3s ease;
        `;
        el.textContent = msg;
        container.appendChild(el);
        requestAnimationFrame(() => { el.style.opacity = '1'; el.style.transform = 'translateX(0)'; });
        setTimeout(() => {
            el.style.opacity = '0';
            el.style.transform = 'translateX(20px)';
            setTimeout(() => el.remove(), 300);
        }, duration);
    };
})();

class FluctaraWS {
    constructor(path) {
        this._path = path;
        this._handlers = {};
        this._ws = null;
        this._retryDelay = 1000;
        this._maxRetry = 30000;
        this._closed = false;
    }

    connect() {
        this._closed = false;
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        this._ws = new WebSocket(`${proto}://${location.host}${this._path}`);
        this._ws.onopen = () => { this._retryDelay = 1000; };
        this._ws.onmessage = (e) => {
            try {
                const msg = JSON.parse(e.data);
                const cbs = this._handlers[msg.type] || [];
                cbs.forEach(cb => cb(msg.data || msg));
            } catch {}
        };
        this._ws.onclose = () => {
            if (!this._closed) {
                setTimeout(() => this.connect(), this._retryDelay);
                this._retryDelay = Math.min(this._retryDelay * 2, this._maxRetry);
            }
        };
        this._ws.onerror = () => {};
        return this;
    }

    on(type, cb) {
        if (!this._handlers[type]) this._handlers[type] = [];
        this._handlers[type].push(cb);
        return this;
    }

    send(obj) {
        if (this._ws && this._ws.readyState === WebSocket.OPEN) {
            this._ws.send(JSON.stringify(obj));
        }
    }

    close() {
        this._closed = true;
        if (this._ws) this._ws.close();
    }
}

window.FluctaraWS = FluctaraWS;

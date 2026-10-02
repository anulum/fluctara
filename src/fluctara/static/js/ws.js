// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Browser WebSocket connection lifetime

class FluctaraWS {
    /** @param {string} path Same-origin endpoint receiving authentication cookies. */
    constructor(path) {
        this._path = path;
        this._handlers = {};
        this._ws = null;
        this._retryDelay = 1000;
        this._maxRetry = 30000;
        this._retryTimer = null;
        this._closed = false;
    }

    /** Open the real browser transport and notify lifecycle subscribers. */
    connect() {
        this._closed = false;
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        this._ws = new WebSocket(`${proto}://${location.host}${this._path}`);
        this._ws.onopen = () => {
            this._retryDelay = 1000;
            (this._handlers.connected || []).forEach(cb => cb());
        };
        this._ws.onmessage = (event) => {
            try {
                const msg = JSON.parse(event.data);
                const callbacks = this._handlers[msg.type] || [];
                callbacks.forEach(cb => cb(msg.data || msg));
            } catch {}
        };
        this._ws.onclose = () => {
            (this._handlers.disconnected || []).forEach(cb => cb());
            if (!this._closed) {
                this._retryTimer = setTimeout(() => {
                    this._retryTimer = null;
                    if (!this._closed) this.connect();
                }, this._retryDelay);
                this._retryDelay = Math.min(this._retryDelay * 2, this._maxRetry);
            }
        };
        this._ws.onerror = () => {};
        return this;
    }

    /**
     * Register a protocol or lifecycle subscriber.
     * @param {string} type Frame type, connected or disconnected.
     * @param {function} callback Handler receiving frame data or lifecycle notice.
     * @returns {FluctaraWS} This connection for existing chained subscriptions.
     */
    on(type, callback) {
        if (!this._handlers[type]) this._handlers[type] = [];
        this._handlers[type].push(callback);
        return this;
    }

    /**
     * Send JSON only while the actual socket is open.
     * @param {object} obj Protocol command to serialise.
     * @returns {boolean} Whether the command was submitted to the transport.
     */
    send(obj) {
        if (this._ws && this._ws.readyState === WebSocket.OPEN) {
            this._ws.send(JSON.stringify(obj));
            return true;
        }
        return false;
    }

    /** Cancel the owned retry and close without starting another connection. */
    close() {
        this._closed = true;
        clearTimeout(this._retryTimer);
        this._retryTimer = null;
        if (this._ws) this._ws.close();
    }
}

window.FluctaraWS = FluctaraWS;

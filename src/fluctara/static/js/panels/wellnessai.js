const wellnessField = name => document.getElementById('wa-' + name);
const wellnessBase = '/api/v1/wellnessai';
const wellnessChoice = 'Biometric consent is required for personal ratings.';

/** Keep the standalone panel bound to the current account and its active choice. */
window.wellnessaiPanel = {
    generation: 0,

    /** Refresh public options independently of the caller's private history. */
    async activate() {
        this.loadDashboard();
        try {
            const { types } = await api.get(wellnessBase + '/predict/types');
            wellnessField('pred-type').replaceChildren(...types.map(type => new Option(type, type)));
        } catch {
            toast('Unable to load prediction types.', 'error');
        }
    },

    /** Discard pending requests and all displayed personal fields on navigation. */
    deactivate() { this.clearReports(); },

    /** Invalidate late replies before resetting this account's personal information. */
    clearReports(message = '') {
        this.generation++;
        for (const id of ['dashboard', 'recommendations', 'insights', 'predictions', 'risk']) {
            wellnessField(id).textContent = '';
        }
        wellnessField('value').value = '';
        wellnessField('goals').value = '';
        wellnessField('metric').selectedIndex = 0;
        wellnessField('status').textContent = message;
    },

    /** Check permission without sharing values. Recheck the generation after every await. */
    async personal(action, request, render) {
        const generation = this.generation;
        try {
            const decision = await api.post('/api/v1/privacy/processing/check', {
                purpose: 'PUR-BIOMETRIC', action
            });
            if (generation !== this.generation) return;
            if (decision?.allowed !== true) return this.clearReports(wellnessChoice);
            const answer = await request();
            if (generation !== this.generation) return;
            wellnessField('status').textContent = '';
            render(answer);
        } catch (error) {
            if (generation !== this.generation) return;
            this.clearReports(error.message.startsWith('403:') ? wellnessChoice :
                'Unable to access personal ratings. Please try again.');
        }
    },

    /** Render recorded labels as plain text, including custom metric names. */
    async loadDashboard() {
        await this.personal('use', () => api.get(wellnessBase + '/dashboard'), data => {
            const values = Object.entries(data.latest_values).map(([key, value]) => key + ': ' + value);
            wellnessField('dashboard').textContent = [
                'Data points: ' + data.total_data_points,
                'Span (days): ' + data.data_span_days,
                ...values
            ].join(' · ');
        });
    },

    /** Record one validated rating and refresh the signed-in account's history. */
    async recordData() {
        if (!wellnessField('value').reportValidity()) return;
        const metric = wellnessField('metric').value;
        const value = wellnessField('value').valueAsNumber;
        await this.personal('collect', () => api.post(wellnessBase + '/data/record', { metric, value }),
            () => {
                toast(metric + ' recorded', 'success');
                this.loadDashboard();
            });
    },

    /** Explain the baseline calculation without inventing a confidence value. */
    async getPredictions() {
        const types = [wellnessField('pred-type').value];
        const data = await api.post(wellnessBase + '/predict', { types, features: {} });
        wellnessField('predictions').textContent = data.predictions.map(p =>
            p.prediction_type + ': ' + p.predicted_value.toFixed(2) + ' (neutral inputs, fixed weights)'
        ).join(' · ');
    },

    /** Display the unpersonalised burnout rule with its actual basis. */
    async getRisk() {
        const data = await api.post(wellnessBase + '/risk/assess', {
            risk_type: 'burnout', indicators: {}
        });
        wellnessField('risk').textContent = 'Example without personal indicators: ' +
            data.risk_score.toFixed(2) + ' · ' + data.basis;
    },

    /** Only send typed goals after the account has allowed personal input. */
    async getRecommendations() {
        const goals = wellnessField('goals').value.split(',').map(s => s.trim()).filter(Boolean);
        await this.personal('collect', () => api.post(wellnessBase + '/recommendations', { goals }),
            data => {
                wellnessField('recommendations').textContent = data.recommendations.map(r =>
                    r.title + ' (' + Math.round(r.priority * 100) + '% of goals)'
                ).join(' · ') || 'No matching goals.';
            });
    },

    /** Send only an entered rating that has a corresponding daily threshold. */
    async getDailyInsights() {
        if (!wellnessField('value').reportValidity()) return;
        const featuresByMetric = { stress: 'stress_level', mood: 'previous_mood', sleep: 'sleep_quality' };
        const key = featuresByMetric[wellnessField('metric').value];
        if (!key) {
            wellnessField('insights').textContent = 'Choose mood, stress or sleep for daily insights.';
            return;
        }
        const features = { [key]: wellnessField('value').valueAsNumber };
        await this.personal('collect', () => api.post(wellnessBase + '/insights/daily', { features }),
            data => { wellnessField('insights').textContent = data.insights.join(' '); });
    }
};

for (const button of document.querySelectorAll('#panel-wellnessai [data-wellness]')) {
    button.addEventListener('click', () => {
        window.wellnessaiPanel[button.dataset.wellness]().catch(() => {
            toast('Unable to load this wellness example.', 'error');
        });
    });
}
window.addEventListener('auth-expired', () => window.wellnessaiPanel.clearReports());
window.addEventListener('storage', event => {
    if (event.key === 'fluctara_token' || event.key === null) window.wellnessaiPanel.clearReports();
});
document.addEventListener('visibilitychange', () => {
    if (document.hidden) window.wellnessaiPanel.clearReports();
});
if (typeof BroadcastChannel !== 'undefined') {
    const channel = new BroadcastChannel('fluctara:privacy-withdrawal');
    channel.onmessage = event => {
        if (event.data === 'PUR-BIOMETRIC') window.wellnessaiPanel.clearReports('Biometric consent withdrawn.');
    };
}

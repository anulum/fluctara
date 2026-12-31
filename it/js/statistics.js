// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Public aggregate user statistics reader
(function () {
  "use strict";

  var ENDPOINT = "https://app.fluctara.com/api/v1/public/statistics";
  var SCHEMA_ID = "fluctara.public-statistics.v1";
  var UNAVAILABLE = "Statistiche non disponibili";
  var LOADED = "Rilevazione giornaliera (UTC)";
  var DASH = "\u2014";
  var TIMEOUT_MS = 5000;
  var DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

  function isValidIsoDate(value) {
    if (typeof value !== "string") return false;
    var m = DATE_RE.exec(value);
    if (!m) return false;
    var y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
    if (y < 1970 || mo < 1 || mo > 12 || d < 1 || d > 31) return false;
    return new Date(Date.UTC(y, mo - 1, d)).getUTCMonth() === mo - 1;
  }

  function parseStatisticsPayload(payload) {
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) return null;
    if (payload.schema !== SCHEMA_ID) return null;
    var n = payload.registered_users;
    if (!Number.isSafeInteger(n) || n < 0) return null;
    if (!isValidIsoDate(payload.as_of)) return null;
    return { registeredUsers: String(n), asOf: payload.as_of };
  }

  function setState(el, state, statusText, usersText, dateText) {
    el.card.setAttribute("data-statistics-state", state);
    el.status.textContent = statusText;
    el.users.textContent = usersText;
    el.date.textContent = dateText;
  }

  function loadPublicStatistics(doc, fetchFn, timeoutMs) {
    if (!doc || typeof doc.getElementById !== "function") return Promise.resolve("missing");
    var el = {
      card: doc.getElementById("public-statistics-card"),
      status: doc.getElementById("public-statistics-status"),
      users: doc.getElementById("public-statistics-users"),
      date: doc.getElementById("public-statistics-date"),
    };
    if (!el.card || !el.status || !el.users || !el.date) return Promise.resolve("missing");
    var req = fetchFn || (typeof fetch === "function" ? fetch : null);
    if (!req) {
      setState(el, "unavailable", UNAVAILABLE, DASH, DASH);
      return Promise.resolve("unavailable");
    }
    var ctrl = typeof AbortController === "function" ? new AbortController() : null;
    var delay = typeof timeoutMs === "number" ? timeoutMs : TIMEOUT_MS;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, delay) : null;
    var opts = {
      method: "GET",
      mode: "cors",
      credentials: "omit",
      referrerPolicy: "no-referrer",
      headers: { Accept: "application/json" },
    };
    if (ctrl) opts.signal = ctrl.signal;
    return Promise.resolve()
      .then(function () { return req(ENDPOINT, opts); })
      .then(function (res) { return res && res.status === 200 ? res.json() : null; })
      .then(function (data) {
        var parsed = parseStatisticsPayload(data);
        if (!parsed) {
          setState(el, "unavailable", UNAVAILABLE, DASH, DASH);
          return "unavailable";
        }
        setState(el, "loaded", LOADED, parsed.registeredUsers, parsed.asOf);
        return "loaded";
      })
      .catch(function () {
        setState(el, "unavailable", UNAVAILABLE, DASH, DASH);
        return "unavailable";
      })
      .finally(function () { if (timer !== null) clearTimeout(timer); });
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      ENDPOINT: ENDPOINT,
      SCHEMA_ID: SCHEMA_ID,
      isValidIsoDate: isValidIsoDate,
      parseStatisticsPayload: parseStatisticsPayload,
      loadPublicStatistics: loadPublicStatistics,
    };
  } else if (typeof document !== "undefined") {
    loadPublicStatistics(document);
  }
})();

# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public statistics page and CSP boundary tests
"""Verify the public ``/statistics/`` page, footer link, CSP scope, and client reader."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from tools.public_site_gate import (
    BYTE_BUDGETS,
    STANDALONE_DOCUMENTS,
    STATISTICS_CONNECT_PAGES,
    STATISTICS_CONNECT_SRC,
    SiteParser,
    parse_csp_policy,
    validate,
)
from tools.public_site_shell import PUBLIC_STATISTICS_CONNECT_SRC, footer, page_head
from tools.public_topic_content import STATISTICS, TOPIC_PAGES
from tools.public_topic_site import render

SITE = Path(__file__).resolve().parents[2] / "docs/site"


def _copy_site(tmp_path: Path) -> Path:
    """Copy the built static site tree into an isolated temporary root."""
    destination = tmp_path / "site"
    shutil.copytree(SITE, destination)
    return destination


def test_statistics_page_renders_spdx_header_readout_and_strict_csp() -> None:
    """Committed ``/statistics/index.html`` matches the generator and narrows CSP strictly."""
    assert STATISTICS in TOPIC_PAGES
    page = SITE / "statistics/index.html"
    rendered = render(STATISTICS, target=page)
    committed = page.read_text(encoding="utf-8")
    assert committed == rendered
    spdx_tag = "SPDX-" + "License-Identifier"
    assert committed.startswith(f"<!--\n{spdx_tag}: AGPL-3.0-or-later\n")
    assert "<!DOCTYPE html>" in committed[:500]
    assert "Statistics unavailable" in committed
    assert 'id="public-statistics-card"' in committed
    assert 'src="../js/statistics.js" defer' in committed

    head_default = page_head(
        "Default", "Desc", "https://fluctara.com/about/", 1, marker="<!-- m -->"
    )
    assert "connect-src 'none'" in head_default
    head_stats = page_head(
        "Stats",
        "Desc",
        "https://fluctara.com/statistics/",
        1,
        marker="<!-- m -->",
        public_statistics_api=True,
        extra_scripts=("statistics.js",),
    )
    assert f"connect-src {PUBLIC_STATISTICS_CONNECT_SRC}" in head_stats
    assert '<a href="/statistics/">Statistics</a>' in footer(1, "https://fluctara.com/statistics/")


def test_only_statistics_page_opens_connect_src_and_all_footers_link_to_it() -> None:
    """Every other built page keeps ``connect-src 'none'`` and links to ``/statistics/``."""
    html_pages = sorted(p for p in SITE.rglob("*.html") if not p.name.startswith("google"))
    assert html_pages
    for page in html_pages:
        relative = page.relative_to(SITE).as_posix()
        html = page.read_text(encoding="utf-8")
        parser = SiteParser()
        parser.feed(html)
        assert len(parser.csp_metas) == 1, relative
        directives, issues = parse_csp_policy(parser.csp_metas[0])
        assert issues == [], relative
        expected_connect = (
            STATISTICS_CONNECT_SRC if relative in STATISTICS_CONNECT_PAGES else ("'none'",)
        )
        assert directives["connect-src"] == expected_connect, relative
        if relative not in STANDALONE_DOCUMENTS:
            assert '<a href="/statistics/">Statistics</a>' in html, relative

    explore_html = (SITE / "explore/index.html").read_text(encoding="utf-8")
    assert 'href="/statistics/"' in explore_html
    assert validate(SITE) == []


def test_site_gate_negative_controls_for_statistics_csp_and_copy(tmp_path: Path) -> None:
    """Each CSP widening, missing fallback, missing methodology, or budget breach fails closed."""
    # NC1: another page attempting to widen connect-src to app.fluctara.com is refused.
    site_nc1 = _copy_site(tmp_path / "nc1")
    about = site_nc1 / "about/index.html"
    about.write_text(
        about.read_text(encoding="utf-8").replace(
            "connect-src 'none'", "connect-src https://app.fluctara.com", 1
        ),
        encoding="utf-8",
    )
    errors_nc1 = validate(site_nc1)
    assert any("about/index.html" in err and "connect-src" in err for err in errors_nc1)

    # NC2: widening /statistics/ connect-src with 'self' or a third-party origin is refused.
    for widened in (
        "connect-src 'self' https://app.fluctara.com",
        "connect-src https://app.fluctara.com https://analytics.example",
    ):
        site_nc2 = _copy_site(tmp_path / f"nc2_{abs(hash(widened))}")
        stats = site_nc2 / "statistics/index.html"
        stats.write_text(
            stats.read_text(encoding="utf-8").replace(
                "connect-src https://app.fluctara.com", widened, 1
            ),
            encoding="utf-8",
        )
        errors_nc2 = validate(site_nc2)
        assert any("statistics/index.html" in err and "connect-src" in err for err in errors_nc2)

    # NC3: dropping the no-JS fallback, status id, or deferred script is refused.
    site_nc3 = _copy_site(tmp_path / "nc3")
    stats3 = site_nc3 / "statistics/index.html"
    text3 = stats3.read_text(encoding="utf-8")
    stats3.write_text(
        text3.replace("Statistics unavailable", "Loading")
        .replace('id="public-statistics-status"', 'data-id="removed"')
        .replace('<script src="../js/statistics.js" defer></script>', ""),
        encoding="utf-8",
    )
    errors_nc3 = validate(site_nc3)
    assert any("Statistics unavailable fallback is missing" in err for err in errors_nc3)
    assert any("statistics readout ids missing" in err for err in errors_nc3)
    assert any("deferred statistics.js script is missing" in err for err in errors_nc3)

    # NC4: dropping plain non-marketing methodology wording is refused.
    site_nc4 = _copy_site(tmp_path / "nc4")
    stats4 = site_nc4 / "statistics/index.html"
    stats4.write_text(
        stats4.read_text(encoding="utf-8")
        .replace("no marketing claim", "promotional highlight")
        .replace("excluding team accounts", "all accounts"),
        encoding="utf-8",
    )
    errors_nc4 = validate(site_nc4)
    assert any("no marketing claim" in err for err in errors_nc4)
    assert any("excluding team accounts" in err for err in errors_nc4)

    # NC5: exceeding js/statistics.js byte budget or removing the script fails closed.
    site_nc5 = _copy_site(tmp_path / "nc5")
    script5 = site_nc5 / "js/statistics.js"
    script5.write_text(
        script5.read_text(encoding="utf-8") + (" " * (BYTE_BUDGETS["js/statistics.js"] + 1)),
        encoding="utf-8",
    )
    errors_nc5 = validate(site_nc5)
    assert any("byte budget exceeded: js/statistics.js" in err for err in errors_nc5)

    script5.unlink()
    errors_missing = validate(site_nc5)
    assert any("missing required file" in err and "statistics.js" in err for err in errors_missing)


def test_privacy_and_faq_copy_reflects_cookie_free_statistics_request(tmp_path: Path) -> None:
    """Data-and-privacy, FAQ, About, and Statistics describe actual browser boundaries."""
    data_html = (SITE / "data-and-privacy/index.html").read_text(encoding="utf-8")
    faq_html = (SITE / "faq/index.html").read_text(encoding="utf-8")
    about_html = (SITE / "about/index.html").read_text(encoding="utf-8")
    stats_html = (SITE / "statistics/index.html").read_text(encoding="utf-8")

    assert "Network requests on this website" in data_html
    assert "cookie-free aggregate request" in data_html
    assert "no account credentials or referrer" in data_html
    assert "connect-src set to none" in data_html
    assert "cookie-free aggregate request" in faq_html
    assert "no account credentials or referrer" in faq_html
    assert "cookie-free aggregate request" in about_html
    assert "credentials omitted and no-referrer set" in stats_html

    forbidden = (
        "this website cannot talk to a server",
        "cannot be turned into a tracker",
        "cannot be reported anywhere",
        "browser-enforced zero tracking",
    )
    for page_html in (data_html, faq_html, about_html, stats_html):
        lowered = page_html.lower()
        for phrase in forbidden:
            assert phrase not in lowered

    # Negative control: reintroducing overbroad server-impossibility claims fails validate().
    site_nc6 = _copy_site(tmp_path / "nc6")
    dp6 = site_nc6 / "data-and-privacy/index.html"
    dp6.write_text(
        dp6.read_text(encoding="utf-8").replace(
            "Network requests on this website",
            "This website cannot talk to a server",
            1,
        ),
        encoding="utf-8",
    )
    faq6 = site_nc6 / "faq/index.html"
    faq6.write_text(
        faq6.read_text(encoding="utf-8").replace(
            "no third-party scripts or tracking cookies on this site",
            "browser-enforced zero tracking on this site",
            1,
        ),
        encoding="utf-8",
    )
    errors_nc6 = validate(site_nc6)
    assert any("this website cannot talk to a server" in err for err in errors_nc6)
    assert any("browser-enforced zero tracking" in err for err in errors_nc6)


def test_statistics_js_reader_validates_payloads_and_fail_closed_states() -> None:
    """Measure V8 precise coverage across all contexts of ``docs/site/js/statistics.js``."""
    script_path = SITE / "js/statistics.js"
    harness = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const inspector = require("node:inspector/promises");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const vm = require("node:vm");

const scriptPath = path.resolve(process.argv[1]);
const scriptUrl = pathToFileURL(scriptPath).href;

function makeDoc(omitId) {
  const nodes = {};
  for (const id of [
    "public-statistics-card",
    "public-statistics-status",
    "public-statistics-users",
    "public-statistics-date",
  ]) {
    if (id === omitId) continue;
    const attrs = {};
    nodes[id] = {
      textContent: "",
      attrs,
      setAttribute(k, v) { attrs[k] = v; },
    };
  }
  return {
    nodes,
    getElementById(id) { return nodes[id] || null; },
  };
}

(async () => {
  const session = new inspector.Session();
  session.connect();
  await session.post("Profiler.enable");
  await session.post("Profiler.startPreciseCoverage", { callCount: true, detailed: true });

  const mod = require(scriptPath);

  assert.equal(mod.ENDPOINT, "https://app.fluctara.com/api/v1/public/statistics");
  assert.equal(mod.SCHEMA_ID, "fluctara.public-statistics.v1");

  // Date validation: valid, leap year, non-string, regex, year/month/day bounds, calendar overflow.
  assert.equal(mod.isValidIsoDate("2026-12-04"), true);
  assert.equal(mod.isValidIsoDate("2024-02-29"), true);
  assert.equal(mod.isValidIsoDate(null), false);
  assert.equal(mod.isValidIsoDate("2026/12/04"), false);
  assert.equal(mod.isValidIsoDate("1969-12-31"), false);
  assert.equal(mod.isValidIsoDate("2026-00-10"), false);
  assert.equal(mod.isValidIsoDate("2026-13-10"), false);
  assert.equal(mod.isValidIsoDate("2026-12-00"), false);
  assert.equal(mod.isValidIsoDate("2026-12-32"), false);
  assert.equal(mod.isValidIsoDate("2026-02-30"), false);
  assert.equal(mod.isValidIsoDate("2025-02-29"), false);

  // Payload validation.
  assert.deepEqual(
    mod.parseStatisticsPayload({
      schema: "fluctara.public-statistics.v1",
      registered_users: 0,
      as_of: "2026-12-04",
    }),
    { registeredUsers: "0", asOf: "2026-12-04" },
  );
  assert.deepEqual(
    mod.parseStatisticsPayload({
      schema: "fluctara.public-statistics.v1",
      registered_users: 42,
      as_of: "2026-12-05",
    }),
    { registeredUsers: "42", asOf: "2026-12-05" },
  );
  for (const invalid of [
    null,
    "string",
    [],
    { schema: "wrong.v1", registered_users: 0, as_of: "2026-12-04" },
    { schema: "fluctara.public-statistics.v1", registered_users: null, as_of: null },
    { schema: "fluctara.public-statistics.v1", registered_users: -1, as_of: "2026-12-04" },
    { schema: "fluctara.public-statistics.v1", registered_users: 1.5, as_of: "2026-12-04" },
    { schema: "fluctara.public-statistics.v1", registered_users: "0", as_of: "2026-12-04" },
    { schema: "fluctara.public-statistics.v1", registered_users: 2 ** 53, as_of: "2026-12-04" },
    { schema: "fluctara.public-statistics.v1", registered_users: 5, as_of: "2026-02-30" },
  ]) {
    assert.equal(mod.parseStatisticsPayload(invalid), null);
  }

  // Missing document / non-DOM object / missing elements.
  assert.equal(await mod.loadPublicStatistics(null), "missing");
  assert.equal(await mod.loadPublicStatistics({}), "missing");
  assert.equal(await mod.loadPublicStatistics(makeDoc("public-statistics-card")), "missing");
  assert.equal(await mod.loadPublicStatistics(makeDoc("public-statistics-status")), "missing");
  assert.equal(await mod.loadPublicStatistics(makeDoc("public-statistics-users")), "missing");
  assert.equal(await mod.loadPublicStatistics(makeDoc("public-statistics-date")), "missing");

  // Valid 0 external users + request option audit.
  const doc0 = makeDoc();
  let seenUrl = null;
  let seenOpts = null;
  const r0 = await mod.loadPublicStatistics(doc0, async (url, opts) => {
    seenUrl = url;
    seenOpts = opts;
    return {
      status: 200,
      async json() {
        return { schema: mod.SCHEMA_ID, registered_users: 0, as_of: "2026-12-04" };
      },
    };
  });
  assert.equal(r0, "loaded");
  assert.equal(seenUrl, mod.ENDPOINT);
  assert.equal(seenOpts.method, "GET");
  assert.equal(seenOpts.mode, "cors");
  assert.equal(seenOpts.credentials, "omit");
  assert.equal(seenOpts.referrerPolicy, "no-referrer");
  assert.equal(seenOpts.headers.Accept, "application/json");
  assert.equal(doc0.nodes["public-statistics-card"].attrs["data-statistics-state"], "loaded");
  assert.equal(doc0.nodes["public-statistics-status"].textContent, "Daily UTC snapshot");
  assert.equal(doc0.nodes["public-statistics-users"].textContent, "0");
  assert.equal(doc0.nodes["public-statistics-date"].textContent, "2026-12-04");

  // Pre-snapshot null payload -> unavailable.
  const docNull = makeDoc();
  const rNull = await mod.loadPublicStatistics(docNull, async () => ({
    status: 200,
    async json() {
      return { schema: "fluctara.public-statistics.v1", registered_users: null, as_of: null };
    },
  }));
  assert.equal(rNull, "unavailable");
  assert.equal(docNull.nodes["public-statistics-status"].textContent, "Statistics unavailable");
  assert.equal(docNull.nodes["public-statistics-users"].textContent, "\u2014");
  assert.equal(docNull.nodes["public-statistics-date"].textContent, "\u2014");

  // Non-200 HTTP response -> unavailable.
  const doc503 = makeDoc();
  const fetch503 = async () => ({ status: 503, async json() { return {}; } });
  assert.equal(await mod.loadPublicStatistics(doc503, fetch503), "unavailable");
  assert.equal(doc503.nodes["public-statistics-status"].textContent, "Statistics unavailable");

  // Null response object -> unavailable.
  const docNullRes = makeDoc();
  assert.equal(await mod.loadPublicStatistics(docNullRes, async () => null), "unavailable");

  // Network error -> unavailable.
  const docErr = makeDoc();
  assert.equal(
    await mod.loadPublicStatistics(docErr, async () => { throw new Error("network down"); }),
    "unavailable",
  );
  assert.equal(docErr.nodes["public-statistics-status"].textContent, "Statistics unavailable");

  // Timeout aborts via AbortController -> unavailable.
  const docTimeout = makeDoc();
  let aborted = false;
  const rTimeout = await mod.loadPublicStatistics(
    docTimeout,
    (_url, opts) =>
      new Promise((_resolve, reject) => {
        opts.signal.addEventListener("abort", () => {
          aborted = true;
          reject(new Error("aborted"));
        });
      }),
    15,
  );
  assert.equal(aborted, true);
  assert.equal(rTimeout, "unavailable");

  // Direct module paths with fetch / AbortController absent on globalThis.
  const savedFetch = globalThis.fetch;
  const savedAbort = globalThis.AbortController;
  try {
    globalThis.fetch = undefined;
    const docMissingFetch = makeDoc();
    assert.equal(await mod.loadPublicStatistics(docMissingFetch), "unavailable");

    globalThis.AbortController = undefined;
    globalThis.fetch = async () => ({
      status: 200,
      async json() {
        return { schema: mod.SCHEMA_ID, registered_users: 3, as_of: "2026-12-05" };
      },
    });
    const docGlobalFetch = makeDoc();
    assert.equal(await mod.loadPublicStatistics(docGlobalFetch), "loaded");
    assert.equal(docGlobalFetch.nodes["public-statistics-users"].textContent, "3");
  } finally {
    globalThis.fetch = savedFetch;
    globalThis.AbortController = savedAbort;
  }

  // Browser auto-init and module-guard branches via vm contexts.
  const code = fs.readFileSync(scriptPath, "utf8");
  const docNoFetch = makeDoc();
  vm.runInNewContext(code, { document: docNoFetch, Promise }, { filename: scriptPath });
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(docNoFetch.nodes["public-statistics-status"].textContent, "Statistics unavailable");

  const docNoAbort = makeDoc();
  vm.runInNewContext(
    code,
    {
      document: docNoAbort,
      Promise,
      setTimeout,
      clearTimeout,
      fetch: async () => ({
        status: 200,
        async json() {
          return { schema: mod.SCHEMA_ID, registered_users: 7, as_of: "2026-12-05" };
        },
      }),
    },
    { filename: scriptPath },
  );
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(docNoAbort.nodes["public-statistics-users"].textContent, "7");
  assert.equal(docNoAbort.nodes["public-statistics-date"].textContent, "2026-12-05");

  // Module defined without exports, and inert environment (no module, no document).
  vm.runInNewContext(code, { module: {}, Promise }, { filename: scriptPath });
  vm.runInNewContext(code, { Promise }, { filename: scriptPath });

  // Aggregate V8 precise block coverage across every execution context for statistics.js.
  const { result } = await session.post("Profiler.takePreciseCoverage");
  await session.post("Profiler.stopPreciseCoverage");
  session.disconnect();

  const matching = result.filter((entry) => entry.url === scriptUrl || entry.url === scriptPath);
  assert.ok(matching.length >= 2, `Expected multiple V8 contexts, found ${matching.length}`);
  const coveredBytes = new Uint8Array(code.length);
  const zeroRanges = [];
  for (const entry of matching) {
    for (const fn of entry.functions) {
      for (const r of fn.ranges) {
        if (r.count > 0) {
          for (let i = r.startOffset; i < Math.min(r.endOffset, code.length); i++) {
            coveredBytes[i] = 1;
          }
        }
      }
    }
  }
  // Verify every character inside every non-root V8 range with count === 0 in one context
  // was covered by another context (e.g., require() vs browser auto-init vm).
  for (const entry of matching) {
    for (const fn of entry.functions) {
      for (const r of fn.ranges) {
        if (r.count === 0) {
          let uncovered = false;
          for (let i = r.startOffset; i < Math.min(r.endOffset, code.length); i++) {
            if (coveredBytes[i] === 0 && !/\s/.test(code[i])) {
              uncovered = true;
              break;
            }
          }
          if (uncovered) {
            zeroRanges.push({
              url: entry.url,
              fn: fn.functionName,
              startOffset: r.startOffset,
              endOffset: r.endOffset,
              snippet: code.slice(r.startOffset, r.endOffset),
            });
          }
        }
      }
    }
  }
  assert.deepEqual(zeroRanges, []);

  console.log(JSON.stringify({ ok: true, contexts: matching.length, uncoveredRanges: 0 }));
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
    proc = subprocess.run(
        ["node", "-e", harness, str(script_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node failed: {proc.stderr}\n{proc.stdout}"
    payload = json.loads(proc.stdout.strip())
    assert payload["ok"] is True
    assert payload["contexts"] >= 2
    assert payload["uncoveredRanges"] == 0

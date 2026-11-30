"""Real Chromium acceptance checks for the two GeoCraft creation wizards.

The actual HTML, CSS, wizard controllers, map interactions, and OPFS cache
checks are exercised. Map/search services, the national-download worker, and
world generation use deterministic fixtures. Actual ZIP/download behavior is
covered by browser_tlm_cache.cjs; actual GIS/exports are covered by browser_e2e.py.

Run after ``python scripts/build_browser.py``::

    python tests/wizard_e2e.py --output /tmp/geocraft-wizard-qa

Set CHROMIUM_PATH for a system Chromium, or install Playwright's Chromium.
Screenshots and the JSON report are written outside the repository by default.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SEARCH_EAST, SEARCH_NORTH = 2634378, 1243336
MAP_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="900" height="900" viewBox="0 0 900 900">
<rect width="900" height="900" fill="#c2d6a9"/><path d="M-50 220Q240 55 430 290T950 420V610Q690 760 450 500T-50 430Z" fill="#a6c48e"/>
<path d="M-40 500Q170 290 390 490T950 450" fill="none" stroke="#78bdd3" stroke-width="74"/>
<path d="M140 -40L450 930M-40 170L940 720M-40 740L940 240" fill="none" stroke="#f7efda" stroke-width="27"/>
<g fill="#bcb2a0" stroke="#e6dfcf" stroke-width="6"><path d="M150 120h80v48h-80zM250 180h55v70h-55zM360 110h80v60h-80zM520 620h90v60h-90zM650 550h80v48h-80zM540 230h60v80h-60z"/></g>
<g fill="#7ca36b"><circle cx="690" cy="180" r="48"/><circle cx="760" cy="130" r="43"/><circle cx="770" cy="220" r="52"/><circle cx="110" cy="640" r="60"/><circle cx="180" cy="730" r="50"/></g>
<text x="24" y="872" fill="#35533f" font-family="sans-serif" font-size="18">UI-Prüfkarte · synthetische Testdaten</text></svg>"""

WORLD_WORKER_FIXTURE = """(() => {
  const NativeWorker = window.Worker;
  window.__wizardExports = [];
  window.__wizardTlmStarts = 0;
  window.Worker = class extends EventTarget {
    constructor(url, options) {
      super();
      if (String(url).includes('tlm-worker.js')) window.__wizardTlmStarts++;
      if (!String(url).match(/(?:^|\\/)worker\\.js(?:$|\\?)/)) return new NativeWorker(url, options);
      this.url = String(url); this.onmessage = null; this.onerror = null;
    }
    postMessage(message) { window.__wizardExports.push(message); }
    terminate() { this.terminated = true; }
  };
})();"""

BROWSER_TLM_WORKER_FIXTURE = """self.onmessage = ({data}) => {
  if(data.type === 'start') postMessage({type:'status',state:{status:'downloading',available:false,progress:23,message:'Das Testpaket lädt im Hintergrund'}});
  if(data.type === 'cancel') {
    postMessage({type:'status',state:{status:'paused',available:false,progress:23,message:'Der Testdownload ist pausiert'}});
    postMessage({type:'finished'});
  }
};"""


@contextmanager
def serve():
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def translate_path(self, raw):
            path = unquote(urlsplit(raw).path)
            if path in {"/", "/index.html"}:
                return str(ROOT / "src/geocraft/web/index.html")
            if path.startswith("/static/"):
                directory, relative = ROOT / "src/geocraft/web", path.removeprefix("/static/")
            elif path.startswith("/browser/"):
                directory, relative = ROOT / "dist", path.removeprefix("/browser/") or "index.html"
            else:
                return str(ROOT / "__missing_ui_fixture__")
            candidate = (directory / relative).resolve()
            return str(candidate if candidate.is_relative_to(directory.resolve()) else ROOT / "__missing_ui_fixture__")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@dataclass
class Backend:
    tlm_state: str = "ready"
    tlm_error: bool = False
    requests: list = field(default_factory=list)
    unexpected: list = field(default_factory=list)
    projects: dict = field(default_factory=dict)
    jobs: list = field(default_factory=list)

    @property
    def downloads(self):
        return sum(path == "/api/tlm/download" for _, path, _ in self.requests)

    def tlm(self):
        available = self.tlm_state == "ready"
        return {"status": self.tlm_state, "available": available,
                "progress": 100 if available else 22 if self.tlm_state == "downloading" else 0,
                "message": "Dein Landschaftspaket ist bereit." if available else "Das Landschaftspaket wird vorbereitet.",
                "error": None, "paths": ["/fixture/swisstlm.gpkg"] if available else [],
                "can_download": True, "size_bytes": 4096}

    def route(self, route):
        request = route.request
        parsed = urlsplit(request.url)
        path, method = parsed.path, request.method
        body = request.post_data_json if request.post_data else None
        if parsed.hostname not in {"127.0.0.1", "localhost"}:
            if "wms.geo.admin.ch" in parsed.hostname:
                route.fulfill(content_type="image/svg+xml", body=MAP_SVG)
            elif "SearchServer" in path:
                route.fulfill(json={"results": [{"attrs": {"label": "Olten (SO)", "x": SEARCH_NORTH, "y": SEARCH_EAST,
                                                            "lon": 7.9, "lat": 47.35}}]})
            else:
                self.unexpected.append(request.url)
                route.abort()
            return
        if not path.startswith("/api/"):
            if path == "/browser/tlm-worker.js":
                route.fulfill(content_type="text/javascript", body=BROWSER_TLM_WORKER_FIXTURE)
                return
            if path == "/browser/__seed__":
                route.fulfill(content_type="text/html", body="<!doctype html><title>OPFS test fixture</title>")
                return
            route.continue_()
            return
        self.requests.append((method, path, body))
        response, status = {}, 200
        if path == "/api/map/preview":
            route.fulfill(content_type="image/svg+xml", body=MAP_SVG)
            return
        if path == "/api/status":
            response = {"version": "wizard-qa", "missing_dependencies": [], "max_grid_size": 4096}
        elif path == "/api/sources":
            response = {"sources": [], "presets": []}
        elif path == "/api/places":
            response = {"results": [{"label": "Olten (SO)", "x": SEARCH_EAST, "y": SEARCH_NORTH}]}
        elif path == "/api/tlm/status":
            response = self.tlm() if not self.tlm_error else {"detail": "Statusprüfung vorübergehend nicht erreichbar"}
            status = 503 if self.tlm_error else 200
        elif path == "/api/tlm/download":
            self.tlm_state = "downloading"
            response = self.tlm()
        elif path == "/api/tlm/cancel":
            self.tlm_state = "interrupted"
            response = self.tlm()
        elif path == "/api/projects":
            if method == "POST":
                response = {**body, "id": "a" * 32, "paths": {}, "plan": None, "result": None}
                self.projects[response["id"]] = response
            else:
                response = list(self.projects.values())
        elif path == "/api/jobs":
            response = self.jobs
        elif path.startswith("/api/projects/"):
            pieces = path.split("/")
            project_id = pieces[3]
            project = self.projects.get(project_id, {})
            suffix = pieces[4] if len(pieces) > 4 else ""
            if not suffix:
                if method == "PATCH":
                    project.update(body)
                response = project
            elif suffix == "map-layers":
                response = {"layers": []}
            elif suffix == "files":
                response = {"paths": project.get("paths", {})}
            elif suffix == "preview":
                route.fulfill(content_type="image/svg+xml", body=MAP_SVG)
                return
            elif suffix == "paths":
                project["paths"] = body["paths"]
                response = project
            elif suffix == "workflow":
                response = {"id": "b" * 32, "project_id": project_id, "status": "running", "kind": "workflow",
                            "progress": 10, "message": "Deine Welt entsteht", "logs": [], "result": None}
                self.jobs[:] = [response]
            else:
                self.unexpected.append(path)
                status = 404
        elif path.startswith("/api/jobs/"):
            response = self.jobs[0] if self.jobs else {}
        else:
            self.unexpected.append(path)
            status = 404
        route.fulfill(status=status, json=response)


def assert_no_overflow(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "Page overflows horizontally"


def set_range(page, selector, value):
    control = page.locator(selector)
    assert control.is_visible() and control.is_enabled(), f"Slider is not usable: {selector}"
    control.focus()
    control.evaluate("(input, value) => { input.value = value; input.dispatchEvent(new Event('input', {bubbles:true})); input.dispatchEvent(new Event('change', {bubbles:true})); }", str(value))


def values(page, ids):
    return page.evaluate("ids => Object.fromEntries(ids.map(id => [id, document.getElementById(id).value]))", ids)


def screenshot(page, output, name):
    # Keep the real viewport, then take an overview from scroll position zero.
    # Full-page captures from a scrolled viewport can paint fixed offscreen
    # elements in the middle of the output, which misrepresents the actual UI.
    page.screenshot(path=str(output / f"{name}.png"), animations="disabled")
    position = page.evaluate("({x:scrollX, y:scrollY})")
    page.evaluate("scrollTo({top:0,left:0,behavior:'instant'})")
    page.screenshot(path=str(output / f"{name}-full.png"), full_page=True, animations="disabled")
    page.evaluate("p => scrollTo({top:p.y,left:p.x,behavior:'instant'})", position)


def close_context(context, page, output, name):
    if sys.exc_info()[0] is not None:
        try:
            screenshot(page, output, name + "-failure")
            (output / f"{name}-failure.html").write_text(page.content(), encoding="utf-8")
        except Exception:
            pass
    context.close()


def new_page(browser, backend, *, mobile=False, clock=False, init=None):
    context = browser.new_context(viewport={"width": 390 if mobile else 1440, "height": 844 if mobile else 1050},
                                  reduced_motion="reduce")
    page = context.new_page()
    page.set_default_timeout(7000)
    page.route("**/*", backend.route)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script(WORLD_WORKER_FIXTURE)
    if init:
        page.add_init_script(init)
    if clock:
        instant = datetime(2026, 1, 1, tzinfo=timezone.utc)
        page.clock.install(time=instant)
        page.clock.pause_at(instant)
    return context, page, errors


def desktop_flow(browser, base, output):
    backend = Backend()
    context, page, errors = new_page(browser, backend)
    try:
        page.goto(base)
        page.locator("#wizard-next").wait_for(state="visible")
        assert values(page, ["area-width", "area-height", "resolution"]) == {"area-width": "512", "area-height": "512", "resolution": "1"}
        assert not page.locator("#data").is_visible()
        assert not page.locator("#tlm-dialog").is_visible()
        page.locator('[data-wizard-mode="advanced"]').click()
        page.locator(".coordinate-options > summary").click()
        page.locator("#center-x").fill("")
        page.locator("#wizard-next").click()
        assert page.locator("#area").is_visible(), "Invalid coordinates escaped the location step"
        assert page.locator("#center-x").evaluate("e => e === document.activeElement")
        page.locator("#center-x").fill("2630500")
        page.locator('[data-wizard-mode="basic"]').click()
        page.locator("#place-query").fill("Olten")
        page.locator("#place-query").press("Enter")
        page.locator("#place-results button").first.click()
        assert values(page, ["center-x", "center-y"]) == {"center-x": str(SEARCH_EAST), "center-y": str(SEARCH_NORTH)}
        assert not any(path.endswith("/workflow") for _, path, _ in backend.requests)
        page.locator("#map-image").wait_for(state="visible")
        bounds = page.locator("#map-canvas").bounding_box()
        page.locator("#map-canvas").click(position={"x": bounds["width"] * .65, "y": bounds["height"] * .56})
        after = values(page, ["center-x", "center-y", "area-width", "area-height"])
        assert (after["center-x"], after["center-y"]) != (str(SEARCH_EAST), str(SEARCH_NORTH)), "Basic map click must move the world center"
        assert after["area-width"] == after["area-height"] == "512"
        assert_no_overflow(page)
        screenshot(page, output, "desktop-basic-map")
        page.locator("#wizard-next").click()
        page.locator("#wizard-world").wait_for(state="visible")
        set_range(page, "#basic-forest-density", 2)
        assert page.locator("#forest-density").input_value() == "2"
        before = page.evaluate("payload()")
        page.locator('[data-wizard-mode="advanced"]').click()
        page.locator('[data-wizard-mode="basic"]').click()
        assert page.evaluate("payload()") == before, "Mode switching changed world settings"
        page.locator("#wizard-world").wait_for(state="visible")
        screenshot(page, output, "desktop-basic-world")
        page.locator("#wizard-next").click()
        page.locator("#wizard-play").wait_for(state="visible")
        page.locator('[data-basic-creature="peaceful"]').click()
        assert page.locator("#creature-mode").input_value() == "peaceful"
        page.locator("#wizard-next").click()
        page.locator("#wizard-review").wait_for(state="visible")
        screenshot(page, output, "desktop-basic-review")
        page.locator("#wizard-back").click()
        assert page.locator("#creature-mode").input_value() == "peaceful"
        page.locator('[data-wizard-mode="advanced"]').click()
        page.locator('#wizard-steps [data-step="data"]').click()
        assert page.locator("#data").is_visible()
        screenshot(page, output, "desktop-advanced-data")
        page.locator('#wizard-steps [data-step="wizard-review"]').click()
        page.locator("#workflow-button").click()
        page.wait_for_function("document.querySelector('#job-active').hidden === false")
        saved = next(iter(backend.projects.values()))
        assert saved["forest_density"] == 2 and saved["creature_mode"] == "peaceful"
        assert saved["resolution"] == 1
        assert saved["bbox_lv95"][2] - saved["bbox_lv95"][0] == 512
        assert saved["bbox_lv95"][3] - saved["bbox_lv95"][1] == 512
        assert sum(path.endswith("/workflow") for _, path, _ in backend.requests) == 1
        assert not errors, errors
        assert not backend.unexpected, backend.unexpected
        return {"defaults": "512 × 512 m / 1 m", "search": "Olten", "map_click": True,
                "slider_payload": True, "mode_preservation": True, "back_preservation": True,
                "navigation_validation": True, "workflow_payload": True}
    finally:
        close_context(context, page, output, "desktop-flow")


def desktop_tlm(browser, base, output):
    result = {}
    for choice in ("now", "later", "skip", "countdown", "unavailable"):
        backend = Backend(tlm_state="missing", tlm_error=choice == "unavailable")
        context, page, errors = new_page(browser, backend, clock=True)
        try:
            page.goto(base)
            page.locator("#wizard-next").wait_for(state="visible")
            if choice == "unavailable":
                page.wait_for_function("document.querySelector('#tlm-message').textContent.length > 0")
                page.clock.run_for(12000)
                assert not page.locator("#tlm-dialog").is_visible()
                assert backend.downloads == 0, "Failed status check initiated a national download"
            else:
                page.locator("#tlm-dialog").wait_for(state="visible")
                assert backend.downloads == 0
                if choice == "countdown":
                    screenshot(page, output, "desktop-tlm-prompt")
                    page.clock.run_for(9000)
                    assert backend.downloads == 0, "Download started before ten seconds"
                    page.clock.run_for(1000)
                    page.wait_for_function("!document.querySelector('#tlm-dialog').open")
                    assert backend.downloads == 1
                else:
                    selector = {"now": "#tlm-download-now", "later": "#tlm-later", "skip": "#tlm-skip"}[choice]
                    page.locator(selector).click()
                    page.clock.run_for(12000)
                    assert not page.locator("#tlm-dialog").is_visible()
                    assert backend.downloads == (1 if choice == "now" else 0), f"Unexpected download for {choice}"
                page.clock.run_for(12000)
                assert backend.downloads <= 1, "Countdown/action initiated duplicate downloads"
                assert page.locator("#place-query").is_enabled(), "Background download blocked world configuration"
                if backend.downloads:
                    page.locator("#place-query").focus()
                    page.clock.run_for(3000)
                    assert page.locator("#place-query").evaluate("e => e === document.activeElement"), "Background polling stole keyboard focus"
            assert not errors, errors
            result[choice] = {"download_starts": backend.downloads,
                              "configuration_unblocked": True}
            if backend.downloads:
                result[choice]["polling_keeps_keyboard_focus"] = True
        finally:
            close_context(context, page, output, f"desktop-tlm-{choice}")
    return result


def desktop_basic_tlm_policy(browser, base, output):
    """A Basic job cannot inherit hidden consent from an Advanced data plan."""
    result = {}
    for choice in ("later", "skip"):
        for inherited in ("none", "automatic", "selected"):
            backend = Backend(tlm_state="missing")
            context, page, errors = new_page(browser, backend, clock=True)
            try:
                page.goto(base)
                page.locator("#tlm-dialog").wait_for(state="visible")
                page.wait_for_function("state.pollTimer !== null")
                if inherited != "none":
                    # These values represent the old Advanced form state. They
                    # must remain available when switching back to that mode.
                    page.evaluate("""() => {
                        document.querySelector('#dataset-tlm').checked = true;
                        document.querySelector('#allow-national-download').checked = true;
                    }""")
                if inherited == "selected":
                    saved = page.evaluate("saveProject()")
                    plan = {"assets": [
                        {"id": "dem-safe", "dataset": "dem", "filename": "terrain.tif", "size_bytes": 10},
                        {"id": "tlm-national", "dataset": "tlm", "filename": "national.gpkg.zip",
                         "size_bytes": 5000000000, "requires_confirmation": True},
                    ]}
                    backend.projects[saved["id"]]["plan"] = plan
                    page.evaluate("""plan => {
                        state.project.plan = plan; renderPlan(plan);
                        document.querySelector('#asset-list input[value="tlm-national"]').checked = true;
                    }""", plan)
                page.locator("#tlm-" + choice).click()
                page.clock.run_for(12000)
                page.locator('#wizard-steps [data-step="wizard-review"]').click()
                page.locator("#workflow-button").click()
                page.wait_for_function("!document.querySelector('#job-active').hidden")
                workflows = [body for _, path, body in backend.requests if path.endswith("/workflow")]
                assert len(workflows) == 1
                assert workflows[0]["allow_national_download"] is False, workflows
                assert "tlm-national" not in workflows[0].get("asset_ids", [])
                if inherited == "selected":
                    assert workflows[0]["asset_ids"] == ["dem-safe"]
                    assert page.locator('#asset-list input[value="tlm-national"]').is_checked()
                if inherited != "none":
                    assert page.locator("#allow-national-download").is_checked()
                    assert page.locator("#dataset-tlm").is_checked()
                else:
                    assert "tlm" not in next(iter(backend.projects.values()))["datasets"]
                assert backend.downloads == 0, "Basic bypassed the deferred landscape download"
                assert not errors, errors
                assert not backend.unexpected, backend.unexpected
                result[f"{choice}_{inherited}"] = {
                    "bootstrap_starts": 0, "national_workflow_download": False,
                    "advanced_settings_preserved": True,
                }
            finally:
                close_context(context, page, output, f"desktop-tlm-policy-{choice}-{inherited}")
    return result


def desktop_job_notices(browser, base, output):
    backend = Backend()
    context, page, errors = new_page(browser, backend)
    raw_error = "CityGML enthält kein srsName. Bitte das Quell-Koordinatensystem eintragen."
    raw_warnings = ["LFI-Vegetationshöhen decken 80% des Ausschnitts ab; maskierte Gebäude bleiben ohne CHM-Höhe.",
                    "2D-Gebäudegrundrisse ohne Höhenattribut werden mit 8 m Höhe extrudiert."]
    try:
        page.goto(base)
        page.locator("#wizard-next").wait_for(state="visible")
        page.locator('#wizard-steps [data-step="wizard-review"]').click()
        page.locator("#workflow-button").click()
        page.wait_for_function('window.GeoCraftDesktop.job()?.status === "running"')
        backend.jobs[0].update(status="failed", error=raw_error)
        page.locator("#basic-job-error").wait_for(state="visible")
        assert not page.locator("#job-error").is_visible()
        assert "noch nicht fertig" in page.locator("#basic-job-error").inner_text()
        assert raw_error not in page.locator("body").inner_text()
        screenshot(page, output, "desktop-basic-job-error")
        before = page.evaluate("window.GeoCraftDesktop.payload()")
        page.locator("#basic-job-error button").click()
        assert page.locator("body").get_attribute("data-mode") == "advanced"
        assert page.locator("#job-error").is_visible()
        assert page.locator("#job-error").inner_text() == raw_error
        assert page.locator("#job-error").evaluate("e => e === document.activeElement")
        assert not page.locator("#basic-job-error").is_visible()
        assert page.evaluate("window.GeoCraftDesktop.payload()") == before
        page.locator('[data-wizard-mode="basic"]').click()
        assert page.locator("#basic-job-error").is_visible()
        assert not page.locator("#job-error").is_visible()

        for warnings in [raw_warnings, []]:
            page.locator("#workflow-button").click()
            page.wait_for_function('window.GeoCraftDesktop.job()?.status === "running"')
            assert not page.locator("#basic-job-error").is_visible()
            assert not page.locator("#basic-result-warnings").is_visible()
            backend.jobs[0].update(status="completed", progress=100,
                                   result={"world_mcworld": "world.mcworld", "warnings": warnings})
            page.locator("#job-result").wait_for(state="visible")
            assert page.locator("#download-bedrock").is_visible()
            assert not page.locator("#basic-job-error").is_visible()
            assert not page.locator("#result-warnings").is_visible()
            if not warnings:
                assert not page.locator("#basic-result-warnings").is_visible()
                break
            assert page.locator("#basic-result-warnings").is_visible()
            assert "anders aussehen" in page.locator("#basic-result-warnings").inner_text()
            assert all(w not in page.locator("body").inner_text() for w in raw_warnings)
            page.locator("#basic-result-warnings").scroll_into_view_if_needed()
            screenshot(page, output, "desktop-basic-result-warning")
            page.locator("#basic-result-warnings button").click()
            assert page.locator("body").get_attribute("data-mode") == "advanced"
            assert page.locator("#result-warnings").is_visible()
            assert page.locator("#result-warnings p").all_text_contents() == raw_warnings
            assert page.locator("#result-warnings").evaluate("e => e === document.activeElement")
            assert not page.locator("#basic-result-warnings").is_visible()
            page.locator('[data-wizard-mode="basic"]').click()
            assert page.locator("#basic-result-warnings").is_visible()
        assert not errors, errors
        assert not backend.unexpected, backend.unexpected
        return {"basic_friendly_errors": True, "basic_friendly_warnings": True,
                "advanced_original_details_and_focus": True, "stale_notices_cleared": True}
    finally:
        close_context(context, page, output, "desktop-job-notices")


def desktop_mobile(browser, base, output):
    context, page, errors = new_page(browser, Backend(), mobile=True)
    try:
        page.goto(base)
        page.locator("#wizard-next").wait_for(state="visible")
        assert_no_overflow(page)
        screenshot(page, output, "desktop-mobile-map")
        page.locator("#wizard-next").click()
        page.locator("#wizard-world").wait_for(state="visible")
        assert_no_overflow(page)
        screenshot(page, output, "desktop-mobile-world")
        assert not errors, errors
        return {"viewport": "390 × 844", "horizontal_overflow": False}
    finally:
        close_context(context, page, output, "desktop-mobile")


def dismiss_browser_tlm(page):
    page.locator("#tlm-dialog").wait_for(state="visible")
    page.locator("#tlm-later").click()
    assert not page.locator("#tlm-dialog").is_visible()


def browser_flow(browser, base, output):
    backend = Backend()
    context, page, errors = new_page(browser, backend)
    try:
        page.goto(base + "/browser/")
        page.locator("#wizard-next").wait_for(state="visible")
        dismiss_browser_tlm(page)
        assert values(page, ["width", "height", "resolution"]) == {"width": "512", "height": "512", "resolution": "1"}
        assert page.locator("#mode-basic").get_attribute("aria-pressed") == "true"
        assert not page.locator("#source").is_visible()
        page.locator("#name").fill("")
        page.locator("#wizard-next").click()
        assert page.locator('[data-panel="0"]').is_visible(), "A missing world name escaped the location step"
        assert page.locator("#name").evaluate("e => e === document.activeElement")
        page.locator("#name").fill("Meine Schweizer Welt")
        page.locator("#place-query").fill("Olten")
        page.locator("#place-query").press("Enter")
        page.locator("#place-results button").first.click()
        assert values(page, ["east", "north"]) == {"east": str(SEARCH_EAST), "north": str(SEARCH_NORTH)}
        page.wait_for_function("document.querySelector('#photo').complete && document.querySelector('#photo').naturalWidth > 0")
        bounds = page.locator("#map").bounding_box()
        page.locator("#map").click(position={"x": bounds["width"] * .65, "y": bounds["height"] * .56})
        after = values(page, ["east", "north", "width", "height"])
        assert (after["east"], after["north"]) != (str(SEARCH_EAST), str(SEARCH_NORTH))
        assert after["width"] == after["height"] == "512"
        page.locator("#name").fill("Olten voller Abenteuer")
        page.locator("#name").press("Enter")
        assert page.evaluate("window.__wizardExports.length") == 0, "Enter in a name started an early export"
        page.locator('[data-step="1"]').click()
        set_range(page, "#basic-forest", 2)
        assert page.locator("#forest-density").input_value() == "2"
        before = page.evaluate("options()")
        page.locator("#mode-advanced").click()
        page.locator("#mode-basic").click()
        assert page.evaluate("options()") == before, "Mode switching changed world settings"
        assert_no_overflow(page)
        screenshot(page, output, "browser-basic-world")
        page.locator("#wizard-next").click()
        page.locator('[data-panel="2"]').wait_for(state="visible")
        page.locator('[data-play="peaceful"]').click()
        set_range(page, "#basic-creatures", 3)
        page.locator("#basic-edition").select_option("java")
        assert page.locator("#edition").input_value() == "java", "Basic edition selector did not reach the export settings"
        assert page.locator("#creature-density").input_value() == "3"
        assert page.locator("#creature-mode").input_value() == "peaceful"
        page.locator("#wizard-next").click()
        page.locator('[data-panel="3"]').wait_for(state="visible")
        screenshot(page, output, "browser-basic-review")
        page.locator("#wizard-back").click()
        assert page.locator("#creature-density").input_value() == "3"
        page.locator("#mode-advanced").click()
        page.locator('[data-step="0"]').click()
        page.locator(".data-cabinet > summary").click()
        assert page.locator("#source").is_visible()
        screenshot(page, output, "browser-advanced-map")
        page.locator("#mode-basic").click()
        page.locator('[data-step="3"]').click()
        page.locator("#generate").click()
        page.wait_for_function("window.__wizardExports.length === 1")
        generated = page.evaluate("window.__wizardExports[0].project")
        assert generated["forest_density"] == 2 and generated["creature_density"] == 3
        assert generated["creature_mode"] == "peaceful", generated
        assert generated["export_formats"] == ["java"], generated
        assert generated["resolution"] == 1
        assert generated["bbox_lv95"][2] - generated["bbox_lv95"][0] == 512
        assert generated["bbox_lv95"][3] - generated["bbox_lv95"][1] == 512
        page.locator("#stop").click()
        assert page.locator("#generate").is_enabled()
        assert not errors, errors
        assert not backend.unexpected, backend.unexpected
        return {"defaults": "512 × 512 m / 1 m", "search": "Olten", "map_click": True,
                "slider_payload": True, "mode_preservation": True, "early_submit_guard": True,
                "export_payload": True, "cancel_recovery": True, "navigation_validation": True}
    finally:
        close_context(context, page, output, "browser-flow")


def browser_mobile(browser, base, output):
    context, page, errors = new_page(browser, Backend(), mobile=True)
    try:
        page.goto(base + "/browser/")
        dismiss_browser_tlm(page)
        assert_no_overflow(page)
        screenshot(page, output, "browser-mobile-map")
        page.locator("#wizard-next").click()
        page.locator('[data-panel="1"]').wait_for(state="visible")
        assert_no_overflow(page)
        screenshot(page, output, "browser-mobile-world")
        assert not errors, errors
        return {"viewport": "390 × 844", "horizontal_overflow": False}
    finally:
        close_context(context, page, output, "browser-mobile")


def browser_tlm(browser, base, output):
    result = {}
    for choice in ("now", "later", "skip", "countdown", "unsupported"):
        init = ("Object.defineProperty(navigator.storage, 'getDirectory', {value:async()=>{throw new DOMException('Storage disabled for test','NotAllowedError')}})"
                if choice == "unsupported" else None)
        context, page, errors = new_page(browser, Backend(), clock=True, init=init)
        try:
            page.goto(base + "/browser/")
            page.locator("#wizard-next").wait_for(state="visible")
            if choice == "unsupported":
                page.wait_for_function("document.querySelector('#tlm-chip').textContent.includes('später')")
                page.clock.run_for(12000)
                assert not page.locator("#tlm-dialog").is_visible()
                assert page.evaluate("window.__wizardTlmStarts") == 0
            else:
                page.locator("#tlm-dialog").wait_for(state="visible")
                assert page.evaluate("window.__wizardTlmStarts") == 0
                if choice == "countdown":
                    screenshot(page, output, "browser-tlm-prompt")
                    page.clock.run_for(9000)
                    assert page.evaluate("window.__wizardTlmStarts") == 0
                    page.clock.run_for(1000)
                else:
                    page.locator({"now":"#tlm-now", "later":"#tlm-later", "skip":"#tlm-skip"}[choice]).click()
                    page.clock.run_for(12000)
                assert not page.locator("#tlm-dialog").is_visible()
                expected = 1 if choice in {"now", "countdown"} else 0
                assert page.evaluate("window.__wizardTlmStarts") == expected
                page.clock.run_for(12000)
                assert page.evaluate("window.__wizardTlmStarts") == expected
                assert page.locator("#place-query").is_enabled()
                if expected:
                    page.locator("#tlm-cancel").wait_for(state="visible")
                    page.locator("#tlm-cancel").click()
                    page.wait_for_function("document.querySelector('#tlm-chip').textContent.includes('pausiert')")
            assert not errors, errors
            result[choice] = {"download_starts": page.evaluate("window.__wizardTlmStarts")}
        finally:
            close_context(context, page, output, f"browser-tlm-{choice}")
    return result


def browser_tlm_diagnostics(browser, base, output):
    backend = Backend()
    context, page, errors = new_page(browser, backend)
    raw_error = "Die Landschaftsdatei hat einen ungültigen ZIP-Kopf."
    worker = "self.onmessage = () => { postMessage(" + json.dumps({
        "type": "status", "state": {"status": "failed", "available": False,
                                    "progress": 0, "message": raw_error, "error": raw_error}
    }) + "); postMessage({type:'finished'}); };"
    page.route("**/browser/tlm-worker.js", lambda route: route.fulfill(content_type="text/javascript", body=worker))
    try:
        page.goto(base + "/browser/")
        page.locator("#tlm-dialog").wait_for(state="visible")
        page.locator("#tlm-now").click()
        page.wait_for_function('document.querySelector("#tlm-chip").textContent === "Landschaft erneut laden"')
        assert page.locator("#tlm-progress-panel").is_visible()
        assert "weniger Details" in page.locator("#tlm-progress-message").inner_text()
        assert raw_error not in page.locator("body").inner_text()

        page.locator("#mode-advanced").click()
        assert raw_error in page.locator("#tlm-progress-message").inner_text()
        page.locator("#tlm-open").click()
        assert page.locator("#tlm-dialog").is_visible()
        assert raw_error in page.locator("#tlm-dialog-message").inner_text()
        page.locator("#tlm-now").click()
        page.wait_for_function('window.__wizardTlmStarts === 2 && document.querySelector("#tlm-chip").textContent === "Landschaft erneut laden"')
        page.locator("#mode-basic").click()
        assert "weniger Details" in page.locator("#tlm-progress-message").inner_text()
        assert raw_error not in page.locator("body").inner_text()
        page.locator("#tlm-open").click()
        assert page.locator("#tlm-dialog").is_visible()
        assert "weniger Details" in page.locator("#tlm-dialog-message").inner_text()
        assert raw_error not in page.locator("body").inner_text()
        assert not errors, errors
        assert not backend.unexpected, backend.unexpected
        return {"basic_friendly_download_errors": True, "advanced_original_diagnostics": True,
                "mode_switch_updates_progress_and_dialog": True}
    finally:
        close_context(context, page, output, "browser-tlm-diagnostics")


def browser_cached_tlm(browser, base, output):
    context, page, errors = new_page(browser, Backend())
    try:
        page.goto(base + "/browser/__seed__")
        page.evaluate("""async () => {
          const root=await navigator.storage.getDirectory();
          const folder=await root.getDirectoryHandle('geocraft-tlm-v1',{create:true});
          const bytes=new Uint8Array(64);bytes.set(new TextEncoder().encode('SQLite format 3\\0'));
          const data=await folder.getFileHandle('landscape.gpkg',{create:true});
          const out=await data.createWritable();await out.write(bytes);await out.close();
          const manifest=await folder.getFileHandle('ready.json',{create:true});
          const meta=await manifest.createWritable();
          await meta.write(JSON.stringify({version:1,file:'landscape.gpkg',size:bytes.length,crc32:0,url:'https://data.geo.admin.ch/fixture.gpkg.zip',date:'2026-01-01',completed:new Date().toISOString()}));
          await meta.close();
        }""")
        page.goto(base + "/browser/")
        page.wait_for_function("document.querySelector('#tlm-chip').textContent.includes('im Rucksack')")
        assert not page.locator("#tlm-dialog").is_visible()
        page.reload()
        page.wait_for_function("document.querySelector('#tlm-chip').textContent.includes('im Rucksack')")
        assert not page.locator("#tlm-dialog").is_visible()
        page.locator('[data-step="3"]').click()
        page.locator("#generate").click()
        page.wait_for_function("window.__wizardExports.length === 1")
        assert page.evaluate("window.__wizardExports[0].files.tlm[0].name") == "landscape.gpkg"
        assert page.evaluate("window.__wizardExports[0].project.datasets.includes('tlm')")
        assert page.evaluate("window.__wizardTlmStarts") == 0
        assert not errors, errors
        return {"ready_cache_reused_after_reload": True, "source_attached_to_export": True,
                "download_starts": 0}
    finally:
        close_context(context, page, output, "browser-cached-tlm")


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--surface", choices=("desktop", "browser", "both"), default="both")
    args = parser.parse_args()
    output = args.output or Path(tempfile.mkdtemp(prefix="geocraft-wizard-qa-"))
    output.mkdir(parents=True, exist_ok=True)
    report = {"scope": "Real UI and OPFS cache; fixture map/search/national-download worker/world generation", "checks": {}}
    with serve() as base, sync_playwright() as p:
        options = {"headless": True}
        executable = os.environ.get("CHROMIUM_PATH")
        if executable:
            options["executable_path"] = executable
        browser = p.chromium.launch(**options)
        try:
            if args.surface in {"desktop", "both"}:
                report["checks"]["desktop_flow"] = desktop_flow(browser, base, output)
                report["checks"]["desktop_tlm"] = desktop_tlm(browser, base, output)
                report["checks"]["desktop_basic_tlm_policy"] = desktop_basic_tlm_policy(browser, base, output)
                report["checks"]["desktop_job_notices"] = desktop_job_notices(browser, base, output)
                report["checks"]["desktop_mobile"] = desktop_mobile(browser, base, output)
            if args.surface in {"browser", "both"}:
                report["checks"]["browser_flow"] = browser_flow(browser, base, output)
                report["checks"]["browser_mobile"] = browser_mobile(browser, base, output)
                report["checks"]["browser_tlm"] = browser_tlm(browser, base, output)
                report["checks"]["browser_tlm_diagnostics"] = browser_tlm_diagnostics(browser, base, output)
                report["checks"]["browser_cached_tlm"] = browser_cached_tlm(browser, base, output)
        except Exception as exc:
            report["error"] = str(exc)
            raise
        finally:
            (output / "wizard-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            browser.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Screenshots: {output}")


if __name__ == "__main__":
    main()

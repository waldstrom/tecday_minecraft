/* GeoCraft Studio. No build step, no third-party browser runtime. */
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  project: null, projects: [], plan: null, job: null, busy: false,
  dirty: true, savedPayload: "", pollTimer: null, toastTimer: null,
  previewProject: null, connected: true, polling: false,
  sources: [], sourceFilter: "all", mapLayer: "orthophoto", mapTitle: "Luftbild",
  mapScale: 2.1, mapBounds: null, mapKey: "", mapReady: false, mapTimer: null, mapGeneration: 0,
  mapView: null, mapTool: "pan", mapDrag: null, basemapReady: false,
  localLayers: [], localLayerProject: null, visibleLayers: new Set(),
  layerStatuses: new Map(), layerGeneration: 0, layersRequest: 0, semanticSources: ["osm_waterways", "wetlands", "dry_grasslands", "public_transport"],
};
const ACTIVE_STATES = new Set(["queued", "pending", "running", "starting", "cancelling", "cancel_requested"]);
const SUCCESS_STATES = new Set(["completed", "succeeded", "success", "done"]);
const PATH_FIELDS = [
  ["dem", "Höhenmodell", "GeoTIFF (.tif)"],
  ["orthophoto", "Luftbilder / swissIMAGE", "RGB-GeoTIFF (.tif), mit Koordinatensystem"],
  ["vegetation", "Vegetationshöhe über Grund / LFI", "Vegetationshöhenraster (.tif)"],
  ["forest_mix", "Laubbaumanteil / LFI", "Georeferenziertes Laubbaumraster (.tif)"],
  ["habitat", "Lebensräume / Habitatkarte", "Klassifiziertes Lebensraumraster (.tif)"],
  ["surface", "Oberflächenhöhen / swissSURFACE3D", "GeoTIFF (.tif)"],
  ["bathymetry", "Seebodenhöhen / swissBATHY3D", "GeoTIFF oder ESRI-ASCII-Grid (.tif, .asc)"],
  ["buildings", "Gebäude", "FileGDB-Ordner (.gdb), DXF, CityGML oder GeoPackage"],
  ["tlm", "swissTLM3D gesamt", "FileGDB-Ordner (.gdb) oder GeoPackage"],
  ["landcover", "Bodenbedeckung", "GeoPackage oder Shapefile"],
  ["roads", "Straßen", "GeoPackage oder Shapefile"],
  ["railways", "Bahnlinien", "GeoPackage oder Shapefile"],
  ["water", "Gewässer", "GeoPackage oder Shapefile"],
  ["trees", "Bäume", "GeoPackage oder Shapefile"],
  ["structures", "Weitere Bauwerke", "GeoPackage oder Shapefile"],
];
const DATASET_KEYS = ["dem", "orthophoto", "vegetation", "forest_mix", "habitat", "buildings", "tlm", "surface", "bathymetry"];
const EDITABLE_IDS = ["project-name", "center-x", "center-y", "area-width", "area-height", "resolution", "vertical-scale", "base-y", "terrain-depth", "color-mode", "material-palette", "orthophoto-year", "color-roofs", ...DATASET_KEYS.map((key) => `dataset-${key}`)];
EDITABLE_IDS.push("relief-mode", "edition", "detail-mode", "forest-density", "world-seed", "facade-details", "game-mode", "rtx-export");
const DETAIL_NUMBERS = {
  "creature-density": 2,
  "understory-density": 1, "water-density": 1, "cave-density": 1,
  "building-detail": 1, "bridge-detail": 1, "floor-height": 0, "max-storeys": 0,
  "photo-area-m2": 2500,
};
const DETAIL_CHECKS = {"full-depth": false, "building-cave-links": false, "photo-sports": true, "photo-large-areas": false};
EDITABLE_IDS.push("creature-mode", ...Object.keys(DETAIL_NUMBERS), ...Object.keys(DETAIL_CHECKS));
const FORM_DEFAULTS = {
  "project-name": "Meine Welt", "center-x": 2630500, "center-y": 1267500,
  "area-width": 512, "area-height": 512, resolution: 1, "vertical-scale": 1,
  "relief-mode": "auto", edition: "both", "base-y": 48, "terrain-depth": 40, "color-mode": "orthophoto",
  "material-palette": "balanced", "orthophoto-year": "",
  "detail-mode": "adventure", "forest-density": 1, "world-seed": 7139,
  "game-mode": "creative", "creature-mode": "peaceful", ...DETAIL_NUMBERS,
};

function element(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}
function asList(result, name) { return Array.isArray(result) ? result : (Array.isArray(result?.[name]) ? result[name] : []); }
function jobActive(job = state.job) { return !!job && ACTIVE_STATES.has(String(job.status || "").toLowerCase()); }
function rememberProject(id) { try { if (id) localStorage.setItem("geocraft.project",id); else localStorage.removeItem("geocraft.project"); } catch (_) { /* Storage may be disabled by browser policy. */ } }
function rememberedProject() { try { return localStorage.getItem("geocraft.project"); } catch (_) { return null; } }
function projectId() { return state.project?.id; }
function projectPath(suffix = "") { return `/api/projects/${encodeURIComponent(projectId())}${suffix}`; }
function number(id) { return Number($(id).value); }
function formatNumber(value) { return new Intl.NumberFormat("de-CH", {maximumFractionDigits: 1}).format(value).replaceAll("’", " "); }
function formatBytes(bytes) {
  if (bytes === null || bytes === undefined || !Number.isFinite(Number(bytes))) return "Größe unbekannt";
  const n = Number(bytes);
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let size = n / 1024, index = 0;
  while (size >= 1024 && index < units.length - 1) { size /= 1024; index += 1; }
  return `${new Intl.NumberFormat("de-CH", {maximumFractionDigits: size < 10 ? 2 : 1}).format(size)} ${units[index]}`;
}
function sizeOf(asset) { return asset.size_bytes ?? asset.file_size ?? asset["file:size"] ?? null; }
function messageOf(error) {
  if (typeof error === "string") return error;
  if (Array.isArray(error)) return error.map((item) => item.msg || item.message || JSON.stringify(item)).join(" · ");
  return error?.message || error?.detail || JSON.stringify(error);
}
async function api(path, method = "GET", body, timeout = 90000) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeout);
  try {
    const options = {method, signal: controller.signal, headers: {Accept: "application/json"}, cache: "no-store"};
    if (body !== undefined) { options.headers["Content-Type"] = "application/json"; options.body = JSON.stringify(body); }
    const response = await fetch(path, options);
    const isJson = (response.headers.get("content-type") || "").includes("json");
    const data = isJson ? await response.json() : await response.text();
    if (!response.ok) throw new Error(isJson ? messageOf(data.detail || data.error || data) : `Anfrage fehlgeschlagen (${response.status}).`);
    return data;
  } catch (error) {
    if (error.name === "AbortError") throw new Error("Die Anfrage hat zu lange gedauert. Prüfe den Service und versuche es erneut. Ein bereits gestarteter Auftrag läuft unabhängig weiter.");
    if (error instanceof TypeError) throw new Error("Der lokale Service ist nicht erreichbar. Prüfe, ob das Startfenster noch geöffnet ist.");
    throw error;
  } finally { clearTimeout(timer); }
}
function notice(text, type = "") {
  const box = $("global-notice");
  box.textContent = text;
  box.className = `notice${type ? ` ${type}` : ""}`;
  box.hidden = !text;
}
function toast(text) {
  clearTimeout(state.toastTimer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  state.toastTimer = setTimeout(() => { $("toast").hidden = true; }, 4000);
}
function updateDomainControls() {
  const locked = state.busy || jobActive();
  const classic = $("detail-mode").value === "classic";
  const adventure = $("detail-mode").value === "adventure";
  const interiors = adventure && $("facade-details").checked;
  for (const id of ["forest-density", "understory-density", "water-density", "facade-details"]) $(id).disabled = locked || classic;
  $("cave-density").disabled = locked || !adventure;
  $("building-detail").disabled = locked || !interiors;
  for (const id of ["floor-height", "max-storeys"]) $(id).disabled = locked || !interiors || number("building-detail") === 0;
  $("building-cave-links").disabled = locked || !interiors || number("building-detail") === 0
    || !$("full-depth").checked || number("cave-density") <= 0;
}
function setControls() {
  const locked = state.busy || jobActive();
  const exceptions = new Set(["help-toggle", "help-close", "cancel-button", "source-query"]);
  document.querySelectorAll("button, input, select, textarea").forEach((item) => {
    if (!exceptions.has(item.id) && !item.hasAttribute("data-wizard-independent") && !item.hasAttribute("data-preview-view") && !item.hasAttribute("data-source-filter")) item.disabled = locked || item.dataset.unavailable === "true";
  });
  updateDomainControls();
  $("cancel-button").disabled = !jobActive() || state.busy || ["cancelling", "cancel_requested"].includes(state.job?.status);
  $("download-button").disabled = locked || !selectedAssets().length;
  $("open-output").disabled = state.busy;
  $("process-button").textContent = locked && jobActive() ? "Auftrag läuft …" : "Nur vorhandene Daten verarbeiten ↗";
  $("workflow-button").textContent = locked && jobActive() ? "Deine Welt entsteht …" : "Daten laden & Welt erzeugen ↗";
  $("rtx-export").disabled = locked || $("edition").value === "java";
  $("demo-button").textContent = state.busy ? "Bitte warten …" : "Erst mal ausprobieren ↗";
  window.GeoCraftWizard?.syncControls();
}
async function action(work) {
  if (state.busy) return;
  state.busy = true;
  notice("");
  setControls();
  try { await work(); }
  catch (error) { notice(messageOf(error), "error"); $("global-notice").scrollIntoView({behavior: "smooth", block: "nearest"}); }
  finally { state.busy = false; setControls(); }
}
function markDirty(invalidatePlan = true) {
  state.dirty = true; $("relief-readout").textContent = "";
  $("save-status").textContent = state.project ? "Ungespeicherte Änderungen" : "Noch nicht gespeichert";
  if (invalidatePlan && state.plan) { state.plan = null; $("download-plan").hidden = true; }
  if (state.previewProject) hidePreview();
  updateSummary();
}
function validateForm() {
  const fields = EDITABLE_IDS.filter((id) => !id.startsWith("dataset-"));
  for (const id of fields) {
    const field = $(id);
    if (field.type === "number") {
      if (id === "orthophoto-year" && field.value === "") continue;
      const value = Number(field.value);
      if (!field.value || !Number.isFinite(value) || (field.min && value < Number(field.min)) || (field.max && value > Number(field.max))) {
        window.GeoCraftWizard?.revealField(field);
        throw new Error(`Bitte prüfe „${field.labels?.[0]?.textContent || id}“: Der Wert liegt außerhalb des erlaubten Bereichs.`);
      }
    } else if (!field.checkValidity()) { window.GeoCraftWizard?.revealField(field); field.reportValidity(); throw new Error("Bitte prüfe die markierten Projekteinstellungen."); }
  }
  if (!$("project-name").value.trim()) { window.GeoCraftWizard?.revealField($("project-name")); $("project-name").focus(); throw new Error("Gib deiner Welt einen Namen."); }
  const dimensions = [number("area-width"), number("area-height"), number("resolution")];
  if (dimensions.some((value) => !Number.isFinite(value) || value <= 0)) throw new Error("Breite, Höhe und Blockgröße müssen größer als null sein.");
  if (Math.ceil(dimensions[0] / dimensions[2]) > 4096 || Math.ceil(dimensions[1] / dimensions[2]) > 4096) throw new Error("Maximal 4 096 × 4 096 Blöcke pro Projekt. Verkleinere den Ausschnitt oder erhöhe die Meter pro Block.");
}
function payload() {
  validateForm();
  const x = number("center-x"), y = number("center-y"), w = number("area-width"), h = number("area-height");
  return {
    name: $("project-name").value.trim(), bbox_lv95: [x - w / 2, y - h / 2, x + w / 2, y + h / 2],
    resolution: number("resolution"), vertical_scale: number("vertical-scale"),
    relief_mode: $("relief-mode").value || "auto",
    base_y: number("base-y"), terrain_depth: number("terrain-depth"),
    datasets: DATASET_KEYS.filter((key) => $(`dataset-${key}`).checked),
    color_mode: $("color-mode").value, material_palette: $("material-palette").value,
    orthophoto_year: $("orthophoto-year").value === "" ? null : number("orthophoto-year"),
    color_roofs: $("color-roofs").checked,
    detail_mode: $("detail-mode").value,
    forest_density: number("forest-density"),
    ...Object.fromEntries(Object.keys(DETAIL_NUMBERS).map(id => [id.replaceAll("-", "_"), number(id)])),
    ...Object.fromEntries(Object.keys(DETAIL_CHECKS).map(id => [id.replaceAll("-", "_"), $(id).checked])),
    world_seed: number("world-seed"),
    facade_details: $("facade-details").checked,
    game_mode: $("game-mode").value, creature_mode: $("creature-mode").value,
    rtx_export: $("rtx-export").checked,
    export_formats: ["bedrock", "java"].includes($("edition").value) ? [$("edition").value] : ["bedrock", "java"],
    semantic_sources: state.semanticSources,
    demo: state.project?.demo || false,
  };
}
function updateSummary() {
  const w = number("area-width"), h = number("area-height"), r = number("resolution");
  const valid = Number.isFinite(w) && Number.isFinite(h) && r > 0;
  const areaText = valid ? `${formatNumber(w)} × ${formatNumber(h)} m` : "–";
  const gridText = valid ? `${formatNumber(Math.ceil(w / r))} × ${formatNumber(Math.ceil(h / r))}` : "–";
  $("fact-area").textContent = areaText;
  $("fact-grid").textContent = gridText;
  $("build-size").textContent = `${gridText} Blöcke`;
  const editions = {bedrock:"Bedrock / Education", java:"Java", both:"Bedrock & Java"}[$("edition").value] || "Bedrock & Java";
  $("workflow-java").hidden = $("edition").value === "bedrock";
  $("workflow-bedrock").hidden = $("edition").value === "java";
  $("build-detail").textContent = `${areaText} · ${editions}`;
  const nx = valid ? Math.ceil(w / r) : 0, nz = valid ? Math.ceil(h / r) : 0;
  const exceeds = nx > 4096 || nz > 4096, large = nx > 1024 || nz > 1024;
  $("grid-warning").hidden = !valid || (!exceeds && !large);
  $("grid-warning").textContent = exceeds
    ? "Über dem Limit von 4 096 × 4 096 Blöcken. Ausschnitt verkleinern oder grössere Blöcke wählen."
    : "High-End-Modus: sehr viele Chunks, grosse Datenmengen und lange Verarbeitung. Auf einem starken PC und mit ausreichend freiem Speicher ausführen.";
  const axisChunks = n => Math.floor((n - 1 - Math.floor(n / 2)) / 16) - Math.floor(-Math.floor(n / 2) / 16) + 1;
  const chunks = axisChunks(nx) * axisChunks(nz), complex = nx * nz > 1024 * 1024;
  const mood = {classic:"Geodaten",lush:"Wald & Wasser",adventure:"Wald, Höhlen, Wasser & Gebäude"}[$("detail-mode").value];
  $("world-budget").textContent = valid
    ? formatNumber(chunks) + " Chunks je Edition · " + formatNumber(nx * nz) + " Oberflächenspalten · " + mood
      + ($("rtx-export").checked ? " · separate RTX-Welt + PBR-Paket" : "") + ". "
      + ($("full-depth").checked ? "Volle Tiefe bis Y=−64. " : "")
      + (complex ? "High-End: mindestens 16–32 GB RAM und viel freien SSD-Platz einplanen; Dauer abhängig von Daten und Hardware."
                 : "")
    : "Bitte einen gültigen Kartenausschnitt wählen.";
  $("bbox-label").textContent = `LV95 · ${formatNumber(number("center-x") - w / 2)} / ${formatNumber(number("center-y") - h / 2)} bis ${formatNumber(number("center-x") + w / 2)} / ${formatNumber(number("center-y") + h / 2)}`;
  $("tlm-hint").hidden = !$("dataset-tlm").checked;
  updateDomainControls();
  $("photo-area-field").hidden = !$("photo-large-areas").checked;
  $("imagery-options").hidden = $("color-mode").value !== "orthophoto";
  $("imagery-selection-hint").hidden = $("color-mode").value !== "orthophoto" || $("dataset-orthophoto").checked || !!state.project?.paths?.orthophoto?.length;
  scheduleMap();
  document.querySelectorAll("[data-area]").forEach((button) => button.classList.toggle("selected", Number(button.dataset.area) === w && w === h));
  window.GeoCraftWizard?.sync();
}
async function refreshProjects() {
  const response = await api("/api/projects?summary=true");
  state.projects = asList(response, "projects");
  const select = $("project-select");
  select.replaceChildren(element("option", "", "Neues Projekt"));
  select.firstChild.value = "";
  for (const project of state.projects) {
    const option = element("option", "", `${project.demo ? "Demo · " : ""}${project.name || project.id}`);
    option.value = project.id;
    select.append(option);
  }
  select.value = projectId() || "";
}
async function saveProject() {
  const data = payload();
  const signature = JSON.stringify(data);
  if (state.project && signature === state.savedPayload) return state.project;
  const referenceBefore = $("tlm-reference").value.split(/\r?\n/).map(value => value.trim().replace(/^"(.*)"$/, "$1")).filter(Boolean);
  const referenceUnedited = JSON.stringify(referenceBefore) === JSON.stringify(state.project?.paths?.tlm || []);
  const result = state.project ? await api(projectPath(), "PATCH", data) : await api("/api/projects", "POST", data);
  state.project = result.project || result;
  if (referenceUnedited) {
    const shared = (state.project.paths?.tlm || []).join("\n");
    $("tlm-reference").value = shared;
    const pathField = document.getElementById("path-tlm");
    if (pathField) pathField.value = shared;
  }
  rememberProject(state.project.id);
  state.savedPayload = signature;
  state.dirty = false;
  $("save-status").textContent = "Projekt gespeichert";
  await refreshProjects();
  refreshMapLayers();
  return state.project;
}
function setForm(project) {
  $("relief-readout").textContent = "";
  state.mapView = null; state.semanticSources = Array.isArray(project.semantic_sources) ? [...project.semantic_sources] : ["osm_waterways", "wetlands", "dry_grasslands", "public_transport"];
  document.querySelectorAll("[data-semantic-source]").forEach((input) => { input.checked = state.semanticSources.includes(input.dataset.semanticSource); });
  const bbox = project.bbox_lv95 || [2630244, 1267244, 2630756, 1267756];
  const values = {
    "project-name": project.name || "Meine Welt", "center-x": (bbox[0] + bbox[2]) / 2,
    "center-y": (bbox[1] + bbox[3]) / 2, "area-width": bbox[2] - bbox[0], "area-height": bbox[3] - bbox[1],
    resolution: project.resolution ?? 1, "vertical-scale": project.vertical_scale ?? 1,
    "relief-mode": project.relief_mode ?? "auto",
    edition: project.export_formats?.length === 1 ? project.export_formats[0] : "both",
    "base-y": project.base_y ?? 48, "terrain-depth": project.terrain_depth ?? 40,
    "color-mode": project.color_mode ?? "semantic", "material-palette": project.material_palette ?? "balanced",
    "orthophoto-year": project.orthophoto_year ?? "",
    "detail-mode": project.detail_mode ?? "adventure", "forest-density": project.forest_density ?? 1,
    "world-seed": project.world_seed ?? 7139,
    "game-mode": project.game_mode ?? "creative", "creature-mode": project.creature_mode ?? "default",
  };
  for (const [id, value] of Object.entries(values)) {
    if (id === "resolution" && !Array.from($(id).options).some((option) => Number(option.value) === Number(value))) {
      const option = element("option", "", `${value} m`); option.value = value; $(id).append(option);
    }
    $(id).value = value;
  }
  for (const [id, fallback] of Object.entries(DETAIL_NUMBERS)) $(id).value = project[id.replaceAll("-", "_")] ?? fallback;
  for (const [id, fallback] of Object.entries(DETAIL_CHECKS)) $(id).checked = project[id.replaceAll("-", "_")] ?? fallback;
  const datasets = project.datasets || ["dem", "buildings"];
  for (const key of DATASET_KEYS) $(`dataset-${key}`).checked = datasets.includes(key);
  $("color-roofs").checked = project.color_roofs ?? true;
  $("facade-details").checked = project.facade_details ?? true;
  $("rtx-export").checked = project.rtx_export ?? false;
  updateSummary();
  fillPaths(project.paths || {});
  $("fact-source").textContent = project.demo ? "Synthetische Demo" : "swisstopo / lokal";
  if (state.sources.length) renderSources();
}
async function loadProject(id) {
  if (!id) { newProject(); return; }
  const response = await api(`/api/projects/${encodeURIComponent(id)}`);
  state.project = response.project || response;
  rememberProject(state.project.id);
  state.plan = null;
  $("download-plan").hidden = true;
  setForm(state.project);
  state.savedPayload = JSON.stringify(payload());
  state.dirty = false;
  $("save-status").textContent = "Projekt geladen";
  $("project-select").value = id;
  if (state.project.plan?.assets) renderPlan(state.project.plan);
  hidePreview();
  if (state.project.demo) notice("Dieses Projekt ist eine Offline-Demo mit synthetischen Höhen, Gebäuden und Oberflächen. Es verwendet keine echten Geodaten.");
  const jobs = asList(await api(`/api/jobs?project_id=${encodeURIComponent(id)}&limit=1`), "jobs");
  const recent = jobs[0];
  state.job = recent || null;
  renderJob();
  try { await refreshFiles(); } catch (_) { /* A project can exist before data are attached. */ }
}
function newProject() {
  if (jobActive()) return;
  state.project = null; state.plan = null; state.job = null; state.savedPayload = "";
  state.mapView = null; state.semanticSources = ["osm_waterways", "wetlands", "dry_grasslands", "public_transport"]; resetLocalLayers();
  document.querySelectorAll("[data-semantic-source]").forEach((input) => { input.checked = true; });
  rememberProject(null);
  for (const [id, value] of Object.entries(FORM_DEFAULTS)) $(id).value = value;
  for (const [id, value] of Object.entries(DETAIL_CHECKS)) $(id).checked = value;
  for (const key of DATASET_KEYS) $(`dataset-${key}`).checked = ["dem", "orthophoto", "vegetation", "forest_mix", "habitat", "buildings"].includes(key);
  $("color-roofs").checked = true; $("facade-details").checked = true; $("rtx-export").checked = false; $("allow-national-download").checked = false;
  $("project-select").value = ""; $("place-query").value = ""; $("place-results").hidden = true;
  $("download-plan").hidden = true; $("fact-source").textContent = "swisstopo";
  fillPaths({}); hidePreview(); renderJob(); notice(""); markDirty(); renderSources(); setControls();
  window.GeoCraftWizard?.go("area");
  $("area").scrollIntoView({behavior:"smooth", block:"start"});
}
async function searchPlaces(event) {
  event.preventDefault();
  const query = $("place-query").value.trim();
  if (query.length < 2) return;
  const button = $("search-button"); button.disabled = true; button.textContent = "Suche …";
  const list = $("place-results"); list.hidden = false; list.replaceChildren(element("li", "empty", "Orte werden gesucht …"));
  try {
    const response = await api(`/api/places?q=${encodeURIComponent(query)}`, "GET", undefined, 25000);
    const places = asList(response, "results"); list.replaceChildren();
    if (!places.length) list.append(element("li", "empty", "Hier haben wir noch nichts gefunden. Versuch es mit einem Ortsnamen und dem Kanton, oder klicke auf die Karte."));
    for (const place of places) {
      const item = element("li");
      const label = String(place.label || place.name || "Ort").replace(/<[^>]*>/g, "");
      const choice = element("button", "", label); choice.type = "button";
      choice.addEventListener("click", () => {
        const x = Number(place.x ?? place.easting), y = Number(place.y ?? place.northing);
        if (!Number.isFinite(x) || !Number.isFinite(y)) { notice("Für diesen Treffer wurden keine LV95-Koordinaten geliefert.", "error"); return; }
        state.mapView = null;
        $("center-x").value = Math.round(x); $("center-y").value = Math.round(y);
        $("place-query").value = label; $("place-hint").textContent = `Ausgewählt: ${label}`;
        if ($("project-name").value === "Meine Welt") $("project-name").value = label.split(",")[0].slice(0,80);
        list.hidden = true; markDirty(); hidePreview();
      });
      item.append(choice); list.append(item);
    }
  } catch (error) { list.replaceChildren(element("li", "empty", messageOf(error))); }
  finally { button.disabled = state.busy || jobActive(); button.textContent = "Suchen"; }
}
function renderPlan(plan) {
  state.plan = plan; $("download-plan").hidden = false;
  const assets = plan.assets || []; $("plan-count").textContent = `${assets.length} ${assets.length === 1 ? "Datei" : "Dateien"}`;
  const warnings = $("plan-warnings"); warnings.replaceChildren();
  for (const warning of plan.warnings || []) warnings.append(element("p", "plan-warning", typeof warning === "string" ? warning : warning.message || JSON.stringify(warning)));
  const list = $("asset-list"); list.replaceChildren();
  const reused = Object.entries(plan.local_sources || {});
  if (reused.length) {
    const names = {dem:"Höhenmodell",orthophoto:"Luftbild",vegetation:"LFI-Vegetationshöhe",forest_mix:"LFI-Laubbaumanteil",habitat:"Lebensräume",buildings:"Gebäude",tlm:"swissTLM3D",surface:"Oberflächenhöhe",bathymetry:"Seegrund"};
    const box = element("div", "plan-reuse-summary");
    box.append(element("strong", "", "Vorhandene Dateien werden wiederverwendet"));
    for (const [key, paths] of reused) box.append(element("span", "", `✓ ${names[key] || key} · ${paths.length} ${paths.length === 1 ? "Datei" : "Dateien"}`));
    list.append(box);
  }
  if (!assets.length) list.append(element("p", "asset-empty", reused.length ? "Für die ausgewählten Datensätze ist kein weiterer Download erforderlich. Du kannst die Welt direkt erzeugen." : "Für die gewählten Datenarten wurde in diesem Gebiet kein passender Download gefunden. Passe das Gebiet an oder verwende vorhandene Dateien."));
  assets.forEach((asset, index) => {
    const row = element("label", "asset-item"), input = element("input"); input.type = "checkbox";
    input.value = String(asset.id ?? index); input.dataset.assetIndex = index;
    input.checked = !asset.requires_confirmation && asset.selected !== false;
    input.addEventListener("change", updatePlanSummary);
    const body = element("span", "asset-body");
    body.append(element("span", "asset-title", asset.title || asset.filename || asset.id || "Geodatendatei"));
    const info = element("span", "asset-info");
    info.append(element("span", "", `${asset.dataset || "Daten"} · ${asset.format || "Datei"}`));
    const isWindow = ["cog_window", "feature_window"].includes(asset.download_mode);
    const chunkCount = Number(asset.chunk_count_estimate);
    info.append(element("span", "", isWindow
      ? `Hintergrunddownload · ${Number.isInteger(chunkCount) && chunkCount > 0 ? `${formatNumber(chunkCount)} Startkacheln · ` : ""}Größe nach Zuschnitt`
      : formatBytes(sizeOf(asset))));
    if (asset.download_mode === "feature_window") {
      info.append(element("span", "", "Bei 200 Polygonen pro Kachel wird automatisch feiner unterteilt"));
    }
    if (asset.dataset === "orthophoto") {
      const year = Number(asset.acquisition_year);
      info.append(element("span", "asset-date", year >= 1900 && year <= 2100 ? `Bildjahr ${year} · Jahreszeit nicht bestätigt` : "Bildjahr unbekannt"));
    }
    try {
      const source = new URL(asset.url);
      if (source.protocol === "https:") {
        const link = element("a", "", "Quelle ↗"); link.href = source.href; link.target = "_blank"; link.rel = "noopener noreferrer";
        link.addEventListener("click", (event) => event.stopPropagation()); info.append(link);
      }
    } catch (_) { /* Invalid source links are never emitted into the page. */ }
    body.append(info);
    if (asset.requires_confirmation) body.append(element("span", "asset-note", "Großer bzw. landesweiter Download: ausdrücklich auswählen."));
    row.append(input,body); list.append(row);
  });
  updatePlanSummary();
}
function selectedAssets() {
  if (!state.plan) return [];
  return Array.from(document.querySelectorAll("#asset-list input:checked")).map((input) => state.plan.assets[Number(input.dataset.assetIndex)]).filter(Boolean);
}
function updatePlanSummary() {
  const chosen = selectedAssets();
  const known = chosen.reduce((sum, asset) => sum + (Number(sizeOf(asset)) || 0), 0);
  const unknown = chosen.filter((asset) => sizeOf(asset) === null && !["cog_window", "feature_window"].includes(asset.download_mode)).length;
  const windows = chosen.filter((asset) => ["cog_window", "feature_window"].includes(asset.download_mode)).length;
  $("plan-size").textContent = !chosen.length ? "Keine Datei ausgewählt" : `${chosen.length} ausgewählt · ${known ? formatBytes(known) : ""}${known && unknown ? " + " : ""}${unknown ? `${unknown} mit unbekannter Größe` : ""}${windows ? `${known || unknown ? " + " : ""}${windows} Ausschnittdownload${windows > 1 ? "s" : ""}` : ""}`;
  $("download-button").disabled = state.busy || jobActive() || !chosen.length;
}
function setupPathFields() {
  const container = $("local-path-fields");
  for (const [key, label, hint] of PATH_FIELDS) {
    const wrapper = element("div");
    const caption = element("label", "", label); caption.htmlFor = `path-${key}`;
    const field = element("textarea"); field.id = `path-${key}`; field.rows = key === "dem" ? 2 : 1;
    field.placeholder = hint; field.spellcheck = false; field.setAttribute("aria-label", `${label}: vollständige lokale Pfade, eine Datei pro Zeile`);
    wrapper.append(caption,field); container.append(wrapper);
  }
}
function fillPaths(paths) {
  for (const [key] of PATH_FIELDS) {
    const value = paths[key] || [];
    $(`path-${key}`).value = Array.isArray(value) ? value.join("\n") : String(value);
  }
  $("tlm-reference").value = (paths.tlm || []).join("\n");
  const tlmCount = (paths.tlm || []).length;
  $("tlm-reuse-badge").textContent = tlmCount ? "WIRD WIEDERVERWENDET" : "LOKAL ZUERST";
  $("tlm-reuse-badge").classList.toggle("linked", !!tlmCount);
  $("tlm-reuse-status").textContent = tlmCount ? `${tlmCount} ${tlmCount === 1 ? "Quelldatei verknüpft" : "Quelldateien verknüpft"} · kein erneuter TLM-Download.` : "Die Quelldatei bleibt an ihrem Speicherort.";
  const count = new Set(Object.values(paths).flat().filter(Boolean)).size;
  $("data-state-text").textContent = count ? `${count} lokale ${count === 1 ? "Datenquelle" : "Datenquellen"} zugeordnet.` : "Noch keine lokalen Daten zugeordnet.";
  $("data-state").querySelector(".status-dot").classList.toggle("muted", !count);
}
async function refreshFiles() {
  if (!projectId()) return;
  const response = await api(projectPath("/files"));
  const paths = response.paths || response.project?.paths || {};
  state.project.paths = paths; fillPaths(paths); updateSummary(); refreshMapLayers();
  if (state.job?.status === "failed") renderJob();
}
function hidePreview() {
  $("result-preview").hidden = true;
  $("comparison-view").hidden = true;
  $("result-data-stats").replaceChildren();
  $("result-data-stats").hidden = true;
  $("result-preview-panel").hidden = true;
  $("preview-tabs").replaceChildren();
  document.querySelector(".landscape-art").hidden = false;
  state.previewProject = null;
}
function artifactUrl(id, path) {
  if (!path || String(path).startsWith("/") || String(path).includes("..") || String(path).includes(":")) return null;
  return `/api/artifacts/${encodeURIComponent(id)}/${String(path).split("/").map(encodeURIComponent).join("/")}`;
}
function showPreview(id, job) {
  const key = `${id}:${job?.id || ""}`;
  if (state.previewProject === key) return;
  state.previewProject = key;
  const result = job?.result || {};
  const artifacts = Array.isArray(result.artifacts) ? result.artifacts : [];
  const definitions = [
    ["isometric.png", "3D-Ansicht", "Generierte isometrische Blockvorschau"],
    ["preview.png", "Welt", "Generierte Minecraft-Welt · Norden oben"],
    ["materials.png", "Blockfarben", "Farbzuordnung zu Minecraft-Materialien"],
    ["orthophoto.png", "Luftbild", "Verwendete Bildfarben auf dem Blockraster"],
  ];
  const views = definitions.flatMap(([name, title, description]) => {
    const artifact = artifacts.find((item) => item.name === name || String(item.path || "").endsWith(`/${name}`));
    const url = artifact ? artifactUrl(id, artifact.path) : name === "preview.png" ? `/api/projects/${encodeURIComponent(id)}/preview?v=${encodeURIComponent(job?.id || Date.now())}` : null;
    return url ? [{name, title, description, url}] : [];
  });
  const photoView = views.find((view) => view.name === "orthophoto.png"), materialView = views.find((view) => view.name === "materials.png");
  if (photoView && materialView) views.push({name:"comparison", title:"Vergleich", description:"Luftbild und tatsächliche Blockfarben · gleiche Rasterzellen", kind:"comparison", sourceUrl:photoView.url, materialUrl:materialView.url});
  $("result-preview-panel").hidden = false;
  $("preview-mode").textContent = state.project?.demo ? "SYNTHETISCHE DEMO" : "ERGEBNIS";
  const tabs = $("preview-tabs"); tabs.replaceChildren();
  const img = $("result-preview");
  let viewGeneration = 0;
  function selectView(view) {
    const generation = ++viewGeneration;
    $("comparison-view").hidden = true;
    img.hidden = true; document.querySelector(".landscape-art").hidden = false;
    document.querySelector(".landscape-art span").textContent = "Vorschau wird geladen …";
    Array.from(tabs.children).forEach((tab) => {
      const selected = tab.dataset.previewView === view.name;
      tab.classList.toggle("selected", selected); tab.setAttribute("aria-pressed", String(selected));
    });
    if (view.kind === "comparison") {
      const source = $("comparison-source"), materials = $("comparison-materials");
      const shape = result.metadata?.shape;
      $("comparison-stage").style.aspectRatio = Array.isArray(shape) && shape[0] > 0 && shape[1] > 0 ? `${shape[1]} / ${shape[0]}` : "1 / 1";
      $("comparison-slider").value = "50"; updateComparison();
      let loaded = 0;
      const ready = () => {
        if (state.previewProject !== key || generation !== viewGeneration) return;
        if (++loaded === 2) { document.querySelector(".landscape-art").hidden = true; $("comparison-view").hidden = false; }
      };
      const failed = () => {
        if (state.previewProject !== key || generation !== viewGeneration) return;
        $("comparison-view").hidden = true; document.querySelector(".landscape-art").hidden = false;
        document.querySelector(".landscape-art span").textContent = "Der Bildvergleich konnte nicht geladen werden.";
      };
      source.onload = ready; materials.onload = ready; source.onerror = failed; materials.onerror = failed;
      source.src = view.sourceUrl; materials.src = view.materialUrl;
      $("preview-caption").textContent = view.description;
      return;
    }
    img.onload = () => {
      if (state.previewProject !== key || generation !== viewGeneration) return;
      img.hidden = false; document.querySelector(".landscape-art").hidden = true;
    };
    img.onerror = () => {
      if (state.previewProject !== key || generation !== viewGeneration) return;
      img.hidden = true;
      document.querySelector(".landscape-art").hidden = false;
      document.querySelector(".landscape-art span").textContent = "Diese Vorschau konnte nicht geladen werden.";
    };
    img.alt = view.description;
    img.src = view.url;
    $("preview-caption").textContent = `${view.description}${state.project?.demo ? " · synthetische Demo" : ""}`;
  }
  for (const view of views) {
    const tab = element("button", "chip", view.title); tab.type = "button";
    tab.dataset.previewView = view.name;
    tab.setAttribute("aria-pressed", "false");
    tab.addEventListener("click", () => selectView(view)); tabs.append(tab);
  }
  const metadata = result.metadata || {};
  const photo = metadata.orthophoto || metadata.coloring || {};
  const notes = [];
  if (state.project?.demo) notes.push("Diese Vorschau verwendet synthetische Demonstrationsdaten.");
  else if (views.some((view) => view.name === "orthophoto.png")) notes.push("Luftbild und Blockfarben zeigen dasselbe Raster. Minecraft-Materialien nähern die Bildfarben an; Texturen und Beleuchtung verändern die Darstellung im Spiel.");
  const years = photo.acquisition_years || photo.years;
  if (Array.isArray(years) && years.length) notes.push(`Bildjahre: ${years.join(", ")}.`);
  $("preview-data-note").textContent = notes.join(" ");
  renderResultData(metadata);
  if (views.length) selectView(views[0]);
}
function renderResultData(metadata) {
  const container = $("result-data-stats"); container.replaceChildren();
  const definitions = [
    ["Luftbild", metadata.orthophoto, () => "Verwendete Bildpixel im gewählten Ausschnitt."],
    ["LFI Vegetationshöhe", metadata.vegetation, (data) => `${formatNumber(data.tree_columns || 0)} Rasterzellen ab 2 m Vegetationshöhe über dem Boden.`],
    ["LFI Waldmischung", metadata.forest_mix, (data) => `Bestandsweise Laubbaumwahrscheinlichkeit${Number.isFinite(data.smoothing_metres) ? `, über ${formatNumber(data.smoothing_metres)} m geglättet` : ""}.`],
    ["Lebensraumkarte", metadata.habitat, (data) => `${Object.keys(data.class_columns || {}).length} Lebensraumklassen in Blockmaterialien übersetzt.`],
  ];
  if (metadata.relief) {
    const r = metadata.relief;
    const card = element("div", "result-data-stat");
    card.append(element("span", "", "Relief im Spiel"), element("strong", "", `Y ${r.surface_min_y} bis ${r.surface_max_y}`),
      element("small", "", `${formatNumber(r.height_range_m)} m Höhenunterschied · Höhenfaktor ${Number(r.effective_vertical_scale.toFixed(3))} · Ø ${formatNumber(r.mean_foundation_blocks)} Blöcke Untergrund`));
    container.append(card);
  }
  for (const [title, data, describe] of definitions) {
    if (!data || !Number.isFinite(data.coverage_fraction) || (title === "LFI Vegetationshöhe" && !data.source)) continue;
    const card = element("div", "result-data-stat");
    card.append(element("span", "", title), element("strong", "", `${formatNumber(data.coverage_fraction * 100)} % Abdeckung`), element("small", "", describe(data)));
    container.append(card);
  }
  container.hidden = container.children.length === 0;
}
function updateComparison() {
  const split = Math.min(100, Math.max(0, Number($("comparison-slider").value) || 0));
  $("comparison-materials").style.clipPath = `inset(0 0 0 ${split}%)`;
  $("comparison-line").style.left = `${split}%`;
}
function renderJob() {
  const job = state.job;
  $("job-empty").hidden = !!job; $("job-active").hidden = !job; $("job-result").hidden = true;
  if (!job) { $("job-status").textContent = "Bereit"; $("job-status").className = "job-status"; setControls(); return; }
  const status = String(job.status || "queued").toLowerCase();
  const success = SUCCESS_STATES.has(status), active = jobActive(job), failed = ["failed", "error"].includes(status);
  const statuses = {queued:"Wartet",pending:"Wartet",running:"Läuft",starting:"Startet",cancelling:"Bricht ab",cancel_requested:"Bricht ab",cancelled:"Abgebrochen",canceled:"Abgebrochen",failed:"Fehler",error:"Fehler",completed:"Fertig",succeeded:"Fertig",success:"Fertig",done:"Fertig",interrupted:"Unterbrochen"};
  $("job-status").textContent = statuses[status] || status;
  $("job-status").className = `job-status ${active ? "running" : failed ? "failed" : success ? "completed" : ""}`;
  let progress = Number(job.progress || 0);
  if (!Number.isFinite(progress)) progress = 0;
  progress = Math.max(0, Math.min(100, progress));
  $("job-message").textContent = job.message || (success ? "Auftrag erfolgreich abgeschlossen." : "Auftrag wird vorbereitet …");
  $("job-percentage").textContent = `${Math.round(progress)} %`;
  $("job-progress-bar").style.width = `${progress}%`;
  $("job-progress").setAttribute("aria-valuenow", String(Math.round(progress)));
  const kinds = {download:"Geodaten herunterladen",process:"Minecraft-Welt erzeugen",run:"Download und Verarbeitung",workflow:"Daten verbinden und Welt erzeugen",demo:"Offline-Demo"};
  $("job-kind").textContent = kinds[job.kind] || job.kind || "Verarbeitung";
  $("cancel-button").hidden = !active;
  const error = job.error ? messageOf(job.error) : "";
  $("retry-local").hidden = !failed || !(state.project?.demo || state.project?.paths?.dem?.length);
  $("job-error").textContent = error; $("job-error").hidden = !error;
  const log = $("job-logs"), atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
  const messages = Array.isArray(job.logs) ? job.logs : [];
  log.textContent = messages.slice(-500).map((entry) => {
    if (typeof entry === "string") return entry;
    let time = entry.time || entry.timestamp || "";
    if (time) { const date = new Date(time); if (!Number.isNaN(date.valueOf())) time = date.toLocaleTimeString("de-CH"); }
    return `${time ? `[${time}] ` : ""}${entry.message || entry.text || ""}`;
  }).join("\n") || "Noch keine Protokolleinträge.";
  if (atBottom) log.scrollTop = log.scrollHeight;
  const result = job.result || {};
  const hasBedrock = !!(result.world_mcworld || result.bedrock_world || result.artifacts?.some?.((a) => String(a.path || "").endsWith(".mcworld")));
  const hasJava = !!(result.world_zip || result.world_dir || result.world || result.artifacts?.some?.((a) => String(a.path || "").endsWith(".zip")));
  const hasWorld = hasBedrock || hasJava;
  if (success && hasWorld && job.project_id) {
    $("job-result").hidden = false;
    $("download-world").href = `/api/projects/${encodeURIComponent(job.project_id)}/download-world`;
    $("download-world").hidden = !hasJava;
    $("download-bedrock").href = `/api/projects/${encodeURIComponent(job.project_id)}/download-bedrock`;
    $("download-bedrock").hidden = !hasBedrock;
    $("download-rtx").href = "/api/projects/" + encodeURIComponent(job.project_id) + "/download-rtx";
    $("download-rtx").hidden = !result.world_rtx_mcworld;
    $("download-mcpack").href = "/api/projects/" + encodeURIComponent(job.project_id) + "/download-mcpack";
    $("download-mcpack").hidden = !result.rtx_mcpack;
    $("bedrock-compatibility").hidden = !hasBedrock;
    $("result-description").textContent = state.project?.demo ? "Deine synthetische Demo ist fertig. Wähle die Weltdatei für deine Minecraft-Ausgabe." : "Dein Ausschnitt ist spielbereit. Bedrock als .mcworld importieren oder die Java-Welt als ZIP herunterladen.";
    const warnings = $("result-warnings"); warnings.replaceChildren();
    for (const warning of result.warnings || []) warnings.append(element("p", "plan-warning", typeof warning === "string" ? warning : warning.message || JSON.stringify(warning)));
    const artifacts = $("extra-artifacts"); artifacts.replaceChildren();
    for (const item of Array.isArray(result.artifacts) ? result.artifacts : []) {
      if (!item.path || String(item.path).startsWith("/") || String(item.path).includes("..") || String(item.path).includes(":")) continue;
      const link = element("a", "extra-artifact", `${item.name || item.path} ↓`);
      link.href = `/api/artifacts/${encodeURIComponent(job.project_id)}/${String(item.path).split("/").map(encodeURIComponent).join("/")}`;
      artifacts.append(link);
    }
    showPreview(job.project_id,job);
  }
  setControls();
}
async function startJob(response) {
  const job = response.job || response;
  if (!job.id) throw new Error("Der Service hat keine Auftrags-ID zurückgegeben.");
  state.job = job;
  renderJob();
  $("job-title").scrollIntoView({behavior:"smooth", block:"nearest"});
  schedulePoll(150);
}
function schedulePoll(delay = 1500) { clearTimeout(state.pollTimer); state.pollTimer = setTimeout(poll,delay); }
async function poll() {
  if (state.polling) return;
  state.polling = true;
  try {
    if (state.job?.id && jobActive()) {
      const id = state.job.id;
      const response = await api(`/api/jobs/${encodeURIComponent(id)}`, "GET", undefined, 18000);
      if (state.job?.id === id) {
        const wasActive = jobActive(); state.job = response.job || response;
        renderJob();
        if (wasActive && !jobActive()) {
          try { await refreshFiles(); } catch (_) { /* Preserve the terminal job result if a file refresh fails. */ }
          if (SUCCESS_STATES.has(state.job.status)) toast(state.job.kind === "download" ? "Download abgeschlossen. Die Daten sind bereit." : "Deine Welt wurde erzeugt.");
          if (state.job.kind === "download" && state.job.result?.warnings?.length) notice(state.job.result.warnings.map(messageOf).join(" "), "warning");
        }
      }
    } else {
      // Idle polling still checks the connection; never infer online status
      // merely because no job needs to be fetched.
      await api("/api/status", "GET", undefined, 15000);
    }
    if (!state.connected) { setConnection(true); notice(""); }
  } catch (error) { setConnection(false); notice(`${messageOf(error)} Der Auftrag wird beim nächsten Verbindungsversuch erneut abgefragt.`,"warning"); }
  finally { state.polling = false; schedulePoll(jobActive() ? 1300 : 6000); }
}
function setConnection(online) {
  state.connected = online;
  const label = $("connection-status");
  label.replaceChildren(element("span", `status-dot${online ? "" : " offline"}`), document.createTextNode(online ? "Lokaler Service aktiv" : "Service nicht erreichbar"));
}
async function initialize() {
  setupPathFields(); updateSummary();
  loadMap();
  $("startup-help").hidden = true;
  try {
    const status = await api("/api/status", "GET", undefined, 20000);
    setConnection(true); $("version-label").textContent = `Version ${status.version || "1.0"}`;
    $("version-label").title = status.data_dir ? `Datenverzeichnis: ${status.data_dir}` : "";
    await refreshProjects();
    loadSources();
    const jobs = asList(await api("/api/jobs"),"jobs");
    const active = jobs.find((job) => jobActive(job));
    if (active) {
      if (active.project_id) await loadProject(active.project_id);
      state.job = active; renderJob();
    } else {
      const previous = rememberedProject();
      if (previous && state.projects.some((project) => project.id === previous)) await loadProject(previous);
    }
    const missing = Array.isArray(status.missing_dependencies) ? status.missing_dependencies : Object.entries(status.dependencies || {}).filter(([,value]) => value === false || value?.available === false).map(([key]) => key);
    if (missing.length) notice(`Für die Verarbeitung fehlen noch Abhängigkeiten: ${missing.join(", ")}. Führe die Conda-Installation aus dem Repository aus und starte den Service neu.`,"warning");
  } catch (error) { setConnection(false); notice(messageOf(error),"error"); }
  finally { setControls(); schedulePoll(); }
}

function safeExternalUrl(raw) {
  try { const url = new URL(raw); return url.protocol === "https:" ? url.href : null; }
  catch (_) { return null; }
}
async function loadSources() {
  try {
    const catalog = await api("/api/sources", "GET", undefined, 15000);
    state.sources = asList(catalog, "sources");
    $("source-count").textContent = String(state.sources.length);
    if (catalog.imagery_note) $("imagery-note").textContent = catalog.imagery_note;
    const presets = $("source-presets"); presets.replaceChildren();
    for (const preset of asList(catalog, "presets")) {
      const button = element("button", "source-preset", preset.title || preset.id);
      button.type = "button"; button.title = preset.description || "";
      button.addEventListener("click", () => {
        if (state.busy || jobActive()) return;
        for (const key of DATASET_KEYS) $(`dataset-${key}`).checked = (preset.datasets || []).includes(key);
        if ((preset.datasets || []).includes("orthophoto")) $("color-mode").value = "orthophoto";
        markDirty(); renderSources();
        toast(`Datenpaket „${preset.title || preset.id}“ ausgewählt. Prüfe nun den Downloadplan.`);
      });
      presets.append(button);
    }
    renderSources(); setControls();
  } catch (error) {
    $("source-cards").replaceChildren(element("p", "field-hint", `Die Datenbibliothek konnte nicht geladen werden. ${messageOf(error)}`));
  }
}
function renderSources() {
  const container = $("source-cards"); container.replaceChildren();
  const query = $("source-query").value.trim().toLocaleLowerCase("de");
  const accessLabels = {automatic: "Im Weltexport", aoi: "Ausschnittabfrage", map: "Kartenvergleich", reference: "Quellenlink", local: "Lokaler Import"};
  const sources = state.sources.filter((source) => {
    const accessMatches = state.sourceFilter === "all" || source.access === state.sourceFilter || (state.sourceFilter === "automatic" && source.access === "aoi") || (state.sourceFilter === "reference" && source.access === "local");
    const text = [source.title, source.description, source.role, source.provider, source.category].join(" ").toLocaleLowerCase("de");
    return accessMatches && (!query || text.includes(query));
  });
  if (!sources.length) { container.append(element("p", "field-hint", "Keine passende Quelle. Versuche einen anderen Begriff oder Filter.")); return; }
  for (const source of sources) {
    const card = element("article", "source-card"), head = element("div", "source-card-head");
    head.append(element("h3", "", source.title || source.id), element("span", `source-access ${source.access || "reference"}`, accessLabels[source.access] || "Quellenlink"));
    card.append(head, element("p", "source-provider", `${source.provider || ""}${source.category ? ` · ${source.category}` : ""}`));
    card.append(element("p", "source-description", source.description || ""));
    if (source.role) card.append(element("p", "source-role", source.role));
    const actions = element("div", "source-actions");
    if (source.access === "aoi" && source.semantic_source) {
      const selected = state.semanticSources.includes(source.semantic_source);
      const button = element("button", "text-button", selected ? "✓ Im Ausschnitt aktiviert" : "+ Im Ausschnitt aktivieren"); button.type = "button";
      button.addEventListener("click", () => {
        if (state.busy || jobActive()) return;
        state.semanticSources = selected ? state.semanticSources.filter((key) => key !== source.semantic_source) : [...state.semanticSources, source.semantic_source];
        document.querySelectorAll("[data-semantic-source]").forEach((input) => { input.checked = state.semanticSources.includes(input.dataset.semanticSource); });
        markDirty(); renderSources();
      });
      actions.append(button);
    }
    if (source.downloadable && DATASET_KEYS.includes(source.dataset)) {
      const checked = $(`dataset-${source.dataset}`).checked;
      const button = element("button", "text-button", checked ? "✓ Für Download ausgewählt" : "+ Zum Downloadplan"); button.type = "button";
      button.addEventListener("click", () => {
        if (state.busy || jobActive()) return;
        $(`dataset-${source.dataset}`).checked = !checked;
        if (!checked && source.dataset === "orthophoto") $("color-mode").value = "orthophoto";
        markDirty(); renderSources();
      });
      actions.append(button);
    }
    if (source.map_layer) {
      const button = element("button", "text-button", "Auf Karte ansehen ↗"); button.type = "button";
      button.addEventListener("click", () => {
        if (state.busy || jobActive()) return;
        setMapLayer(source.map_layer, source.title);
        $("map-title").scrollIntoView({behavior: "smooth", block: "start"});
      });
      actions.append(button);
    }
    const url = safeExternalUrl(source.product_url);
    if (url) { const link = element("a", "text-button", "Zur Quelle ↗"); link.href = url; link.target = "_blank"; link.rel = "noopener noreferrer"; actions.append(link); }
    const license = safeExternalUrl(source.license_url);
    if (license) { const link = element("a", "text-button", "Nutzung"); link.href = license; link.target = "_blank"; link.rel = "noopener noreferrer"; actions.append(link); }
    card.append(actions); container.append(card);
  }
  setControls();
}
function scheduleMap() {
  clearTimeout(state.mapTimer);
  state.mapTimer = setTimeout(() => loadMap(), 450);
}
function selectedBounds() {
  const x=number("center-x"), y=number("center-y"), w=number("area-width"), h=number("area-height");
  return [x-w/2,y-h/2,x+w/2,y+h/2];
}
function mapGeometry() {
  const selected = selectedBounds();
  if (!selected.every(Number.isFinite) || selected[2] <= selected[0] || selected[3] <= selected[1]) return null;
  const width=selected[2]-selected[0],height=selected[3]-selected[1];
  const x=state.mapView?.x ?? (selected[0]+selected[2])/2, y=state.mapView?.y ?? (selected[1]+selected[3])/2;
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
  const span=Math.min(75000, Math.max(64, state.mapView?.span ?? Math.max(width,height)*state.mapScale));
  return {x,y,width,height,span,selected,bounds:[x-span/2,y-span/2,x+span/2,y+span/2]};
}
function updateMapOverlay(geometry, selected = geometry.selected) {
  const overlay=$("map-aoi"), bounds=geometry.bounds;
  overlay.style.left=`${100*(selected[0]-bounds[0])/geometry.span}%`;
  overlay.style.top=`${100*(bounds[3]-selected[3])/geometry.span}%`;
  overlay.style.width=`${100*(selected[2]-selected[0])/geometry.span}%`;
  overlay.style.height=`${100*(selected[3]-selected[1])/geometry.span}%`;
  overlay.hidden=selected[2]<bounds[0]||selected[0]>bounds[2]||selected[3]<bounds[1]||selected[1]>bounds[3];
  const raw=geometry.span/5, magnitude=10**Math.floor(Math.log10(raw));
  const nice=[1,2,5,10].map((v)=>v*magnitude).filter((v)=>v<=raw).pop() || magnitude;
  $("map-scale").style.width=`${100*nice/geometry.span}%`;
  $("map-scale").textContent=nice>=1000?`${formatNumber(nice/1000)} km`:`${formatNumber(nice)} m`;
}
function updateMapAvailability() {
  const anyLocal=[...state.layerStatuses.values()].some((value)=>value.status==="loaded");
  $("map-placeholder").hidden=state.basemapReady||anyLocal;
  if (!state.basemapReady&&anyLocal) {
    $("map-status").textContent="Lokale Daten"; $("map-status").className="map-status online";
  }
}
function loadMap(force = false) {
  clearTimeout(state.mapTimer);
  const geometry=mapGeometry(); if (!geometry) return;
  const key=`${state.mapLayer}|${geometry.bounds.map((v)=>v.toFixed(2)).join(",")}`;
  updateMapOverlay(geometry);
  if (key===state.mapKey&&!force) return;
  const generation=++state.mapGeneration;
  state.mapKey=key; state.mapReady=true; state.basemapReady=false; state.mapBounds=geometry.bounds;
  $("map-scene").style.transform="";
  const img=$("map-image"); img.hidden=true;
  $("map-placeholder").hidden=false;
  $("map-message").textContent="Deine Landschaft wird geladen …";
  $("map-error-detail").textContent="Amtliche Kartenansicht von geo.admin.ch";
  $("map-status").textContent="Wird geladen"; $("map-status").className="map-status";
  $("map-feature-info").hidden=true;
  renderLocalOverlays();
  const url=`/api/map/preview?bbox=${geometry.bounds.map((v)=>v.toFixed(2)).join(",")}&layer=${encodeURIComponent(state.mapLayer)}&size=768${force?`&refresh=${Date.now()}`:""}`;
  const pendingImage=new Image(); let expired=false;
  const timeout=setTimeout(()=>{
    if(generation!==state.mapGeneration)return;
    expired=true; mapFailure("Die Hintergrundkarte antwortet nicht. Lokale Daten und die Gebietsauswahl bleiben nutzbar.");
  },65000);
  function mapFailure(message) {
    if(generation!==state.mapGeneration)return;
    state.basemapReady=false; $("map-image").hidden=true;
    $("map-message").textContent="Hintergrundkarte nicht verfügbar";
    $("map-error-detail").textContent=message;
    $("map-status").textContent="Hintergrund offline"; $("map-status").className="map-status offline";
    updateMapAvailability();
  }
  pendingImage.onload=()=>{
    clearTimeout(timeout); if(generation!==state.mapGeneration||expired)return;
    img.src=pendingImage.src; img.alt=`${state.mapTitle}, Norden oben`;
    img.hidden=false; state.basemapReady=true;
    $("map-status").textContent="Karte verfügbar"; $("map-status").className="map-status online";
    updateMapAvailability();
  };
  pendingImage.onerror=()=>{clearTimeout(timeout);mapFailure("Prüfe die Internetverbindung oder lade die Karte erneut. Lokale Raster und Vektoren können unabhängig davon angezeigt werden.");};
  pendingImage.src=url;
}
function setMapLayer(layer,title) {
  state.mapLayer=layer;state.mapTitle=title||layer;
  document.querySelectorAll("[data-map-layer]").forEach((button)=>{
    const selected=button.dataset.mapLayer===layer;
    button.classList.toggle("selected",selected);button.setAttribute("aria-pressed",String(selected));
  });
  const reference=!["orthophoto","map","relief"].includes(layer);
  const source=state.sources.find((item)=>item.map_layer===layer);
  $("map-reference-note").hidden=!reference;
  $("map-reference-note").textContent=reference?`${state.mapTitle} · Referenzkarte. Lokale Exportdaten werden separat als Ebenen eingeblendet.${source?.attribution?` ${source.attribution}.`:""}`:"";
  $("map-attribution").textContent=source&&!String(source.provider).includes("swisstopo")?"geo.admin.ch · "+source.provider:"© swisstopo";
  loadMap();
}
function setMapTool(tool) {
  state.mapTool=tool;
  $("map-canvas").dataset.tool=tool;
  document.querySelectorAll("[data-map-tool]").forEach((button)=>{
    const selected=button.dataset.mapTool===tool;
    button.classList.toggle("selected",selected);button.setAttribute("aria-pressed",String(selected));
  });
  const hints={pan:"Ziehen: Karte verschieben · Strg + Mausrad: zoomen",draw:"Klicken und ziehen: rechteckiges Gebiet festlegen",move:"Ziehen: deinen Gebietsausschnitt verschieben",inspect:"Vektorobjekt anklicken: Klasse, Material und Quelle ansehen"};
  $("map-caption").textContent=hints[tool]||hints.pan;
  $("map-feature-info").hidden=true;
}
function setSelectedBounds(bounds) {
  const x=(bounds[0]+bounds[2])/2,y=(bounds[1]+bounds[3])/2,w=bounds[2]-bounds[0],h=bounds[3]-bounds[1];
  if(![x,y,w,h].every(Number.isFinite)||w<32||h<32) {toast("Zeichne ein Gebiet mit mindestens 32 × 32 Metern.");return false;}
  if(x<2480000||x>2840000||y<1070000||y>1300000||w>65536||h>65536) {toast("Bitte ein Gebiet in der Schweiz mit höchstens 65 536 Metern Seitenlänge wählen.");return false;}
  $("center-x").value=Number(x.toFixed(2));$("center-y").value=Number(y.toFixed(2));
  $("area-width").value=Number(w.toFixed(2));$("area-height").value=Number(h.toFixed(2));
  $("place-hint").textContent="Gebiet in der Karte gewählt. Der Ortsname dient als Orientierung.";
  markDirty();return true;
}
function eventPosition(event) {
  const rect=$("map-canvas").getBoundingClientRect();
  return {x:Math.max(0,Math.min(rect.width,event.clientX-rect.left)),y:Math.max(0,Math.min(rect.height,event.clientY-rect.top)),width:rect.width,height:rect.height};
}
function positionToCoordinates(position,bounds) {
  return [bounds[0]+position.x/position.width*(bounds[2]-bounds[0]),bounds[3]-position.y/position.height*(bounds[3]-bounds[1])];
}
function zoomMap(factor) {
  const geometry=mapGeometry();if(!geometry)return;
  state.mapView={x:geometry.x,y:geometry.y,span:Math.min(75000,Math.max(64,geometry.span*factor))};loadMap();
}
function startMapDrag(event) {
  if(state.mapDrag||state.busy||jobActive()||event.button!==0||event.target.closest("button")||state.mapTool==="inspect")return;
  const geometry=mapGeometry();if(!geometry)return;
  event.preventDefault();const position=eventPosition(event);
  state.mapDrag={pointerId:event.pointerId,tool:state.mapTool,start:position,last:position,geometry};
  $("map-canvas").setPointerCapture(event.pointerId);$("map-canvas").classList.add("dragging");
  $("map-feature-info").hidden=true;
  if(state.mapTool==="draw") {$("map-draw-rectangle").hidden=false;updateMapDrag(event);}
}
function updateMapDrag(event) {
  const drag=state.mapDrag;if(!drag||event.pointerId!==drag.pointerId)return;
  const position=eventPosition(event);drag.last=position;
  const dx=position.x-drag.start.x,dy=position.y-drag.start.y;
  if(drag.tool==="pan")$("map-scene").style.transform=`translate(${dx}px,${dy}px)`;
  else if(drag.tool==="move") {
    const east=dx/position.width*drag.geometry.span,north=-dy/position.height*drag.geometry.span;
    const b=drag.geometry.selected;updateMapOverlay(drag.geometry,[b[0]+east,b[1]+north,b[2]+east,b[3]+north]);
  } else if(drag.tool==="draw") {
    const rectangle=$("map-draw-rectangle");
    rectangle.style.left=`${Math.min(position.x,drag.start.x)}px`;rectangle.style.top=`${Math.min(position.y,drag.start.y)}px`;
    rectangle.style.width=`${Math.abs(dx)}px`;rectangle.style.height=`${Math.abs(dy)}px`;
    $("map-draw-size").textContent=`${formatNumber(Math.abs(dx)/position.width*drag.geometry.span)} × ${formatNumber(Math.abs(dy)/position.height*drag.geometry.span)} m`;
  }
}
function endMapDrag(event,cancelled=false) {
  const drag=state.mapDrag;if(!drag||event.pointerId!==drag.pointerId)return;
  if(!cancelled)updateMapDrag(event);
  state.mapDrag=null;$("map-canvas").classList.remove("dragging");$("map-draw-rectangle").hidden=true;$("map-scene").style.transform="";
  if($("map-canvas").hasPointerCapture(event.pointerId))$("map-canvas").releasePointerCapture(event.pointerId);
  if(cancelled){updateMapOverlay(drag.geometry);return;}
  const position=drag.last,dx=position.x-drag.start.x,dy=position.y-drag.start.y;
  if(Math.abs(dx)+Math.abs(dy)<4){
    if(window.GeoCraftWizard?.mode()==="basic" && drag.tool==="pan") {
      const point=positionToCoordinates(position,drag.geometry.bounds);
      const w=number("area-width"),h=number("area-height");
      setSelectedBounds([Math.round(point[0])-w/2,Math.round(point[1])-h/2,Math.round(point[0])+w/2,Math.round(point[1])+h/2]);
    }
    updateMapOverlay(mapGeometry());return;
  }
  if(drag.tool==="pan") {
    state.mapView={x:Math.max(2480000,Math.min(2840000,drag.geometry.x-dx/position.width*drag.geometry.span)),y:Math.max(1070000,Math.min(1300000,drag.geometry.y+dy/position.height*drag.geometry.span)),span:drag.geometry.span};loadMap();
  } else if(drag.tool==="move") {
    const east=dx/position.width*drag.geometry.span,north=-dy/position.height*drag.geometry.span,b=drag.geometry.selected;
    setSelectedBounds([b[0]+east,b[1]+north,b[2]+east,b[3]+north]);updateMapOverlay(mapGeometry());
  } else if(drag.tool==="draw") {
    const a=positionToCoordinates(drag.start,drag.geometry.bounds),b=positionToCoordinates(position,drag.geometry.bounds),r=number("resolution")||2;
    const x0=Math.floor(Math.min(a[0],b[0])/r)*r,y0=Math.floor(Math.min(a[1],b[1])/r)*r;
    const x1=Math.ceil(Math.max(a[0],b[0])/r)*r,y1=Math.ceil(Math.max(a[1],b[1])/r)*r;
    if(setSelectedBounds([x0,y0,x1,y1])){setMapTool("move");toast("Gebiet übernommen. Du kannst es jetzt verschieben oder die Daten verbinden.");}
  }
}
function resetLocalLayers() {
  ++state.layersRequest;++state.layerGeneration;
  state.localLayers=[];state.visibleLayers=new Set();state.layerStatuses=new Map();state.localLayerProject=null;
  $("map-raster-layers").replaceChildren();$("map-vector-layers").replaceChildren();
  renderMapLayerList();updateMapAvailability();
}
async function refreshMapLayers() {
  const id=projectId();if(!id){resetLocalLayers();return;}
  const request=++state.layersRequest;
  try {
    const result=await api(`/api/projects/${encodeURIComponent(id)}/map-layers`,"GET",undefined,30000);
    if(request!==state.layersRequest||projectId()!==id)return;
    const fresh=state.localLayerProject!==id;
    const previouslyAvailable=new Set(state.localLayers.filter((layer)=>layer.available).map((layer)=>layer.id));
    state.localLayerProject=id;state.localLayers=asList(result,"layers");
    if(fresh)state.visibleLayers=new Set(state.localLayers.filter((layer)=>layer.available&&(layer.type==="vector"||layer.id==="orthophoto")).map((layer)=>layer.id));
    else for(const layer of state.localLayers){
      if(!layer.available)state.visibleLayers.delete(layer.id);
      else if(!previouslyAvailable.has(layer.id)&&(layer.type==="vector"||layer.id==="orthophoto"))state.visibleLayers.add(layer.id);
    }
    $("map-layer-notice").textContent=(result.warnings||[]).map(messageOf).join(" ")||"Lokale Daten im aktuellen Kartenausschnitt. Ebenen lassen sich unabhängig von der Hintergrundkarte einblenden.";
    renderMapLayerList();renderLocalOverlays();
  } catch(error) {
    if(request!==state.layersRequest||projectId()!==id)return;
    $("map-layer-notice").textContent=`Die lokalen Kartenebenen konnten nicht geprüft werden. ${messageOf(error)}`;
  }
}
function layerColor(layer) {
  if(/^#[0-9a-f]{6}$/i.test(layer.color||""))return layer.color;
  const colors={buildings:"#ba7953",water:"#4f9ca6",railways:"#54585f",roads:"#c8a45c",trees:"#668f50",landcover:"#91ad67",vegetation:"#4d975e",forest_mix:"#9ca653",habitat:"#879f72",orthophoto:"#729b70",dem:"#bca77a",bathymetry:"#5096bd",surface:"#9c8e65"};
  return colors[layer.id]||"#799882";
}
function renderMapLayerList() {
  const container=$("map-layer-list");container.replaceChildren();
  const available=state.localLayers.filter((layer)=>layer.available).length;
  $("map-layer-count").textContent=`${available} verfügbar`;
  if(!projectId())$("map-layer-notice").textContent="Speichere dein Projekt und verknüpfe oder lade Daten. Hier erscheinen deren verfügbare Kartenebenen.";
  for(const layer of state.localLayers) {
    const row=element("label",`local-map-layer${layer.available?"":" unavailable"}`),checkbox=element("input");checkbox.type="checkbox";
    checkbox.checked=state.visibleLayers.has(layer.id)&&!!layer.available;checkbox.disabled=!layer.available;checkbox.dataset.unavailable=String(!layer.available);
    checkbox.addEventListener("change",()=>{if(checkbox.checked)state.visibleLayers.add(layer.id);else state.visibleLayers.delete(layer.id);renderLocalOverlays();});
    const swatch=element("i","layer-swatch");swatch.style.background=layerColor(layer);
    const title=element("span","local-map-layer-title",layer.title||layer.id);
    if(layer.description)title.title=layer.description;
    const status=element("span","layer-availability");status.dataset.layerStatus=layer.id;
    const count=Number(layer.path_count);
    status.textContent=layer.available?(Number.isFinite(count)&&count>0?`${count} ${count===1?"Datei":"Dateien"}`:layer.type==="vector"?"Vektordaten":"Rasterdaten"):"Noch nicht verknüpft";
    row.append(checkbox,swatch,title,status);container.append(row);
  }
  renderMapLegend();setControls();
}
function setLayerStatus(id,status,message) {
  state.layerStatuses.set(id,{status,message});
  for(const node of document.querySelectorAll("[data-layer-status]"))if(node.dataset.layerStatus===id){node.textContent=message;node.classList.toggle("layer-error",status==="failed");}
  updateMapAvailability();
}
function renderMapLegend() {
  const box=$("map-legend");box.replaceChildren();
  for(const layer of state.localLayers.filter((item)=>item.available&&state.visibleLayers.has(item.id))) {
    const group=element("div","legend-group");group.append(element("strong","",layer.title||layer.id));
    const entries=Array.isArray(layer.legend)&&layer.legend.length?layer.legend:[{label:layer.type==="raster"?"Rasterdarstellung":"Geometrie",color:layerColor(layer)}];
    for(const item of entries.slice(0,12)) {
      const entry=element("span","legend-entry"),swatch=element("i","legend-swatch");
      swatch.style.background=/^#[0-9a-f]{6}$/i.test(item.color||"")?item.color:layerColor(layer);
      entry.append(swatch,document.createTextNode(item.label||String(item.value??"")));group.append(entry);
    }
    box.append(group);
  }
}
function svgElement(tag,attributes={}) {
  const node=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [key,value]of Object.entries(attributes))node.setAttribute(key,String(value));return node;
}
function featureGeometry(geometry,bounds,color) {
  if(geometry?.type==="GeometryCollection"&&Array.isArray(geometry.geometries)){
    const group=svgElement("g");
    for(const child of geometry.geometries.slice(0,1000)){const node=featureGeometry(child,bounds,color);if(node)group.append(node);}
    return group.children.length?group:null;
  }
  if(!geometry||!Array.isArray(geometry.coordinates))return null;
  let budget=50000;
  function point(coords) {
    if(!Array.isArray(coords)||!Number.isFinite(coords[0])||!Number.isFinite(coords[1])||--budget<0)return null;
    const x=(coords[0]-bounds[0])/(bounds[2]-bounds[0])*768,y=(bounds[3]-coords[1])/(bounds[3]-bounds[1])*768;
    if(!Number.isFinite(x)||!Number.isFinite(y)||Math.abs(x)>100000||Math.abs(y)>100000)return null;
    return [x,y];
  }
  function line(coords,closed=false) {
    if(!Array.isArray(coords))return "";
    const points=coords.map(point).filter(Boolean);if(points.length<2)return "";
    return points.map((p,i)=>`${i?"L":"M"}${p[0].toFixed(2)},${p[1].toFixed(2)}`).join(" ")+(closed?" Z":"");
  }
  const type=geometry.type,coords=geometry.coordinates;let path="",polygon=false;
  if(type==="Point"||type==="MultiPoint") {
    const group=svgElement("g",{fill:color,stroke:"#fffef1","stroke-width":1.1});
    for(const c of type==="Point"?[coords]:coords){const p=point(c);if(p)group.append(svgElement("circle",{cx:p[0],cy:p[1],r:3.6}));}return group;
  }
  if(type==="LineString")path=line(coords);
  else if(type==="MultiLineString")path=coords.map((c)=>line(c)).join(" ");
  else if(type==="Polygon"){polygon=true;path=coords.map((c)=>line(c,true)).join(" ");}
  else if(type==="MultiPolygon"){polygon=true;path=coords.flatMap((c)=>c.map((ring)=>line(ring,true))).join(" ");}
  if(!path)return null;
  return svgElement("path",{d:path,fill:polygon?color:"none","fill-opacity":polygon ? .28 : 0,"fill-rule":"evenodd",stroke:color,"stroke-width":polygon?1.3:2,"stroke-linecap":"round","stroke-linejoin":"round","vector-effect":"non-scaling-stroke"});
}
async function renderLocalOverlays() {
  const generation=++state.layerGeneration,id=projectId(),bounds=state.mapBounds;
  const rasterBox=$("map-raster-layers"),vectorBox=$("map-vector-layers");rasterBox.replaceChildren();vectorBox.replaceChildren();
  state.layerStatuses=new Map();renderMapLegend();
  if(!id||!bounds){updateMapAvailability();return;}
  const selected=state.localLayers.filter((layer)=>layer.available&&state.visibleLayers.has(layer.id));
  await Promise.allSettled(selected.map(async(layer)=>{
    const url=`/api/projects/${encodeURIComponent(id)}/map-data?bbox=${bounds.map((v)=>v.toFixed(2)).join(",")}&layer=${encodeURIComponent(layer.id)}&size=768`;
    setLayerStatus(layer.id,"loading","Wird geladen …");
    if(layer.type==="raster") {
      const img=new Image();img.className="map-raster-overlay";img.alt=layer.title||layer.id;img.draggable=false;img.style.opacity=layer.id==="orthophoto"?"1":"0.72";
      rasterBox.append(img);
      img.onload=()=>{if(generation===state.layerGeneration)setLayerStatus(layer.id,"loaded","Eingeblendet");};
      img.onerror=()=>{img.hidden=true;if(generation===state.layerGeneration)setLayerStatus(layer.id,"failed","Keine Darstellung");};
      img.src=url;return;
    }
    try {
      const data=await api(url,"GET",undefined,45000);
      if(generation!==state.layerGeneration||id!==projectId())return;
      if(data.type!=="FeatureCollection"||!Array.isArray(data.features))throw new Error("Keine gültigen Vektordaten.");
      const crs=typeof data.crs==="string"?data.crs:data.crs?.properties?.name;
      if(crs&&!String(crs).includes("2056"))throw new Error("Die Kartenprojektion der Vektordaten stimmt nicht überein.");
      const group=svgElement("g",{"data-local-layer":layer.id});vectorBox.append(group);
      let count=0;
      for(const feature of data.features.slice(0,4000)) {
        const props=feature.properties||{},rawColor=props.color||props._color||props.material_color;
        const color=/^#[0-9a-f]{6}$/i.test(rawColor||"")?rawColor:layerColor(layer);
        const node=featureGeometry(feature.geometry,bounds,color);if(!node)continue;
        node.classList.add("map-vector-feature");node.geocraftFeature={layer,properties:props};
        const title=svgElement("title");title.textContent=String(props.name||props.NAME||props.OBJEKTART_TXT||props.OBJEKTART||layer.title||layer.id);node.append(title);group.append(node);count++;
      }
      const clipped=!!(data.truncated||data.features.length>4000);
      setLayerStatus(layer.id,"loaded",`${count} ${data.representation==="envelopes"?"Gebäudehüllen":count===1?"Objekt":"Objekte"}${clipped?" · begrenzt":""}`);
      if(data.representation==="envelopes")$("map-layer-notice").textContent="Gebäude erscheinen in der Übersicht als Begrenzungsrechtecke. Für Gebäudegrundrisse hineinzoomen.";
      else if(clipped)$("map-layer-notice").textContent="Die Kartenanzeige begrenzt die Objektzahl. Zoome für mehr Details hinein. Der Weltexport verarbeitet den gewählten Ausschnitt unabhängig davon.";
    } catch(error) {
      if(generation!==state.layerGeneration)return;
      setLayerStatus(layer.id,"failed","Nicht darstellbar");
      $("map-layer-notice").textContent=`${layer.title||layer.id}: ${messageOf(error)}`;
    }
  }));
  if(generation===state.layerGeneration)updateMapAvailability();
}
function inspectMapFeature(event) {
  if(state.mapTool!=="inspect")return;
  let target=event.target,feature=null;
  while(target&&target!==$("map-vector-layers")){if(target.geocraftFeature){feature=target.geocraftFeature;break;}target=target.parentNode;}
  const popup=$("map-feature-info");popup.replaceChildren();
  if(!feature){popup.hidden=true;return;}
  popup.append(element("strong","",feature.layer.title||feature.layer.id));
  const semanticLabels={_semantic_class:"Landschaftstyp",_semantic_material:"Minecraft-Material",_semantic_source:"Datenquelle"};
  const semantic=Object.entries(feature.properties).filter(([key,value])=>semanticLabels[key]&&value!==null).map(([key,value])=>[semanticLabels[key],value]);
  const values=[...semantic,...Object.entries(feature.properties).filter(([key,value])=>value!==null&&typeof value!=="object"&&!key.startsWith("_"))].slice(0,7);
  for(const [key,value]of values){const row=element("span","feature-property");row.append(element("b","",key),document.createTextNode(String(value).slice(0,160)));popup.append(row);}
  if(!values.length)popup.append(element("span","","Geometrie aus der verknüpften Datenquelle."));
  popup.hidden=false;
}
async function attachTlmReference() {
  await saveProject();
  const paths=$("tlm-reference").value.split(/\r?\n/).map((value)=>value.trim().replace(/^"(.*)"$/,"$1")).filter(Boolean);
  const response=await api(projectPath("/paths"),"POST",{paths:{tlm:paths}});
  state.project=response.project||response;fillPaths(state.project.paths||{});
  if(paths.length){$("dataset-tlm").checked=true;markDirty();await saveProject();}
  refreshMapLayers();renderSources();
  return paths;
}

document.querySelectorAll("[data-semantic-source]").forEach((input) => input.addEventListener("change", () => {
  state.semanticSources = Array.from(document.querySelectorAll("[data-semantic-source]:checked")).map((item) => item.dataset.semanticSource);
  markDirty(); renderSources();
}));
$("comparison-slider").addEventListener("input", updateComparison);
$("source-query").addEventListener("input", renderSources);
document.querySelectorAll("[data-source-filter]").forEach((button) => button.addEventListener("click", () => {
  state.sourceFilter = button.dataset.sourceFilter;
  document.querySelectorAll("[data-source-filter]").forEach((item) => item.classList.toggle("selected", item === button));
  renderSources();
}));
document.querySelectorAll("[data-map-layer]").forEach((button) => button.addEventListener("click", () => setMapLayer(button.dataset.mapLayer, button.textContent)));
$("map-refresh").addEventListener("click",()=>loadMap(true));
$("map-zoom-in").addEventListener("click",()=>zoomMap(1/1.4));
$("map-zoom-out").addEventListener("click",()=>zoomMap(1.4));
$("map-fit").addEventListener("click",()=>{state.mapView=null;state.mapScale=2.1;loadMap();});
$("refresh-map-layers").addEventListener("click",refreshMapLayers);
document.querySelectorAll("[data-map-tool]").forEach((button)=>button.addEventListener("click",()=>setMapTool(button.dataset.mapTool)));
$("map-canvas").addEventListener("pointerdown",startMapDrag);
$("map-canvas").addEventListener("pointermove",updateMapDrag);
$("map-canvas").addEventListener("pointerup",(event)=>endMapDrag(event));
$("map-canvas").addEventListener("pointercancel",(event)=>endMapDrag(event,true));
$("map-canvas").addEventListener("wheel",(event)=>{
  if(!event.ctrlKey||state.busy||jobActive())return;event.preventDefault();zoomMap(event.deltaY<0?1/1.25:1.25);
},{passive:false});
$("map-vector-layers").addEventListener("click",inspectMapFeature);
$("map-canvas").addEventListener("keydown",(event)=>{
  if(event.target!==$("map-canvas")||state.busy||jobActive())return;
  if(event.key==="Escape"){if(state.mapDrag)endMapDrag({pointerId:state.mapDrag.pointerId},true);$("map-feature-info").hidden=true;return;}
  if(!["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(event.key))return;
  event.preventDefault();const geometry=mapGeometry();if(!geometry)return;
  const delta=(state.mapTool==="pan"?geometry.span:Math.max(geometry.width,geometry.height))/10;
  const east=event.key==="ArrowRight"?delta:event.key==="ArrowLeft"?-delta:0,north=event.key==="ArrowUp"?delta:event.key==="ArrowDown"?-delta:0;
  if(state.mapTool==="pan"){state.mapView={x:geometry.x+east,y:geometry.y+north,span:geometry.span};loadMap();}
  else {const b=geometry.selected;setSelectedBounds([b[0]+east,b[1]+north,b[2]+east,b[3]+north]);}
});
$("attach-tlm").addEventListener("click",()=>action(async()=>{await attachTlmReference();toast("TLM-Quelle verknüpft. Sie wird für diesen Ausschnitt wiederverwendet.");}));
$("workflow-button").addEventListener("click",()=>action(async()=>{
  await saveProject();
  const typed=$("tlm-reference").value.split(/\r?\n/).map((value)=>value.trim().replace(/^"(.*)"$/,"$1")).filter(Boolean);
  if(JSON.stringify(typed)!==JSON.stringify(state.project.paths?.tlm||[]))await attachTlmReference();
  // Basic prepares national TLM only through the separate landscape backpack.
  // Keep Advanced settings intact, but never inherit a hidden national download
  // (including an explicitly selected old plan asset) into a Basic world job.
  const basic=window.GeoCraftWizard?.mode()==="basic";
  const selected=selectedAssets().filter((asset)=>!basic||asset.dataset!=="tlm");
  const allowNational=!basic&&($("allow-national-download").checked||selected.some((asset)=>asset.dataset==="tlm"&&asset.requires_confirmation));
  const workflowOptions={reuse_local:true,allow_national_download:allowNational};
  if(state.plan)workflowOptions.asset_ids=selected.map((asset)=>asset.id);
  hidePreview();
  await startJob(await api(projectPath("/workflow"),"POST",workflowOptions));
}));

for (const id of EDITABLE_IDS) $(id).addEventListener("input", () => { if (["center-x","center-y","area-width","area-height"].includes(id)) state.mapView = null; markDirty(id.startsWith("dataset-") || ["center-x","center-y","area-width","area-height","resolution","orthophoto-year"].includes(id)); if (id.startsWith("dataset-")) renderSources(); });
document.querySelectorAll("[data-area]").forEach((button) => button.addEventListener("click", () => {
  state.mapView = null; $("area-width").value = button.dataset.area; $("area-height").value = button.dataset.area; markDirty(); hidePreview();
}));
$("place-form").addEventListener("submit",searchPlaces);
$("search-button").disabled = false;
$("help-toggle").addEventListener("click", () => { $("help-panel").hidden = !$("help-panel").hidden; if (!$("help-panel").hidden) $("help-panel").scrollIntoView({behavior:"smooth",block:"nearest"}); });
$("help-close").addEventListener("click", () => { $("help-panel").hidden = true; $("help-toggle").focus(); });
$("new-project").addEventListener("click",newProject);
$("project-select").addEventListener("change", () => action(() => loadProject($("project-select").value)));
$("save-project").addEventListener("click", () => action(async () => { await saveProject(); toast("Projekt gespeichert."); }));
$("plan-button").addEventListener("click", () => action(async () => {
  const project = await saveProject();
  if (!project.datasets?.length && !payload().datasets.length) throw new Error("Wähle mindestens eine Datenart für die Suche aus.");
  if (project.demo) throw new Error("Dieses Projekt ist eine synthetische Demo. Erstelle für echte Geodaten ein neues Projekt.");
  $("plan-button").textContent = "Daten werden gesucht …";
  try { const plan = await api(projectPath("/plan"),"POST",{}); renderPlan(plan.plan || plan); }
  finally { $("plan-button").textContent = "Verfügbare Daten finden"; }
}));
$("download-button").addEventListener("click", () => action(async () => {
  const assets = selectedAssets();
  if (!assets.length) throw new Error("Wähle mindestens eine Datei aus dem Downloadplan aus.");
  await startJob(await api(projectPath("/download"),"POST",{asset_ids:assets.map((asset) => asset.id)}));
}));
$("save-paths").addEventListener("click", () => action(async () => {
  await saveProject();
  const paths = {};
  for (const [key] of PATH_FIELDS) paths[key] = $(`path-${key}`).value.split(/\r?\n/).map((line) => line.trim().replace(/^"(.*)"$/,"$1")).filter(Boolean);
  const response = await api(projectPath("/paths"),"POST",{paths});
  if (response.project || response.id) state.project = response.project || response;
  await refreshFiles(); toast("Lokale Datenquellen übernommen.");
}));
$("edition").addEventListener("change", () => {
  if ($("edition").value === "java") $("rtx-export").checked = false;
  setControls(); updateSummary();
});
$("retry-local").addEventListener("click", () => $("process-button").click());
$("relief-check").addEventListener("click", () => action(async () => {
  await saveProject();
  const output = $("relief-readout");
  output.textContent = "Lokales Höhenmodell wird gelesen …";
  try {
    const data = await api(projectPath("/relief"), "GET", undefined, 180000);
    output.textContent = data.message;
  } catch (error) {
    output.textContent = messageOf(error);
  }
}));
$("process-button").addEventListener("click", () => action(async () => {
  await saveProject(); hidePreview();
  await startJob(await api(projectPath("/process"),"POST",{}));
}));
$("demo-button").addEventListener("click", () => action(async () => {
  const response = await api("/api/demo","POST",{});
  if (response.project) { state.project = response.project; setForm(state.project); state.savedPayload = JSON.stringify(payload()); state.dirty = false; await refreshProjects(); $("save-status").textContent = "Offline-Demo"; }
  state.plan = null; $("download-plan").hidden = true; hidePreview();
  notice("Offline-Demo: Die Landschaft wird synthetisch erzeugt. Dafür werden keine Geodaten heruntergeladen.");
  await startJob(response.job || response);
}));
$("cancel-button").addEventListener("click", () => action(async () => {
  if (!state.job?.id) return;
  const response = await api(`/api/jobs/${encodeURIComponent(state.job.id)}/cancel`,"POST",{});
  if (response.job || response.id) state.job = response.job || response;
  else state.job.status = "cancelling";
  renderJob(); toast("Abbruch angefordert. Der laufende Schritt wird sicher beendet.");
}));
$("open-output").addEventListener("click", () => action(async () => {
  const id = state.job?.project_id || projectId();
  await api(`/api/projects/${encodeURIComponent(id)}/open-output`,"POST",{});
}));
document.addEventListener("click",(event) => { if (!$("place-form").contains(event.target)) $("place-results").hidden = true; });
document.addEventListener("keydown",(event) => { if (event.key === "Escape") $("place-results").hidden = true; });
if ("IntersectionObserver" in window) {
  const observer = new IntersectionObserver((entries) => {
    const entry = entries.filter((item) => item.isIntersecting).sort((a,b) => b.intersectionRatio - a.intersectionRatio)[0];
    if (!entry) return;
    document.querySelectorAll(".nav-step").forEach((link) => link.classList.toggle("active",link.hash === `#${entry.target.id}`));
  },{rootMargin:"-10% 0px -45% 0px",threshold:[0,.1,.3,.5]});
  ["area","data","world"].forEach((id) => observer.observe($(id)));
}
window.GeoCraftDesktop = {
  api, markDirty, validateForm, payload, newProject, scheduleMap,
  locked: () => state.busy || jobActive(),
  job: () => state.job,
  project: () => state.project,
  setMapTool,
};
initialize();

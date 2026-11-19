/* GeoCraft Studio. No build step, no third-party browser runtime. */
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  project: null, projects: [], plan: null, job: null, busy: false,
  dirty: true, savedPayload: "", pollTimer: null, toastTimer: null,
  previewProject: null, connected: true, polling: false,
};
const ACTIVE_STATES = new Set(["queued", "pending", "running", "starting", "cancelling", "cancel_requested"]);
const SUCCESS_STATES = new Set(["completed", "succeeded", "success", "done"]);
const PATH_FIELDS = [
  ["dem", "Höhenmodell", "GeoTIFF (.tif)"],
  ["buildings", "Gebäude", "FileGDB-Ordner (.gdb), DXF, CityGML oder GeoPackage"],
  ["tlm", "swissTLM3D gesamt", "FileGDB-Ordner (.gdb) oder GeoPackage"],
  ["landcover", "Bodenbedeckung", "GeoPackage oder Shapefile"],
  ["roads", "Straßen", "GeoPackage oder Shapefile"],
  ["railways", "Bahnlinien", "GeoPackage oder Shapefile"],
  ["water", "Gewässer", "GeoPackage oder Shapefile"],
  ["trees", "Bäume", "GeoPackage oder Shapefile"],
  ["structures", "Weitere Bauwerke", "GeoPackage oder Shapefile"],
];
const EDITABLE_IDS = ["project-name", "center-x", "center-y", "area-width", "area-height", "resolution", "vertical-scale", "base-y", "terrain-depth", "dataset-dem", "dataset-buildings", "dataset-tlm"];
const FORM_DEFAULTS = {
  "project-name": "Meine Welt", "center-x": 2630500, "center-y": 1267500,
  "area-width": 512, "area-height": 512, resolution: 2, "vertical-scale": 1,
  "base-y": 48, "terrain-depth": 12,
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
    const isJson = (response.headers.get("content-type") || "").includes("application/json");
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
function setControls() {
  const locked = state.busy || jobActive();
  const exceptions = new Set(["help-toggle", "help-close", "cancel-button"]);
  document.querySelectorAll("button, input, select, textarea").forEach((item) => {
    if (!exceptions.has(item.id)) item.disabled = locked;
  });
  $("cancel-button").disabled = !jobActive() || state.busy || ["cancelling", "cancel_requested"].includes(state.job?.status);
  $("download-button").disabled = locked || !selectedAssets().length;
  $("open-output").disabled = state.busy;
  $("process-button").textContent = locked && jobActive() ? "Auftrag läuft …" : "Welt erzeugen ↗";
  $("demo-button").textContent = state.busy ? "Bitte warten …" : "Demo ausprobieren ↗";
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
function markDirty() {
  state.dirty = true;
  $("save-status").textContent = state.project ? "Ungespeicherte Änderungen" : "Noch nicht gespeichert";
  if (state.plan) { state.plan = null; $("download-plan").hidden = true; }
  if (state.previewProject) hidePreview();
  updateSummary();
}
function validateForm() {
  const fields = EDITABLE_IDS.filter((id) => !id.startsWith("dataset-"));
  for (const id of fields) {
    const field = $(id);
    if (field.type === "number") {
      const value = Number(field.value);
      if (!field.value || !Number.isFinite(value) || (field.min && value < Number(field.min)) || (field.max && value > Number(field.max))) {
        throw new Error(`Bitte prüfe „${field.labels?.[0]?.textContent || id}“: Der Wert liegt außerhalb des erlaubten Bereichs.`);
      }
    } else if (!field.checkValidity()) { field.reportValidity(); throw new Error("Bitte prüfe die markierten Projekteinstellungen."); }
  }
  if (!$("project-name").value.trim()) { $("project-name").focus(); throw new Error("Gib deiner Welt einen Namen."); }
  const dimensions = [number("area-width"), number("area-height"), number("resolution")];
  if (dimensions.some((value) => !Number.isFinite(value) || value <= 0)) throw new Error("Breite, Höhe und Blockgröße müssen größer als null sein.");
  if (Math.ceil(dimensions[0] / dimensions[2]) > 1024 || Math.ceil(dimensions[1] / dimensions[2]) > 1024) throw new Error("Maximal 1 024 × 1 024 Blöcke pro Projekt. Verkleinere den Ausschnitt oder erhöhe die Meter pro Block.");
}
function payload() {
  validateForm();
  const x = number("center-x"), y = number("center-y"), w = number("area-width"), h = number("area-height");
  return {
    name: $("project-name").value.trim(), bbox_lv95: [x - w / 2, y - h / 2, x + w / 2, y + h / 2],
    resolution: number("resolution"), vertical_scale: number("vertical-scale"),
    base_y: number("base-y"), terrain_depth: number("terrain-depth"),
    datasets: ["dem", "buildings", "tlm"].filter((key) => $(`dataset-${key}`).checked),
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
  $("build-detail").textContent = `${areaText} · Minecraft Java`;
  $("grid-warning").hidden = !valid || (Math.ceil(w / r) <= 1024 && Math.ceil(h / r) <= 1024);
  $("bbox-label").textContent = `LV95 · ${formatNumber(number("center-x") - w / 2)} / ${formatNumber(number("center-y") - h / 2)} bis ${formatNumber(number("center-x") + w / 2)} / ${formatNumber(number("center-y") + h / 2)}`;
  $("tlm-hint").hidden = !$("dataset-tlm").checked;
  document.querySelectorAll("[data-area]").forEach((button) => button.classList.toggle("selected", Number(button.dataset.area) === w && w === h));
}
async function refreshProjects() {
  const response = await api("/api/projects");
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
  const result = state.project ? await api(projectPath(), "PATCH", data) : await api("/api/projects", "POST", data);
  state.project = result.project || result;
  rememberProject(state.project.id);
  state.savedPayload = signature;
  state.dirty = false;
  $("save-status").textContent = "Projekt gespeichert";
  await refreshProjects();
  return state.project;
}
function setForm(project) {
  const bbox = project.bbox_lv95 || [2630244, 1267244, 2630756, 1267756];
  const values = {
    "project-name": project.name || "Meine Welt", "center-x": (bbox[0] + bbox[2]) / 2,
    "center-y": (bbox[1] + bbox[3]) / 2, "area-width": bbox[2] - bbox[0], "area-height": bbox[3] - bbox[1],
    resolution: project.resolution ?? 2, "vertical-scale": project.vertical_scale ?? 1,
    "base-y": project.base_y ?? 48, "terrain-depth": project.terrain_depth ?? 12,
  };
  for (const [id, value] of Object.entries(values)) {
    if (id === "resolution" && !Array.from($(id).options).some((option) => Number(option.value) === Number(value))) {
      const option = element("option", "", `${value} m`); option.value = value; $(id).append(option);
    }
    $(id).value = value;
  }
  const datasets = project.datasets || ["dem", "buildings"];
  for (const key of ["dem", "buildings", "tlm"]) $(`dataset-${key}`).checked = datasets.includes(key);
  updateSummary();
  fillPaths(project.paths || {});
  $("fact-source").textContent = project.demo ? "Synthetische Demo" : "swisstopo / lokal";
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
  const jobs = asList(await api("/api/jobs"), "jobs");
  const projectJobs = jobs.filter((job) => job.project_id === id);
  const recent = projectJobs.sort((a,b) => String(b.created_at || b.created || "").localeCompare(String(a.created_at || a.created || "")))[0];
  state.job = recent || null;
  renderJob();
  try { await refreshFiles(); } catch (_) { /* A project can exist before data are attached. */ }
}
function newProject() {
  if (jobActive()) return;
  state.project = null; state.plan = null; state.job = null; state.savedPayload = "";
  rememberProject(null);
  for (const [id, value] of Object.entries(FORM_DEFAULTS)) $(id).value = value;
  $("dataset-dem").checked = true; $("dataset-buildings").checked = true; $("dataset-tlm").checked = false;
  $("project-select").value = ""; $("place-query").value = ""; $("place-results").hidden = true;
  $("download-plan").hidden = true; $("fact-source").textContent = "swisstopo";
  fillPaths({}); hidePreview(); renderJob(); notice(""); markDirty(); setControls();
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
    if (!places.length) list.append(element("li", "empty", "Kein Ort gefunden. Versuche eine genauere Ortsangabe oder nutze LV95-Koordinaten."));
    for (const place of places) {
      const item = element("li");
      const label = String(place.label || place.name || "Ort").replace(/<[^>]*>/g, "");
      const choice = element("button", "", label); choice.type = "button";
      choice.addEventListener("click", () => {
        const x = Number(place.x ?? place.easting), y = Number(place.y ?? place.northing);
        if (!Number.isFinite(x) || !Number.isFinite(y)) { notice("Für diesen Treffer wurden keine LV95-Koordinaten geliefert.", "error"); return; }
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
  if (!assets.length) list.append(element("p", "asset-empty", "Für die gewählten Datenarten wurde in diesem Gebiet kein passender Download gefunden. Passe das Gebiet an oder verwende vorhandene Dateien."));
  assets.forEach((asset, index) => {
    const row = element("label", "asset-item"), input = element("input"); input.type = "checkbox";
    input.value = String(asset.id ?? index); input.dataset.assetIndex = index;
    input.checked = !asset.requires_confirmation && asset.selected !== false;
    input.addEventListener("change", updatePlanSummary);
    const body = element("span", "asset-body");
    body.append(element("span", "asset-title", asset.title || asset.filename || asset.id || "Geodatendatei"));
    const info = element("span", "asset-info");
    info.append(element("span", "", `${asset.dataset || "Daten"} · ${asset.format || "Datei"}`));
    info.append(element("span", "", formatBytes(sizeOf(asset))));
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
  const unknown = chosen.filter((asset) => sizeOf(asset) === null).length;
  $("plan-size").textContent = !chosen.length ? "Keine Datei ausgewählt" : `${chosen.length} ausgewählt · ${known ? formatBytes(known) : ""}${known && unknown ? " + " : ""}${unknown ? `${unknown} mit unbekannter Größe` : ""}`;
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
  const count = new Set(Object.values(paths).flat().filter(Boolean)).size;
  $("data-state-text").textContent = count ? `${count} lokale ${count === 1 ? "Datenquelle" : "Datenquellen"} zugeordnet.` : "Noch keine lokalen Daten zugeordnet.";
  $("data-state").querySelector(".status-dot").classList.toggle("muted", !count);
}
async function refreshFiles() {
  if (!projectId()) return;
  const response = await api(projectPath("/files"));
  const paths = response.paths || response.project?.paths || {};
  state.project.paths = paths; fillPaths(paths);
}
function hidePreview() {
  $("result-preview").hidden = true;
  document.querySelector(".landscape-art").hidden = false;
  $("preview-caption").textContent = "Schematische Illustration · keine Kartendaten";
  $("preview-mode").textContent = state.project?.demo ? "DEMO" : "PLANUNG";
  state.previewProject = null;
}
function showPreview(id, job) {
  const key = `${id}:${job?.id || ""}`;
  if (state.previewProject === key) return;
  state.previewProject = key;
  const img = $("result-preview");
  img.onload = () => {
    if (state.previewProject !== key) return;
    img.hidden = false; document.querySelector(".landscape-art").hidden = true;
    $("preview-caption").textContent = state.project?.demo ? "Generiertes Ergebnis · synthetische Demo" : "Generiertes Ergebnis · Draufsicht";
    $("preview-mode").textContent = state.project?.demo ? "DEMO" : "ERGEBNIS";
  };
  img.onerror = () => { img.hidden = true; document.querySelector(".landscape-art").hidden = false; };
  img.src = `/api/projects/${encodeURIComponent(id)}/preview?v=${encodeURIComponent(job?.id || Date.now())}`;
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
  const kinds = {download:"Geodaten herunterladen",process:"Minecraft-Welt erzeugen",run:"Download und Verarbeitung",demo:"Offline-Demo"};
  $("job-kind").textContent = kinds[job.kind] || job.kind || "Verarbeitung";
  $("cancel-button").hidden = !active;
  const error = job.error ? messageOf(job.error) : "";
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
  const hasWorld = !!(result.world_zip || result.world_dir || result.world || result.artifacts?.some?.((a) => String(a.path || "").endsWith(".zip")));
  if (success && hasWorld && job.project_id) {
    $("job-result").hidden = false;
    $("download-world").href = `/api/projects/${encodeURIComponent(job.project_id)}/download-world`;
    $("result-description").textContent = state.project?.demo ? "Deine synthetische Demo ist fertig. Du kannst die Welt jetzt in Minecraft Java öffnen." : "Deine Geodaten sind jetzt eine Minecraft-Welt. Lade die ZIP herunter und entdecke deinen Ausschnitt.";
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
  try {
    const status = await api("/api/status", "GET", undefined, 20000);
    setConnection(true); $("version-label").textContent = `Version ${status.version || "1.0"}`;
    $("version-label").title = status.data_dir ? `Datenverzeichnis: ${status.data_dir}` : "";
    await refreshProjects();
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

for (const id of EDITABLE_IDS) $(id).addEventListener("input", markDirty);
document.querySelectorAll("[data-area]").forEach((button) => button.addEventListener("click", () => {
  $("area-width").value = button.dataset.area; $("area-height").value = button.dataset.area; markDirty(); hidePreview();
}));
$("place-form").addEventListener("submit",searchPlaces);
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
initialize();

/* Two friendly views over the existing, single project form. */
"use strict";
(() => {
  const byId = id => document.getElementById(id);
  const app = window.GeoCraftDesktop;
  if (!app) return;
  const read = (key, fallback = null) => { try { return localStorage.getItem(key) || fallback; } catch (_) { return fallback; } };
  const write = (key, value) => { try { localStorage.setItem(key, value); } catch (_) { /* Private browsing still works. */ } };
  let mode = read("geocraft.ui.mode", "basic") === "advanced" ? "advanced" : "basic";
  let current = "area", lastJob = null;
  const steps = [
    {id:"area", title:"Ort finden", icon:"📍"},
    {id:"data", title:"Daten packen", icon:"🎒", advanced:true},
    {id:"wizard-world", title:"Welt verzaubern", icon:"🌳"},
    {id:"wizard-play", title:"Spielspaß", icon:"🐑"},
    {id:"wizard-review", title:"Losbauen", icon:"🚀"},
  ];
  const visibleSteps = () => steps.filter(step => !step.advanced || mode === "advanced");

  // Retain original elements and listeners instead of maintaining another project.
  const oldWorld = byId("world"), worldHost = byId("expert-world-controls"), playHost = byId("expert-play-controls");
  for (const id of ["game-mode", "creature-mode"]) {
    const row = byId(id).closest(".field-grid");
    const hint = row.nextElementSibling;
    playHost.append(row);
    if (hint?.classList.contains("field-hint")) playHost.append(hint);
  }
  playHost.append(document.querySelector('label[for="edition"]'), byId("edition"), byId("rtx-export").closest("label"));
  const actions = byId("wizard-build-actions");
  const summary = oldWorld.querySelector(".build-summary"); summary.classList.add("advanced-only");
  actions.append(summary, byId("grid-warning"), oldWorld.querySelector(".workflow-action"), byId("process-button"));
  byId("process-button").classList.add("advanced-only");
  const nameLabel = document.querySelector('label[for="project-name"]');
  nameLabel.textContent = "Wie heißt deine neue Welt?";
  byId("wizard-name-field").append(nameLabel, byId("project-name"));
  const accuracy = document.createElement("details"); accuracy.className = "expert-group";
  const accuracyTitle = document.createElement("summary"); accuracyTitle.textContent = "🎨 Farben, Blockgröße und Höhen"; accuracy.append(accuracyTitle);
  const accuracyBody = document.createElement("div"); accuracyBody.className = "expert-group-body"; accuracy.append(accuracyBody);
  for (const node of [...oldWorld.children]) {
    if (node.classList.contains("section-heading")) continue;
    if (node.classList.contains("generator-studio")) worldHost.append(node);
    else accuracyBody.append(node);
  }
  worldHost.prepend(accuracy);
  oldWorld.hidden = true;
  worldHost.querySelectorAll(".domain-options").forEach(node => { node.open = false; });
  const mapPanel = document.querySelector(".map-panel");
  byId("area").append(mapPanel);
  const areaNote = document.createElement("div"); areaNote.id = "area-simple-summary"; areaNote.className = "basic-only area-simple-summary";
  areaNote.innerHTML = '<span aria-hidden="true">🧩</span><div><strong id="simple-size"></strong><small id="simple-blocks"></small></div>';
  byId("place-form").after(areaNote);
  const context = document.querySelector(".context-column");
  context.querySelector(".source-note").classList.add("advanced-only");
  const progressCopy = document.createElement("p"); progressCopy.id = "friendly-job-message"; progressCopy.className = "basic-only friendly-job-message";
  byId("job-active").prepend(progressCopy);
  // Keep the original diagnostics intact, with a simple explanation in Basic.
  for (const [id, target, tone, message] of [
    ["basic-job-error", "job-error", "error", "Deine Welt konnte noch nicht fertig gebaut werden. Du kannst es erneut versuchen. Im Geo-Meister-Modus findest du die genaue Meldung."],
    ["basic-result-warnings", "result-warnings", "warning", "Deine Welt ist bereit. Einige Details können anders aussehen als geplant. Im Geo-Meister-Modus findest du die Hinweise dazu."],
  ]) {
    const original = byId(target); original.classList.add("advanced-only"); original.tabIndex = -1;
    const notice = document.createElement("div"); notice.id = id; notice.className = `basic-only basic-job-notice notice ${tone}`; notice.hidden = true;
    notice.setAttribute("role", "status");
    const copy = document.createElement("p"); copy.textContent = message;
    const details = document.createElement("button"); details.type = "button"; details.className = "text-button"; details.dataset.wizardIndependent = "";
    details.textContent = "Im Geo-Meister-Modus ansehen";
    details.onclick = () => {
      setMode("advanced"); go("wizard-review", false);
      original.focus({preventScroll:true}); original.scrollIntoView({block:"center", behavior:"auto"});
    };
    notice.append(copy, details); original.after(notice);
  }
  byId("job-title").textContent = "Hier entsteht dein Abenteuer";
  byId("job-empty").querySelector("strong").textContent = "Die Baumeister sind bereit";
  byId("job-empty").querySelector("p").textContent = "Mit einem Klick auf Losbauen wird dein Ort zur Spielwelt.";
  const originalHelpClose = byId("help-close");
  byId("help-panel").innerHTML = '<div class="section-heading"><h2>Dein Weg zum Block-Abenteuer</h2></div><p>📍 Such einen Ort und klicke auf die Karte. 🌳 Gestalte deine Welt mit den Reglern. 🐑 Wähle Tiere und Minecraft-Ausgabe. 🚀 Gib deiner Welt einen Namen und klicke auf Losbauen.</p><p>Du kannst jederzeit zurückgehen. Als Geo-Meister findest du zusätzlich Datenquellen, genaue Maße und alle Baueinstellungen. Deine Auswahl bleibt beim Wechsel erhalten.</p>';
  byId("help-panel").querySelector(".section-heading").append(originalHelpClose);
  // The original close button keeps its listener when moved into the new help copy.
  const help = document.createElement("button"); help.type = "button"; help.className = "text-button"; help.textContent = "So geht’s";
  help.dataset.wizardIndependent = ""; help.onclick = () => { byId("help-panel").hidden = !byId("help-panel").hidden; };
  document.querySelector(".topbar-actions").prepend(help);

  function paintNavigation() {
    const nav = byId("wizard-steps"); nav.replaceChildren();
    const list = visibleSteps(), index = list.findIndex(step => step.id === current);
    for (const [i, step] of list.entries()) {
      const button = document.createElement("button"); button.type = "button"; button.dataset.step = step.id; button.dataset.wizardIndependent = "";
      button.className = "wizard-step" + (i < index ? " visited" : "");
      const number = document.createElement("span"); number.className = "wizard-step-number"; number.textContent = i < index ? "✓" : String(i + 1);
      const title = document.createElement("span"); title.textContent = step.title;
      button.append(number, title);
      if (step.id === current) button.setAttribute("aria-current", "step");
      button.addEventListener("click", () => {
        if (i > index && !validateStep()) return;
        go(step.id);
      });
      nav.append(button);
    }
    byId("wizard-position").textContent = `Schritt ${index + 1} von ${list.length}`;
    byId("wizard-back").disabled = index === 0;
    byId("wizard-next").hidden = index === list.length - 1;
    byId("wizard-next").textContent = index === list.length - 2 ? "Zum letzten Blick →" : "Weiter geht’s →";
  }
  function go(id, focus = true) {
    if (!visibleSteps().some(step => step.id === id)) id = "area";
    current = id;
    for (const step of steps) byId(step.id).hidden = step.id !== id;
    context.hidden = id !== "wizard-review";
    document.body.dataset.step = id;
    paintNavigation(); sync();
    if (id === "area") app.scheduleMap();
    const heading = byId(id).querySelector("h2");
    heading.tabIndex = -1;
    if (focus) { heading.focus({preventScroll:true}); byId("wizard-steps").scrollIntoView({block:"start", behavior:"auto"}); }
    byId("wizard-live").textContent = `${byId("wizard-position").textContent}: ${heading.textContent}`;
  }
  function setMode(next) {
    mode = next === "advanced" ? "advanced" : "basic";
    document.body.dataset.mode = mode; write("geocraft.ui.mode", mode);
    document.querySelectorAll("[data-wizard-mode]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.wizardMode === mode)));
    if (mode === "basic") app.setMapTool("pan");
    byId("map-title").textContent = mode === "basic" ? "Hier wird deine Welt gebaut" : "Karte und Datenebenen";
    byId("map-canvas").setAttribute("aria-label", mode === "basic" ? "Karte. Klicken setzt den Weltmittelpunkt. Ziehen verschiebt die Karte. Pfeiltasten zum Verschieben, Enter wählt die Kartenmitte." : "Karte. Werkzeuge wählen, ziehen zum Navigieren oder Zeichnen. Pfeiltasten zum Verschieben.");
    go(current, false);
  }
  function validateStep() {
    const fields = current === "area" ? ["center-x","center-y","area-width","area-height","resolution"] : [];
    for (const id of fields) {
      const field = byId(id);
      if (!field.checkValidity() || !Number.isFinite(Number(field.value)) || field.value === "") {
        revealField(field); field.reportValidity(); return false;
      }
    }
    return true;
  }
  function revealField(field) {
    if (!field || !document.contains(field)) return;
    if (field.id !== "project-name" && mode === "basic") setMode("advanced");
    const panel = field.closest(".step-panel");
    if (panel) go(panel.id);
    for (let parent = field.parentElement; parent; parent = parent.parentElement) if (parent.tagName === "DETAILS") parent.open = true;
    field.focus();
  }
  function commitValue(id, value) {
    if (app.locked()) return;
    const field = byId(id); field.value = String(value);
    field.dispatchEvent(new Event("input", {bubbles:true}));
    field.dispatchEvent(new Event("change", {bubbles:true}));
    sync();
  }
  function mood(value, target) {
    if (target === "building-detail" || target === "bridge-detail") return ["Schlicht", "Ein bisschen", "Gemütlich", "Zauberhaft", "Ganz viel!"][Math.round(value)] || String(value);
    if (target === "creature-density") return value === 0 ? "Ganz still" : value <= 1 ? "Ein paar" : value <= 3 ? "Gute Gesellschaft" : value <= 6 ? "Viel Gewusel" : "Tierisch viel";
    return value === 0 ? "Aus" : value < 1 ? "Ein bisschen" : value === 1 ? "Genau richtig" : value <= 2 ? "Ein wenig mehr" : value <= 4 ? "Richtig viel" : "Zauberstufe!";
  }
  function sync() {
    const val = id => byId(id).value;
    document.querySelectorAll("[data-basic-target]").forEach(slider => {
      const field = byId(slider.dataset.basicTarget), value = Number(field.value);
      slider.value = field.value;
      // Keep arbitrary Advanced values intact, even beyond this simple slider.
      const label = mood(value, slider.dataset.basicTarget);
      byId(slider.id + "-value").textContent = value > Number(slider.max) || value < Number(slider.min) ? "Geo-Meister-Mischung" : label;
      slider.setAttribute("aria-valuetext", label);
      const fill = Math.max(0, Math.min(100, (Number(slider.value) - Number(slider.min)) / (Number(slider.max) - Number(slider.min)) * 100));
      slider.style.setProperty("--range-fill", fill + "%");
    });
    for (const [attr, target] of [["game","game-mode"],["creature","creature-mode"],["edition","edition"]]) {
      document.querySelectorAll(`[data-basic-${attr}]`).forEach(button => button.setAttribute("aria-pressed", String(button.dataset["basic" + attr[0].toUpperCase() + attr.slice(1)] === val(target))));
    }
    const size = `${val("area-width")} × ${val("area-height")} m`;
    byId("simple-size").textContent = `Dein Quadrat: ${size}`;
    if (val("area-width") !== val("area-height")) byId("simple-size").textContent = `Dein Ausschnitt: ${size}`;
    byId("simple-blocks").textContent = `${val("resolution")} m pro Block · einfach Punkt auswählen`;
    byId("review-size").textContent = `${size} · ${val("resolution")} m pro Block`;
    byId("review-place").textContent = byId("place-query").value || "Dein Punkt auf der Karte";
    const creatures = {default:"Minecraft entscheidet", peaceful:"Friedliche Tiere", mixed:"Tiere und Gegner", hostile:"Gefährliche Geschöpfe"};
    const game = val("game-mode") === "creative" ? "Kreativ bauen" : "Überleben";
    byId("review-play").textContent = `${game} · ${creatures[val("creature-mode")]}`;
    byId("review-edition").textContent = {both:"Bedrock / Education + Java", bedrock:"Bedrock / Education", java:"Java"}[val("edition")];
    byId("basic-play-note").textContent = val("creature-mode") === "default" ? "Deine gespeicherte Welt verwendet die Minecraft-Standardtiere. Wähle eine Karte, wenn du das ändern möchtest." : val("creature-mode") === "hostile" ? "Geo-Meister-Auswahl: In dieser Welt warten gefährliche Geschöpfe." : val("creature-mode") === "mixed" ? "Hier warten auch Gegner. Wenn du lieber gemütlich baust, wähle „Tierisch lieb“." : "Deine zusätzlichen Nachbarn sind friedliche Tiere. Die Auswahl bleibt in beiden Modi erhalten.";
    byId("basic-detail-note").textContent = val("detail-mode") !== "adventure" ? "Deine Geo-Meister-Einstellung bleibt erhalten. Bewegst du einen Zauberregler, schalten wir die passenden Weltverzierungen dazu." : "Die Regler schmücken deinen Ort aus. Ein See bleibt dort, wo in echt ein See liegt.";
    byId("review-settings").textContent = val("detail-mode") === "classic" ? "Diese Welt verwendet deine klassische Geo-Meister-Mischung." : "Alles passt? Du kannst jederzeit zurückgehen und weiterzaubern.";
    syncControls();
  }
  function syncControls() {
    const locked = app.locked();
    document.querySelectorAll("[data-basic-target], [data-basic-game], [data-basic-creature], [data-basic-edition]").forEach(control => { control.disabled = locked; });
    byId("workflow-button").textContent = locked ? "Deine Welt entsteht …" : "✨ Losbauen!";
    const job = app.job();
    if (job && job.id !== lastJob && ["queued","running","starting","pending"].includes(job.status)) { lastJob = job.id; go("wizard-review", false); }
    const progress = Number(job?.progress || 0);
    byId("friendly-job-message").textContent = ["failed","error"].includes(job?.status) ? "Hoppla, unsere Baumeister brauchen einen neuen Anlauf." : ["completed","succeeded","done","success"].includes(job?.status) ? "Juhu! Deine Welt ist bereit zum Einziehen." : progress < 25 ? "Wir packen alles für deinen Lieblingsort zusammen …" : progress < 65 ? "Berge, Bäume und Häuser finden ihren Platz …" : "Noch die letzten Blöcke einpacken. Fast geschafft!";
    byId("basic-job-error").hidden = !job || byId("job-error").hidden;
    byId("basic-result-warnings").hidden = byId("job-result").hidden || byId("result-warnings").childElementCount === 0;
    byId("wizard-back").disabled = visibleSteps()[0].id === current;
  }
  document.querySelectorAll("[data-wizard-mode]").forEach(button => button.onclick = () => setMode(button.dataset.wizardMode));
  byId("wizard-next").onclick = () => { if (validateStep()) { const list = visibleSteps(), index = list.findIndex(step => step.id === current); if (list[index + 1]) go(list[index + 1].id); } };
  byId("wizard-back").onclick = () => { const list = visibleSteps(), index = list.findIndex(step => step.id === current); if (list[index - 1]) go(list[index - 1].id); };
  document.querySelectorAll("[data-basic-target]").forEach(slider => slider.addEventListener("input", () => {
    if (app.locked()) return;
    if (slider.dataset.basicTarget !== "creature-density") {
      byId("detail-mode").value = "adventure";
      if (slider.dataset.basicTarget === "building-detail") byId("facade-details").checked = true;
    } else if (byId("creature-mode").value === "default") byId("creature-mode").value = "peaceful";
    commitValue(slider.dataset.basicTarget, slider.value);
  }));
  for (const [attr, target] of [["game","game-mode"],["creature","creature-mode"],["edition","edition"]]) {
    document.querySelectorAll(`[data-basic-${attr}]`).forEach(button => button.onclick = () => commitValue(target, button.dataset["basic" + attr[0].toUpperCase() + attr.slice(1)]));
  }
  byId("map-canvas").addEventListener("keydown", event => {
    if (mode !== "basic" || event.target !== byId("map-canvas") || event.key !== "Enter" || app.locked()) return;
    event.preventDefault();
    // The existing fit control and map keyboard navigation retain accessible point selection.
    const image = byId("map-image"), url = new URL(image.src || location.href, location.href), bbox = url.searchParams.get("bbox")?.split(",").map(Number);
    if (!bbox || bbox.length !== 4 || !bbox.every(Number.isFinite)) return;
    commitValue("center-x", Math.round((bbox[0] + bbox[2]) / 2)); commitValue("center-y", Math.round((bbox[1] + bbox[3]) / 2));
  });
  window.GeoCraftWizard = {sync, syncControls, go, revealField, mode:() => mode};

  // A separate, durable service prepares SwissTLM without locking the world form.
  let tlm = {status:"checking", available:false}, pollTimer, countdownTimer, remaining = 10, deciding = false, startPending = false;
  let choice = read("geocraft.tlm.choice"), previousFocus;
  const dialog = byId("tlm-dialog");
  function closePrompt() {
    clearInterval(countdownTimer); countdownTimer = null;
    const wasOpen = dialog.open;
    if (wasOpen) dialog.close();
    if (wasOpen && previousFocus?.isConnected) previousFocus.focus({preventScroll:true});
    previousFocus = null;
  }
  function paintTlm() {
    const active = ["queued","downloading","cancelling"].includes(tlm.status), ready = tlm.available;
    byId("tlm-banner").dataset.status = ready ? "ready" : tlm.status;
    byId("tlm-message").textContent = ready ? "Der Landschafts-Rucksack ist schon gepackt" : active ? "Wir packen deinen Landschafts-Rucksack" : tlm.status === "checking" ? "Wir schauen kurz in den Landschafts-Rucksack …" : tlm.status === "unavailable" ? "Der Paketcheck braucht noch einen Moment" : tlm.status === "failed" ? "Das Landschaftspaket hat eine Pause eingelegt" : choice === "skip" ? "Du baust mit den vorhandenen Landschaftsdetails" : choice === "later" ? "Dein Landschaftspaket wartet auf später" : "Ein paar Landschaftsschätze fehlen noch";
    byId("tlm-detail").textContent = ready ? "Vorhandene Daten werden automatisch wiederverwendet." : active ? tlm.status === "cancelling" ? "Wir pausieren den Download. Bereits geladene Teile bleiben erhalten." : `Du kannst schon weiterzaubern. ${Math.round(Number(tlm.progress) || 0)} %` : tlm.status === "unavailable" ? "Du kannst weitergestalten und den Check erneut versuchen." : "Ohne Paket werden einige Details einfacher. Du kannst es jederzeit dazuholen.";
    byId("tlm-progress").hidden = !active; byId("tlm-progress").value = Number(tlm.progress) || 0;
    byId("tlm-action").hidden = ready || active || tlm.status === "checking";
    byId("tlm-action").textContent = tlm.status === "unavailable" ? "Erneut prüfen" : ["failed","interrupted"].includes(tlm.status) ? "Fortsetzen" : "Paket laden";
    byId("tlm-action").disabled = startPending;
    byId("tlm-cancel").hidden = !active; byId("tlm-cancel").disabled = tlm.status === "cancelling";
    byId("review-tlm").textContent = ready ? "🎒 Landschaftspaket bereit. Alle verfügbaren Details dürfen mit." : active ? "🎒 Das Landschaftspaket lädt noch. Beim Losbauen verwenden wir die bereits fertigen Daten. Du kannst auch warten, bis der Rucksack gepackt ist." : "🎒 Du kannst mit den vorhandenen Daten losbauen. Manche Landschaftsdetails werden einfacher.";
  }
  async function checkTlm(initial = false) {
    clearTimeout(pollTimer);
    try {
      tlm = await app.api("/api/tlm/status", "GET", undefined, 15000);
      if (tlm.available || ["queued","downloading","cancelling"].includes(tlm.status)) closePrompt();
      paintTlm();
      if (initial && !choice && tlm.status === "missing" && tlm.can_download !== false) openPrompt();
      if (["queued","downloading","cancelling"].includes(tlm.status)) pollTimer = setTimeout(() => checkTlm(), 1500);
    } catch (_) { tlm = {status:"unavailable", available:false}; closePrompt(); paintTlm(); }
  }
  function openPrompt() {
    if (dialog.open || deciding) return;
    previousFocus = document.activeElement; remaining = 10;
    dialog.showModal();
    countdownTimer = setInterval(() => {
      if (document.hidden) return;
      remaining -= 1;
      byId("tlm-countdown").textContent = `Startet automatisch in ${remaining} ${remaining === 1 ? "Sekunde" : "Sekunden"}`;
      if (remaining <= 0) decide("download");
    }, 1000);
  }
  async function startDownload() {
    if (startPending || tlm.available || ["queued","downloading","cancelling"].includes(tlm.status)) return;
    startPending = true; tlm = {...tlm, status:"queued"}; paintTlm();
    try { tlm = await app.api("/api/tlm/download", "POST", {}, 20000); }
    catch (_) { tlm = {status:"failed", available:false}; }
    finally { startPending = false; paintTlm(); if (["queued","downloading","cancelling"].includes(tlm.status)) pollTimer = setTimeout(() => checkTlm(), 1500); }
  }
  function decide(value) {
    if (deciding) return;
    deciding = true; choice = value; write("geocraft.tlm.choice", value); closePrompt(); paintTlm();
    if (value === "download") startDownload();
  }
  byId("tlm-download-now").onclick = () => decide("download");
  byId("tlm-later").onclick = () => decide("later");
  byId("tlm-skip").onclick = () => decide("skip");
  byId("tlm-pause").onclick = () => { clearInterval(countdownTimer); countdownTimer = null; byId("tlm-countdown").textContent = "Nimm dir Zeit. Du entscheidest, wann es losgeht."; byId("tlm-pause").hidden = true; };
  dialog.addEventListener("cancel", event => { event.preventDefault(); decide("later"); });
  dialog.addEventListener("close", () => { clearInterval(countdownTimer); countdownTimer = null; });
  byId("tlm-action").onclick = () => { if (tlm.status === "unavailable") checkTlm(); else { choice = "download"; write("geocraft.tlm.choice", choice); startDownload(); } };
  byId("tlm-cancel").onclick = async () => {
    byId("tlm-cancel").disabled = true;
    try { tlm = await app.api("/api/tlm/cancel", "POST", {}); paintTlm(); pollTimer = setTimeout(() => checkTlm(), 1000); }
    catch (_) { checkTlm(); }
  };
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !dialog.open) checkTlm(); });
  window.addEventListener("beforeunload", () => { clearInterval(countdownTimer); clearTimeout(pollTimer); });
  setMode(mode); paintTlm(); checkTlm(true);
})();

/* A classic worker can use both Pyodide and synchronous GDAL read callbacks. */
importScripts("./runtime-config.js");
const inputKinds = new Set("dem orthophoto surface bathymetry vegetation forest_mix habitat buildings tlm landcover roads railways water trees structures".split(" "));

// Validate names before loading WebAssembly. WORKERFS preserves these paths.
function prepareInputs(files) {
  if (!files || typeof files !== "object" || Array.isArray(files)) throw Error("Ungültige Geodateien");
  return Object.entries(files).map(([kind, items]) => {
    if (!inputKinds.has(kind) || !Array.isArray(items)) throw Error("Ungültige Datenkategorie");
    const unique = new Set();
    const blobs = items.map(file => {
      if (!(file instanceof Blob)) throw Error("Ungültige Geodatei");
      const name = file.webkitRelativePath || file.name;
      if (typeof name !== "string" || /[\\\u0000]/.test(name) ||
          name.split("/").some(part => !part || part === "." || part === "..") || unique.has(name)) {
        throw Error("Doppelter oder ungültiger Dateiname: " + name);
      }
      if (/\.(dxf|dwg)$/i.test(name)) throw Error("DXF/DWG bitte im Desktop verarbeiten oder als GeoPackage / CityGML bereitstellen.");
      unique.add(name);
      return {name, data: file};
    });
    for (const name of unique) {
      const parts = name.split("/");
      while (parts.length > 1) {
        parts.pop();
        if (unique.has(parts.join("/"))) throw Error("Datei und Ordner haben denselben Namen: " + name);
      }
    }
    return {kind, blobs};
  });
}

let started = false;
self.onmessage = async ({data}) => {
  if (started) return;
  started = true;
  const log = message => postMessage({type: "log", message: String(message)});
  try {
    const inputs = prepareInputs(data.files);
    const indexURL = new URL(GEOCRAFT_RUNTIME.cdn, self.location.href).href;
    log("Lade GIS-Laufzeit und Minecraft-Exporter auf dieses Gerät …");
    importScripts(indexURL + "pyodide.js");
    const py = await loadPyodide({indexURL, stdout: log, stderr: log});
    // Rasterio and Fiona bundle the same GDAL dependencies. Initializing Fiona
    // first corrupts GDAL's WASM function pointers in Pyodide 0.29.3. Load and
    // import Rasterio before the remaining packages; the real browser CI export
    // exercises both raster reads and FileGDB geometry in this order.
    await py.loadPackage("rasterio", {messageCallback: log, errorCallback: log});
    py.runPython("import rasterio");
    await py.loadPackage(GEOCRAFT_RUNTIME.packages, {messageCallback: log, errorCallback: log});
    for (const wheel of GEOCRAFT_RUNTIME.wheels || []) {
      if (!self.crypto?.subtle) throw Error("HTTPS ist für die Prüfung der GIS-Zusatzpakete erforderlich.");
      const response = await fetch(new URL(wheel.file, location.href));
      if (!response.ok) throw Error("GIS-Zusatzpaket konnte nicht geladen werden: " + wheel.file + " (HTTP " + response.status + ")");
      const bytes = await response.arrayBuffer();
      const digest = await self.crypto.subtle.digest("SHA-256", bytes);
      const checksum = Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, "0")).join("");
      if (checksum !== String(wheel.sha256).toLowerCase()) throw Error("Prüfsumme des GIS-Zusatzpakets stimmt nicht: " + wheel.file);
      py.unpackArchive(bytes, "zip", {extractDir: "/engine"});
    }
    const engine = await fetch(new URL("./geocraft.zip", location.href));
    if (!engine.ok) throw Error("geocraft.zip konnte nicht geladen werden.");
    py.unpackArchive(await engine.arrayBuffer(), "zip", {extractDir: "/engine"});
    const fs = py.FS;
    const paths = {};
    fs.mkdir("/inputs");
    for (const {kind, blobs} of inputs) {
      const mount = "/inputs/" + kind;
      fs.mkdir(mount);
      fs.mount(fs.filesystems.WORKERFS, {blobs}, mount);
      const assigned = new Set();
      for (const {name} of blobs) {
        const gdb = name.match(/^(.*?\.gdb)(?:\/|$)/i);
        if (gdb || !/\.(prj|aux\.xml|ovr|msk|tfw|shx|dbf|cpg|shp\.xml)$/i.test(name)) {
          assigned.add(mount + "/" + (gdb ? gdb[1] : name));
        }
      }
      paths[kind] = [...assigned];
    }
    py.globals.set("payload_json", JSON.stringify({project: data.project, source: data.source, paths}));
    py.globals.set("progress", (value, message) => postMessage({type:"progress", value, message}));
    const outputs = JSON.parse(py.runPython("import sys\nsys.path.insert(0, '/engine')\nfrom geocraft.browser_run import run\nrun(payload_json, progress)"));
    for (const path of outputs) {
      const bytes = fs.readFile(path);
      postMessage({type:"file", name:path.split("/").pop(), bytes:bytes.buffer}, [bytes.buffer]);
      fs.unlink(path);
    }
    postMessage({type:"done"});
  } catch (error) {
    postMessage({type:"error", message:String(error.stack || error)});
  }
};

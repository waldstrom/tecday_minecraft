# GeoCraft Browser Studio

Static browser application intended for FTP deployment on simple HTTPS shared hosting (including Cyon). No Python server, PHP scripts, database, Node runtime or hosted compute are needed for the browser workflow.

## Installation

Upload **all files from this `dist/` directory**, preserving relative filenames, into a web-accessible directory on your hosting account. Open the resulting HTTPS URL in Firefox or Chromium. Keep the files together because `index.html` imports `app.js`, which starts `worker.js`; both import `core.js` and `formats.js`. The `dist/package.json` is only for local Node smoke tests and need not be served.

Static file MIME types must be `text/javascript` for `.js` and `text/css` for `.css`; avoid browsers' `file://` restrictions by using HTTPS or a local static server. A local test server is `python -m http.server 8000 --directory dist`.

## Status and scope

- **Implemented:** pure JavaScript deterministic synthetic landscapes, 16 × 16 chunk processing, 16–1024 blocks per side, mountains/rivers/islands/plains, adjustable vegetation, underwater vegetation, caves/ores, buildings/interiors, bridges, world seed, full-depth optional -64 coverage, five intensity controls, Java entity preplacement up to 64 per chunk (also subject to a global cap), local progress log, separate Java ZIP and Bedrock MCWORLD downloads, and static FTP deployment.
- **Java:** native 1.20.4 Anvil regions, entity regions, `level.dat`, and ZIP.
- **Bedrock:** native 1.20.50 subchunks, LevelDB manifest/WAL, `level.dat`, and MCWORLD ZIP. Survival enables Minecraft's normal creature spawning. **Preplaced entities are not yet written to the Bedrock actor database.**
- **Not implemented in this browser app:** reading Swiss GIS geodata, raster/API download tiling, official map selection, coordinate georeferencing, Python desktop pipeline integration, full parity with desktop Swiss terrain, automatic browser import to Minecraft, RTX resources, server-side processing.
- **Not verified:** importing the exported worlds in a running Minecraft Bedrock/Education or Java client. Automated tests check structures and binary invariants, but cannot substitute for game import.
- **Scale:** 1024 × 1024 blocks means 4096 chunks (roughly 1.05 km² at 1 m/block). This is an accepted maximum, **not a proven end-to-end 1024² performance benchmark**. Extremely dense forests, full-depth cave generation, and many entities can take considerable time and exceed a browser's device-memory budget.

## Tests

From the repository root with Node 22+:

```bash
node tests/browser_worldgen.mjs
node --check dist/core.js
node --check dist/formats.js
node --check dist/worker.js
node --check dist/app.js
```

The app uses only built-in browser APIs (Canvas, Web Workers, CompressionStream, Blob, URL). Browser support for `CompressionStream("deflate")` is essential for Anvil region compression.

## Engine structure

`core.js` generates deterministic voxel chunks and creature placement. Both edition writers in `formats.js` consume the same chunk. `worker.js` processes chunks, prepares the ZIP artifacts, and streams progress to `app.js`. The worker never sends a server request. The current implementation is deliberately separate from the Python geospatial backend to avoid silently making a static shared-hosting application dependent on a Python service.

The FHNW logo is loaded from the institution's public website and is the only external image in this static app. Its availability depends on the asset URL.

No automatic push to `main` or auto-merge is configured.

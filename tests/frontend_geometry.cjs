/* Browser-free regression checks for the WebGIS coordinate and format boundary.
 * Run: node tests/frontend_geometry.cjs
 * This deliberately does not claim layout, pointer-event, or real-browser QA.
 */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class Element {
  constructor(id = "") {
    Object.assign(this, {id, value:"", hidden:false, checked:false, style:{}, dataset:{},
      children:[], attributes:{}, type:"text", min:"", max:"", options:[], labels:[]});
    this.classList = {add(){}, remove(){}, toggle(){}};
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  addEventListener() {}
  checkValidity() { return true; }
  reportValidity() {}
  scrollIntoView() {}
  focus() {}
  querySelector() { return new Element(); }
  getBoundingClientRect() { return {left:0, top:0, width:768, height:768}; }
  setPointerCapture() {}
  hasPointerCapture() { return false; }
  releasePointerCapture() {}
  closest() { return null; }
}

const nodes = new Map();
function get(id) {
  if (!nodes.has(id)) nodes.set(id, new Element(id));
  return nodes.get(id);
}
for (const [id,value] of Object.entries({
  "center-x":2630500, "center-y":1267500, "area-width":512, "area-height":512,
  resolution:2, "vertical-scale":1, "base-y":48, "terrain-depth":12,
  "project-name":"Geometry QA", "color-mode":"orthophoto", "material-palette":"balanced", "orthophoto-year":"",
})) get(id).value = String(value);

const document = {
  getElementById:get, querySelectorAll:()=>[], querySelector:()=>new Element(),
  createElement:()=>new Element(), createElementNS:()=>new Element(),
  createTextNode:(text)=>({textContent:text}), addEventListener(){},
};
const geojson = {type:"FeatureCollection", features:[]};
const context = {
  document, window:{setTimeout:()=>1}, Intl, URL, console, AbortController,
  setTimeout:()=>1, clearTimeout(){}, Image:class extends Element {},
  localStorage:{setItem(){}, removeItem(){}, getItem(){return null;}},
  fetch:async()=>({ok:true, headers:{get:()=>"application/geo+json"}, json:async()=>geojson}),
};
vm.createContext(context);
const source = fs.readFileSync(path.join(__dirname,"../src/geocraft/web/app.js"),"utf8");
const html = fs.readFileSync(path.join(__dirname,"../src/geocraft/web/index.html"),"utf8");
const ids = Array.from(html.matchAll(/\bid="([^"]+)"/g),(match)=>match[1]);
const idSet = new Set(ids);
assert.equal(idSet.size,ids.length,"HTML IDs must be unique");
for (const match of source.matchAll(/\$\("([^"]+)"\)/g)) assert(idSet.has(match[1]),`Missing HTML element: ${match[1]}`);

assert.match(source,/initialize\(\);\s*$/,"Expected explicit app startup at the end of the file");
vm.runInContext(source.replace(/initialize\(\);\s*$/,"") + `
  globalThis.qa = {state, mapGeometry, selectedBounds, setSelectedBounds, featureGeometry,
    startMapDrag, endMapDrag, payload, api, updateComparison, setForm, newProject};
`, context);
const q = context.qa;
const event = (x,y)=>({button:0,pointerId:1,clientX:x,clientY:y,target:new Element(),preventDefault(){}});

async function run() {
  // Map navigation must not rewrite the export extent.
  let geometry = q.mapGeometry();
  assert.equal(geometry.span,1075.2);
  assert.equal(geometry.selected[0],2630244);
  q.state.mapView = {x:2630800,y:1267600,span:2048};
  geometry = q.mapGeometry();
  assert.equal(geometry.x,2630800);
  assert.equal(geometry.selected[0],2630244);
  assert.equal(q.setSelectedBounds([2630100,1267100,2630400,1267700]),true);
  assert.equal(get("area-width").value,300);
  assert.equal(get("area-height").value,600);
  assert.equal(q.mapGeometry().x,2630800);
  const beforeInvalid = Array.from(q.selectedBounds());
  assert.equal(q.setSelectedBounds([2630100,1267100,2630105,1267105]),false);
  assert.deepEqual(Array.from(q.selectedBounds()),beforeInvalid);

  // A rectangular gesture keeps north-up orientation and snaps to block cells.
  q.state.mapView = {x:2630500,y:1267500,span:1024};
  q.state.mapTool = "draw";
  q.startMapDrag(event(192,192));
  q.endMapDrag(event(576,480));
  assert.equal(get("area-width").value,512);
  assert.equal(get("area-height").value,384);
  assert.equal(q.state.mapTool,"move");
  const bounds = Array.from(q.selectedBounds());
  assert.equal(bounds[0],2630244);
  assert.equal(bounds[3],1267756);
  q.state.mapTool = "move";
  q.startMapDrag(event(384,384));
  q.endMapDrag(event(480,432));
  const moved = Array.from(q.selectedBounds());
  assert.equal(moved[0]-bounds[0],128);
  assert.equal(moved[1]-bounds[1],-64);

  q.state.mapTool = "pan";
  q.startMapDrag(event(384,384));
  q.endMapDrag(event(480,384));
  assert.deepEqual(Array.from(q.selectedBounds()),moved);
  assert.equal(q.state.mapView.x,2630372);
  q.startMapDrag(event(384,384));
  q.endMapDrag({pointerId:1},true);
  assert.equal(q.state.mapDrag,null);
  assert.deepEqual(Array.from(q.selectedBounds()),moved);

  // Actual GeoJSON projected coordinates, including holes and collections.
  const mapBounds=[2630000,1267000,2631000,1268000];
  const ring=[[2630000,1267000],[2631000,1267000],[2631000,1268000],[2630000,1268000],[2630000,1267000]];
  const shape=q.featureGeometry({type:"Polygon",coordinates:[ring]},mapBounds,"#123456");
  assert.equal(shape.attributes["fill-rule"],"evenodd");
  assert.match(shape.attributes.d,/M0.00,768.00/);
  assert.match(shape.attributes.d,/L768.00,0.00/);
  const collection=q.featureGeometry({type:"GeometryCollection",geometries:[{type:"Polygon",coordinates:[ring]},{type:"Point",coordinates:[2630500,1267500]}]},mapBounds,"#123456");
  assert.equal(collection.children.length,2);
  assert.equal(q.featureGeometry({type:"Point",coordinates:[NaN,Infinity]},mapBounds,"#123456").children.length,0);

  // Legacy projects, explicit extreme settings and the next new project.
  const options = {detail_mode:"adventure", forest_density:5, understory_density:3, water_density:6,
    cave_density:4, building_detail:3, bridge_detail:4, floor_height:3, max_storeys:7,
    full_depth:true, building_cave_links:true, photo_sports:false, photo_large_areas:true, photo_area_m2:5200};
  q.setForm(options);
  const saved = q.payload();
  for (const [key, value] of Object.entries(options)) assert.equal(saved[key], value);
  q.setForm({});
  assert.equal(q.payload().full_depth, false);
  assert.equal(q.payload().building_cave_links, false);
  assert.equal(q.payload().photo_large_areas, false);
  assert.equal(q.payload().photo_sports, true);
  q.setForm(options);
  q.newProject();
  assert.equal(q.payload().cave_density, 1);
  assert.equal(q.payload().floor_height, 0);
  assert.equal(q.payload().full_depth, false);

  // The server returns application/geo+json, not application/json.
  assert.equal((await q.api("/map-fixture")).type,"FeatureCollection");
  assert.deepEqual(Array.from(q.payload().export_formats),["bedrock","java"]);
  assert.equal(q.payload().relief_mode, "auto");
  get("edition").value = "bedrock";
  assert.deepEqual(Array.from(q.payload().export_formats), ["bedrock"]);
  get("edition").value = "java";
  get("relief-mode").value = "fixed";
  assert.deepEqual(Array.from(q.payload().export_formats), ["java"]);
  assert.equal(q.payload().relief_mode, "fixed");
  get("comparison-slider").value="25";
  q.updateComparison();
  assert.equal(get("comparison-materials").style.clipPath,"inset(0 0 0 25%)");
  assert.equal(get("comparison-line").style.left,"25%");
  console.log("PASS: rectangular AOI draw/move, independent map navigation, north-up LV95 GeoJSON, GeoJSON MIME, dual exports, result comparison.");
}
run().catch((error)=>{console.error(error);process.exitCode=1;});

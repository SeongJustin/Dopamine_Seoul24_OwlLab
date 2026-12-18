// OSM 추출(ndjson) → 서울 벡터 타일(z10~14, {z}/{x}/{y}.mvt): 막차계산기 다운로드 버전 지도
// 사용: node --max-old-space-size=6000 make_tiles.js <osm 폴더> <tiles 폴더>
const fs = require('fs');
const path = require('path');
const gvt = require('geojson-vt'); const geojsonvt = gvt.default || gvt;
const vtpbf = require('vt-pbf');

const [IN, OUT] = process.argv.slice(2);
const [W, S, E, N] = [126.70, 37.38, 127.27, 37.75];
const ZMIN = 10, ZMAX = 14;

function load(name) {
  const t = fs.readFileSync(path.join(IN, `${name}.ndjson`), 'utf-8');
  return t.split('\n').filter(Boolean).map((l) => JSON.parse(l));
}
const fc = (features) => ({ type: 'FeatureCollection', features });
const OPT = { maxZoom: ZMAX, indexMaxZoom: 5, indexMaxPoints: 100000, tolerance: 3, extent: 4096, buffer: 64 };
const keep = (p, keys) => { const o = {}; for (const k of keys) if (p[k] !== undefined && p[k] !== '') o[k] = p[k]; return o; };

console.time('load');
const roads = load('roads').filter((f) => f.properties.kind_detail !== 'corridor');
const water = load('water');
const landuse = load('landuse');
const buildings = load('buildings');
const places = load('places');
console.timeEnd('load');
console.log('roads', roads.length, 'water', water.length, 'landuse', landuse.length, 'buildings', buildings.length, 'places', places.length);

// 줌별로 나눈 색인: [층 이름, 처음 보일 줌, 색인]
const groups = [];
function add(layer, minz, feats, keys) {
  if (!feats.length) return;
  feats.forEach((f) => { f.properties = keep(f.properties, keys); });
  groups.push([layer, minz, new geojsonvt(fc(feats), OPT)]);
}
const RK = ['kind', 'kind_detail', 'name', 'ref', 'min_zoom', 'tunnel', 'bridge'];
for (const mz of [10, 11, 12, 13, 14]) {
  add('roads', mz, roads.filter((f) => (mz === 10 ? f.properties.min_zoom <= 10 : mz === 14 ? f.properties.min_zoom >= 14 : f.properties.min_zoom === mz)), RK);
}
add('water', 10, water.filter((f) => f.geometry.type !== 'LineString'), ['kind', 'kind_detail', 'name']);
add('water', 12, water.filter((f) => f.geometry.type === 'LineString'), ['kind', 'name']);
add('landuse', 10, landuse, ['kind', 'name']);
add('buildings', 14, buildings, ['kind']);
for (const mz of [10, 12, 13, 14]) {
  const sel = places.filter((f) => { const m = Math.min(Math.max(f.properties.min_zoom, 10), 14); return mz === 10 ? m <= 11 : m === mz; });
  add('places', mz, sel, ['kind', 'kind_detail', 'name', 'min_zoom', 'population_rank']);
}
console.log('indexes', groups.length);

const lon2x = (lon, z) => Math.floor((lon + 180) / 360 * 2 ** z);
const lat2y = (lat, z) => { const r = lat * Math.PI / 180; return Math.floor((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * 2 ** z); };
let n = 0, bytes = 0;
for (let z = ZMIN; z <= ZMAX; z++) {
  const [x0, x1, y0, y1] = [lon2x(W, z), lon2x(E, z), lat2y(N, z), lat2y(S, z)];
  for (let x = x0; x <= x1; x++) {
    for (let y = y0; y <= y1; y++) {
      const layers = {};
      for (const [layer, minz, idx] of groups) {
        if (z < minz) continue;
        const t = idx.getTile(z, x, y);
        if (!t || !t.features.length) continue;
        if (!layers[layer]) layers[layer] = { features: [] };
        for (const f of t.features) layers[layer].features.push(f);
      }
      layers.earth = { features: [{ type: 3, geometry: [[[-64, -64], [4160, -64], [4160, 4160], [-64, 4160], [-64, -64]]], tags: { kind: 'earth' } }] };
      const buf = vtpbf.fromGeojsonVt(layers, { version: 2, extent: 4096 });
      const dir = path.join(OUT, String(z), String(x));
      fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(path.join(dir, `${y}.mvt`), buf);
      n++; bytes += buf.length;
    }
  }
  console.log(`z${z} done: tiles so far ${n}, ${(bytes / 1e6).toFixed(1)} MB`);
}

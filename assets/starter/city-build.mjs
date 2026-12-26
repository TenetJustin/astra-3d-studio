// Bundle with the starter's pinned Three.js and esbuild. Local data never becomes code.
import { build } from 'esbuild';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const [dir, option, output, extra] = process.argv.slice(2);
const streaming = option === '--stream';
if (!dir || extra || !(streaming ? !output : option === '--out' && output?.endsWith('.html'))) {
  throw new Error('node city-build.mjs PACK (--out NEW.html | --stream)');
}
const root = dirname(fileURLToPath(import.meta.url));
function load(file, checksum) {
  const data = readFileSync(join(dir, file));
  if (checksum && createHash('sha256').update(data).digest('hex') !== checksum) throw new Error('Changed '+file);
  return data.toString('utf8');
}
const checks = JSON.parse(load('checks.json'));
for (const k of ['city.json','plan.json','route.json']) {
  if (!/^[0-9a-f]{64}$/.test(checks[k])) throw new Error('Missing hash '+k);
}
const city = JSON.parse(load('city.json', checks['city.json']));
const plan = JSON.parse(load('plan.json', checks['plan.json']));
load('route.json', checks['route.json']);
if (plan.citySha256 !== checks['city.json'] || city.schema !== 'astra-city/1' ||
    plan.schema !== 'astra-flight/1') throw new Error('Mismatched pack');
const needed = new Set(plan.steps.flatMap(s => [...s.visible, ...s.prefetch].map(o => o.id)));
const chunks = Object.create(null);
let visualShore = false;
const count = city.tiles.length;
city.tiles = city.tiles.filter(t => needed.has(t.id));
for (const t of city.tiles) {
  if (!/^-?\d+_-?\d+$/.test(t.id) || !/^[0-9a-f]{64}$/.test(t.sha256)) throw new Error('Invalid tile');
  const content = load('tiles/'+t.id+'.json', t.sha256);
  visualShore ||= content.includes('visual-shore-min');
  if (!streaming) chunks[t.id] = content;
  needed.delete(t.id);
}
if (needed.size) throw new Error('Missing tile');
const {outputFiles} = await build({absWorkingDir:root, entryPoints:['city-view.js'], bundle:true,
  write:false, minify:true, target:'es2020', legalComments:'none'});
const data = JSON.stringify({city,plan,chunks,count,streaming,visualShore}).replaceAll('<','\\u003c');
const three = dirname(createRequire(import.meta.url).resolve('three'));
const license = readFileSync(join(three, '..', 'LICENSE'),'utf8');
const html = readFileSync(join(root,'city.html'),'utf8')
  .replace('/*BUNDLE*/', () => outputFiles[0].text.replace(/<\/script/gi,'<\\/script'))
  .replace('/*PAYLOAD*/', () => data);
const file = streaming ? join(dir,'index.html') : output;
writeFileSync(file, html+'\n<!-- Three.js\n'+license+'-->\n', {flag:'wx'});
console.log(resolve(file), city.tiles.length+' / '+count+' tiles on route');

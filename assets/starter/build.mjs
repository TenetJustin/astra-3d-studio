import { build } from 'esbuild';
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = dirname(fileURLToPath(import.meta.url));
const { outputFiles } = await build({
  absWorkingDir: root,
  entryPoints: ['main.js'], bundle: true, write: false, format: 'iife',
  minify: true, target: 'es2020', legalComments: 'none'
});
const three = dirname(createRequire(import.meta.url).resolve('three'));
const license = readFileSync(join(three, '..', 'LICENSE'), 'utf8');
const html = readFileSync(join(root, 'template.html'), 'utf8')
  .replace('/*APP*/', () => outputFiles[0].text.replace(/<\/script/gi, '<\\/script'));
writeFileSync(join(root, 'index.html'), html + '\n<!-- Three.js\n' + license + '-->\n');
console.log('index.html');

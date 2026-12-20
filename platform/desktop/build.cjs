const fs = require('node:fs');
const path = require('node:path');
const esbuild = require('esbuild');

const src = path.join(__dirname, 'src');
const dist = path.join(__dirname, 'dist');
fs.mkdirSync(dist, { recursive: true });

const node = { bundle: true, platform: 'node', format: 'cjs', target: 'node22', external: ['electron'], logLevel: 'info' };
esbuild.buildSync({ ...node, entryPoints: [path.join(src, 'main.ts')], outfile: path.join(dist, 'main.cjs') });
esbuild.buildSync({ ...node, entryPoints: [path.join(src, 'preload.ts')], outfile: path.join(dist, 'preload.cjs') });
esbuild.buildSync({
  entryPoints: [path.join(src, 'renderer.tsx')],
  outfile: path.join(dist, 'renderer.js'),
  bundle: true,
  platform: 'browser',
  format: 'iife',
  target: 'chrome130',
  jsx: 'automatic',
  minify: true,
  define: { 'process.env.NODE_ENV': '"production"' },
  logLevel: 'info',
});

for (const file of ['index.html', 'style.css']) fs.copyFileSync(path.join(src, file), path.join(dist, file));

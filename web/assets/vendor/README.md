`mind-vendor.js` bundles three.js 0.187.0, 3d-force-graph 1.80.3, three-spritetext 1.10.0 and
three's UnrealBloomPass into one file that exposes `window.MindLib`. It is committed so the site
builds with no npm step. Notices for every bundled package are in `THIRD-PARTY-NOTICES.txt` (regenerate it from `node_modules` when rebuilding). To rebuild:

```bash
npm i three 3d-force-graph three-spritetext esbuild
cat > entry.js <<'JS'
import * as THREE from 'three';
import ForceGraph3D from '3d-force-graph';
import SpriteText from 'three-spritetext';
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';
window.MindLib = { THREE, ForceGraph3D, SpriteText, UnrealBloomPass };
JS
npx esbuild entry.js --bundle --minify --format=iife --legal-comments=eof --outfile=mind-vendor.js
```

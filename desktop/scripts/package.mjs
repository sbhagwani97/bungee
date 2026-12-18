import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { packager } from '@electron/packager';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(__dirname, '..');
const repoRoot = path.resolve(desktopDir, '..');
const outRoot = path.join(repoRoot, 'dist');
const stageDir = path.join(repoRoot, 'build', 'electron-stage');
const finalDir = path.join(outRoot, 'Bungee');

// 1. Prepare clean minimal app stage (only dist/, electron/, minimal package.json — zero devDependencies!)
fs.rmSync(stageDir, { recursive: true, force: true });
fs.mkdirSync(stageDir, { recursive: true });
fs.cpSync(path.join(desktopDir, 'dist'), path.join(stageDir, 'dist'), { recursive: true });
fs.cpSync(path.join(desktopDir, 'electron'), path.join(stageDir, 'electron'), { recursive: true });

const pkg = JSON.parse(fs.readFileSync(path.join(desktopDir, 'package.json'), 'utf-8'));
const minimalPkg = {
  name: pkg.name,
  version: pkg.version,
  main: pkg.main,
  private: true,
};
fs.writeFileSync(path.join(stageDir, 'package.json'), JSON.stringify(minimalPkg, null, 2));

// 2. Package Electron app into dist/Bungee-win32-x64 then move cleanly to dist/Bungee
const tempOut = path.join(repoRoot, 'build', 'electron-out');
fs.rmSync(tempOut, { recursive: true, force: true });

const electronPkg = JSON.parse(
  fs.readFileSync(path.join(desktopDir, 'node_modules', 'electron', 'package.json'), 'utf-8')
);
const electronVersion = electronPkg.version;
const iconPath = path.join(repoRoot, 'assets', 'bungee-logo.ico');

const appPaths = await packager({
  dir: stageDir,
  out: tempOut,
  name: 'Bungee',
  platform: 'win32',
  arch: 'x64',
  electronVersion,
  overwrite: true,
  asar: true,
  icon: fs.existsSync(iconPath) ? iconPath : undefined,
  appVersion: pkg.version,
  win32metadata: {
    CompanyName: 'Bungee',
    FileDescription: 'Bungee — Voice Desktop Agent',
    OriginalFilename: 'Bungee.exe',
    ProductName: 'Bungee',
    InternalName: 'Bungee',
  },
});

const builtDir = appPaths[0];
fs.rmSync(finalDir, { recursive: true, force: true });
fs.cpSync(builtDir, finalDir, { recursive: true });

// 3. Bundle assets and PyInstaller bungee-engine sidecar into dist/Bungee/resources/
const resDir = path.join(finalDir, 'resources');
const resAssets = path.join(resDir, 'assets');
fs.mkdirSync(resAssets, { recursive: true });
for (const f of ['bungee-logo.ico', 'bungee-logo.png']) {
  const src = path.join(repoRoot, 'assets', f);
  if (fs.existsSync(src)) fs.copyFileSync(src, path.join(resAssets, f));
}

const engineSrc = path.join(outRoot, 'bungee-engine');
if (!fs.existsSync(path.join(engineSrc, 'bungee-engine.exe'))) {
  throw new Error(`Missing PyInstaller sidecar at ${engineSrc}. Run scripts/build_exe.ps1 to build both.`);
}
const resEngine = path.join(resDir, 'engine');
fs.rmSync(resEngine, { recursive: true, force: true });
fs.cpSync(engineSrc, resEngine, { recursive: true });

console.log(`Packaged standalone Electron app at: ${path.join(finalDir, 'Bungee.exe')}`);

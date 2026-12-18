import { spawn } from 'node:child_process';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const desktopDir = path.resolve(__dirname, '..');
const devUrl = 'http://127.0.0.1:5173';

function waitForServer(url, timeoutMs = 20000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const ping = () => {
      const req = http.get(url, (res) => {
        res.resume();
        resolve();
      });
      req.on('error', () => {
        if (Date.now() - start > timeoutMs) {
          reject(new Error('Vite dev server timed out'));
        } else {
          setTimeout(ping, 200);
        }
      });
    };
    ping();
  });
}

const isWin = process.platform === 'win32';
const viteBin = path.join(desktopDir, 'node_modules', '.bin', isWin ? 'vite.cmd' : 'vite');
const electronBin = path.join(desktopDir, 'node_modules', '.bin', isWin ? 'electron.cmd' : 'electron');

const vite = spawn(viteBin, ['--host', '127.0.0.1', '--port', '5173'], {
  cwd: desktopDir,
  stdio: 'inherit',
  shell: isWin,
});

try {
  await waitForServer(devUrl);
} catch (err) {
  vite.kill();
  console.error(err);
  process.exit(1);
}

const electron = spawn(electronBin, ['.'], {
  cwd: desktopDir,
  stdio: 'inherit',
  shell: isWin,
  env: { ...process.env, BUNGEE_DEV_URL: devUrl },
});

electron.on('exit', (code) => {
  vite.kill();
  process.exit(code ?? 0);
});

const {
  app,
  BrowserWindow,
  Tray,
  Menu,
  ipcMain,
  screen,
  globalShortcut,
  nativeImage,
  nativeTheme,
} = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const { spawn } = require('node:child_process');
const readline = require('node:readline');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const DESKTOP_ROOT = path.resolve(__dirname, '..');
const DEV_URL = process.env.BUNGEE_DEV_URL || '';
const FORCE_SETUP = process.argv.includes('--setup');

let hudWindow = null;
let settingsWindow = null;
let tray = null;
let pyProc = null;
let isQuitting = false;
let lastState = null;
const recentLogs = [];

const HUD_LAYOUTS = {
  idle: { width: 264, height: 76 },
  listening: { width: 380, height: 86 },
  status: { width: 454, height: 112 },
  'status-expanded': { width: 454, height: 278 },
  safety: { width: 490, height: 212 },
  palette: { width: 536, height: 352 },
};

let hudLayoutMode = 'idle';
let hudAnchorCenterX = null;
let hudAnchorBottomY = null;

// Prevent multiple instances
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
}

function getAssetPath(filename) {
  const candidates = [
    path.join(process.resourcesPath || '', 'assets', filename),
    path.join(REPO_ROOT, 'assets', filename),
  ];
  for (const p of candidates) {
    if (p && fs.existsSync(p)) return p;
  }
  return '';
}

function resolveBridgeCommand() {
  // Packaged standalone installer bundles PyInstaller sidecar at resources/engine/bungee-engine.exe
  const bundledExe = path.join(process.resourcesPath || '', 'engine', 'bungee-engine.exe');
  if (app.isPackaged && fs.existsSync(bundledExe)) {
    return {
      command: bundledExe,
      args: [],
      cwd: path.dirname(bundledExe),
      env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
    };
  }
  const devBundled = path.join(REPO_ROOT, 'dist', 'bungee-engine', 'bungee-engine.exe');
  const venvPy = path.join(REPO_ROOT, '.venv', 'Scripts', 'python.exe');
  const venvPyUnix = path.join(REPO_ROOT, '.venv', 'bin', 'python');
  let pythonExe = process.platform === 'win32' ? 'python' : 'python3';
  if (fs.existsSync(venvPy)) pythonExe = venvPy;
  else if (fs.existsSync(venvPyUnix)) pythonExe = venvPyUnix;
  else if (fs.existsSync(devBundled)) {
    return {
      command: devBundled,
      args: [],
      cwd: path.dirname(devBundled),
      env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
    };
  }
  return {
    command: pythonExe,
    args: ['-m', 'bungee.bridge'],
    cwd: REPO_ROOT,
    env: {
      ...process.env,
      PYTHONUNBUFFERED: '1',
      PYTHONIOENCODING: 'utf-8',
      PYTHONPATH: path.join(REPO_ROOT, 'src') + (process.env.PYTHONPATH ? path.delimiter + process.env.PYTHONPATH : ''),
    },
  };
}

function broadcast(channel, payload) {
  for (const win of [hudWindow, settingsWindow]) {
    if (win && !win.isDestroyed()) {
      win.webContents.send(channel, payload);
    }
  }
}

function sendToPython(cmd, args = {}) {
  if (!pyProc || !pyProc.stdin || pyProc.stdin.destroyed) return;
  try {
    pyProc.stdin.write(JSON.stringify({ cmd, args }) + '\n');
  } catch (err) {
    console.error('[bungee] failed writing to python bridge:', err);
  }
}

function startPythonBridge() {
  const spec = resolveBridgeCommand();

  pyProc = spawn(spec.command, spec.args, {
    cwd: spec.cwd,
    env: spec.env,
    stdio: ['pipe', 'pipe', 'pipe'],
    windowsHide: true,
  });

  const rl = readline.createInterface({ input: pyProc.stdout });
  rl.on('line', (line) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    try {
      const msg = JSON.parse(trimmed);
      if (msg.type === 'state') {
        const prevPhase = lastState?.phase;
        const firstState = lastState === null;
        lastState = msg.data;
        broadcast('bungee:state', msg.data);
        rebuildTrayMenu();

        // Surface HUD cleanly when listening or safety confirmation triggers
        if (hudWindow && !hudWindow.isDestroyed()) {
          if (msg.data.phase === 'safety') {
            applyHudBounds('safety');
            hudWindow.show();
            hudWindow.focus();
          } else if (msg.data.phase === 'listening' && prevPhase !== 'listening') {
            applyHudBounds('listening');
            hudWindow.showInactive();
          }
        }
        // Open Control Panel on first launch or when launched with --setup
        if (firstState && (!msg.data.onboardingDone || FORCE_SETUP)) {
          openSettingsWindow('onboarding');
        }
      } else if (msg.type === 'audio_level') {
        if (hudWindow && !hudWindow.isDestroyed()) {
          hudWindow.webContents.send('bungee:audio-level', msg);
        }
      } else if (msg.type === 'log') {
        recentLogs.push(msg.entry);
        if (recentLogs.length > 120) recentLogs.shift();
        broadcast('bungee:log', msg.entry);
      } else if (msg.type === 'bridge_error') {
        console.error('[bungee-bridge]', msg.message);
      }
    } catch {
      // Ignore stray non-JSON stdout lines
    }
  });

  pyProc.stderr.on('data', (chunk) => {
    const text = chunk.toString().trim();
    if (text) console.error('[bungee-py]', text);
  });

  pyProc.on('exit', (code) => {
    pyProc = null;
    if (!isQuitting) {
      console.error(`[bungee-py] exited with code ${code}; restarting in 2s...`);
      setTimeout(() => {
        if (!isQuitting) startPythonBridge();
      }, 2000);
    }
  });
}

function loadWindowView(win, mode, extraQuery = {}) {
  if (DEV_URL) {
    const qs = new URLSearchParams({ window: mode, ...extraQuery }).toString();
    return win.loadURL(`${DEV_URL}/?${qs}`);
  }
  const indexPath = path.join(DESKTOP_ROOT, 'dist', 'index.html');
  return win.loadFile(indexPath, { query: { window: mode, ...extraQuery } });
}

function resetHudAnchor() {
  const display = screen.getPrimaryDisplay();
  const { x, y, width, height } = display.workArea;
  hudAnchorCenterX = Math.round(x + width / 2);
  hudAnchorBottomY = Math.round(y + height - 10);
}

function applyHudBounds(mode = hudLayoutMode) {
  if (!hudWindow || hudWindow.isDestroyed()) return;
  const dims = HUD_LAYOUTS[mode] || HUD_LAYOUTS.idle;
  if (hudAnchorCenterX === null || hudAnchorBottomY === null) {
    resetHudAnchor();
  }
  const display = screen.getDisplayNearestPoint({ x: hudAnchorCenterX, y: hudAnchorBottomY });
  const area = display.workArea;

  const minX = area.x + 6;
  const maxX = area.x + area.width - dims.width - 6;
  const minY = area.y + 6;
  const maxY = area.y + area.height - dims.height - 6;

  const wx = Math.max(minX, Math.min(maxX, Math.round(hudAnchorCenterX - dims.width / 2)));
  const wy = Math.max(minY, Math.min(maxY, Math.round(hudAnchorBottomY - dims.height)));

  hudLayoutMode = mode;
  hudWindow.setBounds({ x: wx, y: wy, width: dims.width, height: dims.height }, false);
}

function positionHudBottomCenter() {
  resetHudAnchor();
  applyHudBounds(hudLayoutMode);
}

function createHudWindow() {
  resetHudAnchor();
  const dims = HUD_LAYOUTS.idle;
  hudWindow = new BrowserWindow({
    width: dims.width,
    height: dims.height,
    transparent: true,
    backgroundColor: '#00000000',
    frame: false,
    resizable: false,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    hasShadow: false,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  hudWindow.setAlwaysOnTop(true, 'screen-saver', 1);
  hudWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  // Exclude Bungee's own floating HUD from screen captures (WDA_EXCLUDEFROMCAPTURE)
  hudWindow.setContentProtection(true);

  applyHudBounds('idle');
  loadWindowView(hudWindow, 'hud');

  hudWindow.once('ready-to-show', () => {
    hudWindow.showInactive();
  });

  hudWindow.on('blur', () => {
    if (hudWindow && !hudWindow.isDestroyed()) {
      hudWindow.webContents.send('bungee:hud-blurred');
    }
  });

  hudWindow.on('closed', () => {
    hudWindow = null;
  });
}

function openSettingsWindow(initialTab = 'overview') {
  if (settingsWindow && !settingsWindow.isDestroyed()) {
    settingsWindow.show();
    settingsWindow.focus();
    settingsWindow.webContents.send('bungee:navigate-tab', initialTab);
    return;
  }

  const isDark =
    lastState?.theme === 'twilight' ||
    (lastState?.theme !== 'daylight' && nativeTheme.shouldUseDarkColors);

  const iconPath = getAssetPath('bungee-logo.ico') || getAssetPath('bungee-logo.png');

  settingsWindow = new BrowserWindow({
    width: 880,
    height: 610,
    minWidth: 740,
    minHeight: 520,
    frame: false,
    titleBarStyle: 'hidden',
    backgroundColor: isDark ? '#0B1320' : '#F8FAFC',
    icon: iconPath || undefined,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  loadWindowView(settingsWindow, 'settings', { tab: initialTab });

  settingsWindow.once('ready-to-show', () => {
    settingsWindow.show();
    settingsWindow.focus();
  });

  settingsWindow.on('close', (event) => {
    if (!isQuitting) {
      event.preventDefault();
      settingsWindow.hide();
    }
  });

  settingsWindow.on('closed', () => {
    settingsWindow = null;
  });
}

function createTray() {
  const iconPath = getAssetPath('bungee-logo.ico') || getAssetPath('bungee-logo.png');
  const icon = iconPath
    ? nativeImage.createFromPath(iconPath).resize({ width: 16, height: 16 })
    : nativeImage.createEmpty();

  tray = new Tray(icon);
  tray.setToolTip('Bungee — Voice Desktop Agent');
  tray.on('click', () => {
    if (settingsWindow && !settingsWindow.isDestroyed() && settingsWindow.isVisible()) {
      settingsWindow.hide();
    } else {
      openSettingsWindow('overview');
    }
  });
  rebuildTrayMenu();
}

function rebuildTrayMenu() {
  if (!tray) return;
  const backend = lastState?.backend || 'gemini';
  const dryRun = Boolean(lastState?.dryRun);
  const autoHide = Boolean(lastState?.autoHide);

  const menu = Menu.buildFromTemplate([
    {
      label: 'Open Command Palette (Ctrl+Shift+K)',
      click: () => triggerCommandPalette(),
    },
    {
      label: 'Open Control Panel',
      click: () => openSettingsWindow('overview'),
    },
    { type: 'separator' },
    {
      label: 'Provider',
      submenu: ['gemini', 'claude', 'openai', 'ollama'].map((p) => ({
        label: p === 'openai' ? 'OpenAI' : p.charAt(0).toUpperCase() + p.slice(1),
        type: 'radio',
        checked: backend === p,
        click: () => sendToPython('switch_backend', { name: p }),
      })),
    },
    {
      label: dryRun ? 'Mode: Dry-run (Safe)' : 'Mode: Live',
      type: 'checkbox',
      checked: !dryRun,
      click: () => sendToPython('toggle_dry_run'),
    },
    {
      label: 'Auto-hide Pill When Idle',
      type: 'checkbox',
      checked: autoHide,
      click: () => sendToPython('set_setting', { key: 'autoHide', value: !autoHide }),
    },
    {
      label: 'Recenter Floating Pill',
      click: () => positionHudBottomCenter(),
    },
    { type: 'separator' },
    {
      label: 'Emergency Stop',
      click: () => sendToPython('emergency_stop'),
    },
    {
      label: 'Quit Bungee',
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);

  tray.setContextMenu(menu);
}

function triggerCommandPalette() {
  if (!hudWindow || hudWindow.isDestroyed()) return;
  applyHudBounds('palette');
  hudWindow.show();
  hudWindow.focus();
  hudWindow.webContents.send('bungee:toggle-palette', true);
}

// ---- IPC handlers ----
ipcMain.handle('bungee:bootstrap', () => ({
  state: lastState,
  logs: recentLogs,
}));

ipcMain.on('bungee:cmd', (_event, { cmd, args }) => {
  sendToPython(cmd, args || {});
});

ipcMain.on('hud:set-layout', (_event, { mode, hidden }) => {
  if (!hudWindow || hudWindow.isDestroyed()) return;
  if (hidden) {
    hudWindow.hide();
    return;
  }
  applyHudBounds(mode || 'idle');
  if (mode === 'palette' || mode === 'safety') {
    hudWindow.show();
    hudWindow.focus();
  } else if (!hudWindow.isVisible()) {
    hudWindow.showInactive();
  }
});

ipcMain.on('hud:focus', () => {
  if (!hudWindow || hudWindow.isDestroyed()) return;
  hudWindow.show();
  hudWindow.focus();
});

ipcMain.on('hud:blur', () => {
  if (!hudWindow || hudWindow.isDestroyed()) return;
  hudWindow.blur();
});

ipcMain.on('hud:move-by', (_event, { dx, dy }) => {
  if (!hudWindow || hudWindow.isDestroyed()) return;
  if (hudAnchorCenterX === null || hudAnchorBottomY === null) {
    resetHudAnchor();
  }
  hudAnchorCenterX = Math.round(hudAnchorCenterX + dx);
  hudAnchorBottomY = Math.round(hudAnchorBottomY + dy);
  applyHudBounds(hudLayoutMode);
});

ipcMain.on('hud:recenter', () => {
  positionHudBottomCenter();
});

ipcMain.on('window:open-settings', (_event, tab) => {
  openSettingsWindow(tab || 'overview');
});

ipcMain.on('window:minimize', (event) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  win?.minimize();
});

ipcMain.on('window:maximize-toggle', (event) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  if (!win) return;
  if (win.isMaximized()) win.unmaximize();
  else win.maximize();
});

ipcMain.on('window:close', (event) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  if (win === settingsWindow) {
    win.hide();
  } else {
    win?.close();
  }
});

ipcMain.on('app:quit', () => {
  isQuitting = true;
  app.quit();
});

// ---- App lifecycle ----
app.on('second-instance', (_event, argv) => {
  openSettingsWindow(argv && argv.includes('--setup') ? 'onboarding' : 'overview');
});

app.whenReady().then(() => {
  startPythonBridge();
  createHudWindow();
  createTray();

  try {
    globalShortcut.register('CommandOrControl+Shift+K', () => {
      triggerCommandPalette();
    });
  } catch (err) {
    console.error('[bungee] globalShortcut registration failed:', err);
  }

  screen.on('display-metrics-changed', () => {
    positionHudBottomCenter();
  });
});

app.on('will-quit', () => {
  isQuitting = true;
  globalShortcut.unregisterAll();
  if (pyProc) {
    sendToPython('quit');
    setTimeout(() => {
      try {
        pyProc?.kill();
      } catch {}
    }, 300);
  }
});

app.on('window-all-closed', () => {
  // Keep running in system tray on Windows
});

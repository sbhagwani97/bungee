const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('bungee', {
  bootstrap: () => ipcRenderer.invoke('bungee:bootstrap'),
  sendCommand: (cmd, args = {}) => ipcRenderer.send('bungee:cmd', { cmd, args }),

  onState: (cb) => {
    const handler = (_e, data) => cb(data);
    ipcRenderer.on('bungee:state', handler);
    return () => ipcRenderer.removeListener('bungee:state', handler);
  },
  onAudioLevel: (cb) => {
    const handler = (_e, data) => cb(data);
    ipcRenderer.on('bungee:audio-level', handler);
    return () => ipcRenderer.removeListener('bungee:audio-level', handler);
  },
  onLog: (cb) => {
    const handler = (_e, entry) => cb(entry);
    ipcRenderer.on('bungee:log', handler);
    return () => ipcRenderer.removeListener('bungee:log', handler);
  },
  onTogglePalette: (cb) => {
    const handler = (_e, open) => cb(open);
    ipcRenderer.on('bungee:toggle-palette', handler);
    return () => ipcRenderer.removeListener('bungee:toggle-palette', handler);
  },
  onNavigateTab: (cb) => {
    const handler = (_e, tab) => cb(tab);
    ipcRenderer.on('bungee:navigate-tab', handler);
    return () => ipcRenderer.removeListener('bungee:navigate-tab', handler);
  },

  // HUD controls
  setIgnoreMouse: (ignore) => ipcRenderer.send('hud:set-ignore-mouse', Boolean(ignore)),
  focusHud: () => ipcRenderer.send('hud:focus'),
  blurHud: () => ipcRenderer.send('hud:blur'),
  moveHudBy: (dx, dy) => ipcRenderer.send('hud:move-by', { dx, dy }),
  recenterHud: () => ipcRenderer.send('hud:recenter'),

  // Window controls
  openSettings: (tab = 'overview') => ipcRenderer.send('window:open-settings', tab),
  minimizeWindow: () => ipcRenderer.send('window:minimize'),
  toggleMaximizeWindow: () => ipcRenderer.send('window:maximize-toggle'),
  closeWindow: () => ipcRenderer.send('window:close'),
  quitApp: () => ipcRenderer.send('app:quit'),
});

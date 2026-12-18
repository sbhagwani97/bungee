import { useEffect, useState, useCallback } from 'react';
import { AudioLevelPacket, BungeeState, DEFAULT_STATE, LogEntry, ThemePref } from '../types';

export function applyColorScheme(theme: ThemePref): void {
  const meta = document.querySelector('meta[name="color-scheme"]');
  const content = theme === 'daylight' ? 'light' : theme === 'twilight' ? 'dark' : 'light dark';
  if (meta) {
    meta.setAttribute('content', content);
  }
  try {
    if (theme === 'system') {
      localStorage.removeItem('bungee-color-scheme');
    } else {
      localStorage.setItem('bungee-color-scheme', content);
    }
  } catch {
    // Ignore storage errors
  }
}

export function useBungee() {
  const [state, setState] = useState<BungeeState>(DEFAULT_STATE);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [audio, setAudio] = useState<AudioLevelPacket>({
    levels: new Array(16).fill(0.06),
    rms: 0,
  });

  useEffect(() => {
    const api = window.bungee;
    if (!api) return;

    let mounted = true;
    api.bootstrap().then(({ state: initial, logs: initialLogs }) => {
      if (!mounted) return;
      if (initial) {
        setState(initial);
        applyColorScheme(initial.theme);
      }
      if (initialLogs?.length) {
        setLogs(initialLogs);
      }
    });

    const offState = api.onState((next) => {
      setState(next);
      applyColorScheme(next.theme);
    });

    const offAudio = api.onAudioLevel((pkt) => {
      setAudio(pkt);
    });

    const offLog = api.onLog((entry) => {
      setLogs((prev) => {
        const next = [...prev, entry];
        return next.length > 120 ? next.slice(next.length - 120) : next;
      });
    });

    return () => {
      mounted = false;
      offState();
      offAudio();
      offLog();
    };
  }, []);

  const send = useCallback((cmd: string, args: Record<string, unknown> = {}) => {
    window.bungee?.sendCommand(cmd, args);
  }, []);

  return { state, logs, audio, send };
}

import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowUp,
  Check,
  ChevronDown,
  ChevronUp,
  Loader2,
  Mic,
  ShieldAlert,
  SlidersHorizontal,
  Square,
  X,
} from 'lucide-react';
import { useBungee } from '../hooks/useBungee';
import { PROVIDER_META, ProviderId } from '../types';
import { BrandMark } from './BrandMark';
import { WaveformCanvas } from './WaveformCanvas';
import '../styles/hud.css';

const QUICK_PROMPTS = [
  'Open Chrome',
  'Scroll down',
  'Switch to Claude',
  'Toggle dry-run',
];

export const HudApp: React.FC = () => {
  const { state, logs, audio, send } = useBungee();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [timelineOpen, setTimelineOpen] = useState(false);
  const [inputText, setInputText] = useState('');
  const [elapsedSec, setElapsedSec] = useState(0);
  const [isHovered, setIsHovered] = useState(false);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const dragRef = useRef<{ active: boolean; lastX: number; lastY: number }>({
    active: false,
    lastX: 0,
    lastY: 0,
  });

  const providerMeta = PROVIDER_META[state.backend] || PROVIDER_META.gemini;
  const hotkeyLabel = state.hotkey === 'right_alt' ? 'R Alt' : 'Ctrl Space';

  // Listen for Electron global command-palette toggle & blur auto-close
  useEffect(() => {
    const api = window.bungee;
    if (!api) return;
    const offToggle = api.onTogglePalette((open) => {
      setPaletteOpen((prev) => (typeof open === 'boolean' ? open : !prev));
      setPickerOpen(false);
    });
    const offBlur = api.onHudBlurred(() => {
      setPaletteOpen(false);
      setPickerOpen(false);
    });
    return () => {
      offToggle();
      offBlur();
    };
  }, []);

  // Focus input when Command Palette opens
  useEffect(() => {
    if (paletteOpen) {
      window.bungee?.focusHud();
      setTimeout(() => inputRef.current?.focus(), 20);
    } else {
      setPickerOpen(false);
    }
  }, [paletteOpen]);

  // Close palette automatically if voice starts
  useEffect(() => {
    if (state.phase === 'listening' || state.phase === 'safety') {
      setPaletteOpen(false);
    }
  }, [state.phase]);

  // Recording elapsed timer
  useEffect(() => {
    if (state.phase !== 'listening') {
      setElapsedSec(0);
      return;
    }
    const start = Date.now();
    const id = setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - start) / 1000));
    }, 250);
    return () => clearInterval(id);
  }, [state.phase]);

  // Auto-dismiss Done card after 4s unless hovered or timeline expanded
  useEffect(() => {
    if (state.phase !== 'done' || isHovered || timelineOpen) return;
    const id = setTimeout(() => {
      send('dismiss_status');
    }, 4000);
    return () => clearTimeout(id);
  }, [state.phase, isHovered, timelineOpen, send]);

  // Synchronize snug transparent Electron HUD window bounds with active UI mode
  useEffect(() => {
    let mode = 'idle';
    if (state.phase === 'safety') {
      mode = 'safety';
    } else if (state.phase === 'listening') {
      mode = 'listening';
    } else if (paletteOpen) {
      mode = 'palette';
    } else if (
      state.phase === 'transcribing' ||
      state.phase === 'acting' ||
      state.phase === 'done' ||
      state.phase === 'error'
    ) {
      mode = timelineOpen ? 'status-expanded' : 'status';
    }
    const hidden = state.autoHide && mode === 'idle';
    window.bungee?.setHudLayout({ mode, hidden });
  }, [state.phase, state.autoHide, paletteOpen, timelineOpen]);

  // Global keyboard shortcuts inside focused HUD (Esc / Enter for safety & palette)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (state.phase === 'safety') {
        if (e.key === 'Escape') {
          e.preventDefault();
          send('resolve_confirm', { approved: false });
        } else if (e.key === 'Enter') {
          e.preventDefault();
          send('resolve_confirm', { approved: true });
        }
        return;
      }
      if (paletteOpen && e.key === 'Escape') {
        e.preventDefault();
        if (pickerOpen) {
          setPickerOpen(false);
        } else {
          setPaletteOpen(false);
          window.bungee?.blurHud();
        }
      }
      if ((e.ctrlKey || e.metaKey) && e.key === ',') {
        e.preventDefault();
        setPaletteOpen(false);
        window.bungee?.openSettings('overview');
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [state.phase, paletteOpen, pickerOpen, send]);

  // Drag pill to move HUD anywhere on desktop
  const handleDragStart = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    dragRef.current = { active: true, lastX: e.screenX, lastY: e.screenY };
  };

  const handleDragMove = (e: React.PointerEvent) => {
    if (!dragRef.current.active) return;
    const dx = e.screenX - dragRef.current.lastX;
    const dy = e.screenY - dragRef.current.lastY;
    dragRef.current.lastX = e.screenX;
    dragRef.current.lastY = e.screenY;
    if (dx !== 0 || dy !== 0) {
      window.bungee?.moveHudBy(dx, dy);
    }
  };

  const handleDragEnd = (e: React.PointerEvent) => {
    if (!dragRef.current.active) return;
    dragRef.current.active = false;
    try {
      (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }
  };

  const handleSubmitPalette = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = inputText.trim();
    if (!clean) return;
    setInputText('');
    setPaletteOpen(false);
    window.bungee?.blurHud();
    send('submit_text', { text: clean });
  };

  const handleInputKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      if (e.nativeEvent.isComposing || e.keyCode === 229) return;
      const clean = inputText.trim();
      if (!clean) return;
      setInputText('');
      setPaletteOpen(false);
      window.bungee?.blurHud();
      send('submit_text', { text: clean });
    }
  };

  const formatTimer = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  };

  const showStatusCard =
    state.phase === 'transcribing' ||
    state.phase === 'acting' ||
    state.phase === 'done' ||
    state.phase === 'error';

  const hideIdlePill = state.autoHide && state.phase === 'idle' && !paletteOpen;

  const recentFeed = logs.slice(-8);

  return (
    <div
      className="hud-stage"
      onPointerDown={(e) => {
        if (paletteOpen && e.target === e.currentTarget) {
          setPaletteOpen(false);
          window.bungee?.blurHud();
        }
      }}
    >
      {/* ---- 1. SAFETY GATE CARD ---- */}
      {state.phase === 'safety' && state.safetyRequest && (
        <div
          className="safety-card hud-interactive"
          role="alertdialog"
          aria-label="Confirm risky action"
          onPointerEnter={() => setIsHovered(true)}
          onPointerLeave={() => setIsHovered(false)}
        >
          <div className="safety-header">
            <div className="safety-badge-icon">
              <ShieldAlert size={17} strokeWidth={2} />
            </div>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div className="safety-title">Confirm action before Bungee continues</div>
              <div className="safety-reason">{state.safetyRequest.reason}</div>
              <code className="safety-action-code">{state.safetyRequest.action}</code>
            </div>
          </div>
          <div className="safety-footer">
            <button
              type="button"
              className="btn-hud-secondary"
              onClick={() => send('resolve_confirm', { approved: false })}
            >
              Cancel <span className="kbd-chip">Esc</span>
            </button>
            <button
              type="button"
              className="btn-hud-primary"
              onClick={() => send('resolve_confirm', { approved: true })}
            >
              Allow action <span className="kbd-chip" style={{ color: '#fff', background: 'rgba(255,255,255,0.16)', borderColor: 'transparent' }}>Enter</span>
            </button>
          </div>
        </div>
      )}

      {/* ---- 2. SPOTLIGHT COMMAND PALETTE ---- */}
      {paletteOpen && state.phase !== 'listening' && state.phase !== 'safety' && (
        <div
          className="palette-card hud-interactive"
          role="dialog"
          aria-label="Bungee Command Palette"
          onPointerEnter={() => setIsHovered(true)}
          onPointerLeave={() => setIsHovered(false)}
        >
          <form className="palette-form" onSubmit={handleSubmitPalette}>
            <button
              type="button"
              className="pill-mic-btn"
              title={`Talk (${hotkeyLabel})`}
              onClick={() => send('toggle_mic')}
            >
              <Mic size={14} strokeWidth={2.2} />
            </button>
            <label htmlFor="bungee-palette-input" className="visually-hidden">
              Ask Bungee to perform a desktop action
            </label>
            <input
              id="bungee-palette-input"
              ref={inputRef}
              className="palette-input"
              type="text"
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              onKeyDown={handleInputKeyDown}
              placeholder="Ask Bungee to do anything, or type /claude, /dry-run..."
              autoComplete="off"
              spellCheck={false}
            />
            <button
              type="submit"
              className="send-circle-btn"
              disabled={!inputText.trim()}
              title="Run command (Enter)"
            >
              <ArrowUp size={15} strokeWidth={2.3} />
            </button>
          </form>

          {!inputText.trim() && (
            <div className="palette-suggestions">
              {QUICK_PROMPTS.map((q) => (
                <button
                  key={q}
                  type="button"
                  className="suggestion-chip"
                  onClick={() => {
                    if (q === 'Toggle dry-run') {
                      send('toggle_dry_run');
                    } else {
                      setPaletteOpen(false);
                      window.bungee?.blurHud();
                      send('submit_text', { text: q });
                    }
                  }}
                >
                  {q}
                </button>
              ))}
            </div>
          )}

          <div className="palette-footer">
            <div className="palette-footer-left">
              <button
                type="button"
                className="model-chip-btn"
                onClick={() => setPickerOpen((v) => !v)}
                aria-expanded={pickerOpen}
              >
                <span
                  className="provider-dot"
                  style={{ background: providerMeta.colorVar }}
                />
                <span>{providerMeta.short}</span>
                <span className="model-chip-name">{state.model}</span>
                <ChevronDown size={12} />
              </button>

              <button
                type="button"
                className={`mode-chip-btn ${state.dryRun ? 'is-dry' : 'is-live'}`}
                onClick={() => send('toggle_dry_run')}
                title="Switch between Live clicks and safe Dry-run preview"
              >
                {state.dryRun ? 'Dry-run' : 'Live'}
              </button>
            </div>

            <div className="palette-footer-right">
              <button
                type="button"
                className="pill-ghost-btn"
                title="Open Control Panel (Ctrl+,)"
                onClick={() => {
                  setPaletteOpen(false);
                  window.bungee?.openSettings('overview');
                }}
              >
                <SlidersHorizontal size={14} strokeWidth={2} />
              </button>
              <button
                type="button"
                className="pill-ghost-btn"
                title="Close (Esc)"
                onClick={() => {
                  setPaletteOpen(false);
                  window.bungee?.blurHud();
                }}
              >
                <X size={14} strokeWidth={2} />
              </button>
            </div>

            {/* Inline Provider & Model Popover */}
            {pickerOpen && (
              <div className="provider-popover" role="menu">
                <div className="popover-section-label">Provider</div>
                <div className="popover-provider-grid">
                  {(['gemini', 'claude', 'openai', 'ollama'] as ProviderId[]).map((p) => (
                    <button
                      key={p}
                      type="button"
                      className={`popover-provider-btn ${state.backend === p ? 'is-active' : ''}`}
                      onClick={() => send('switch_backend', { name: p })}
                    >
                      <span
                        className="provider-dot"
                        style={{ background: PROVIDER_META[p].colorVar }}
                      />
                      <span>{PROVIDER_META[p].short}</span>
                    </button>
                  ))}
                </div>

                {state.models.length > 0 && (
                  <>
                    <div className="popover-section-label">Model</div>
                    <div className="popover-model-list">
                      {state.models.map((m) => (
                        <button
                          key={m}
                          type="button"
                          className={`popover-model-item ${state.model === m ? 'is-active' : ''}`}
                          onClick={() => {
                            send('select_model', { model: m });
                            setPickerOpen(false);
                          }}
                        >
                          <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {m}
                          </span>
                          {state.model === m && <Check size={12} />}
                        </button>
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ---- 3. ACTIVE / STATUS CARD ---- */}
      {showStatusCard && !paletteOpen && (
        <div
          className="status-card hud-interactive"
          onPointerEnter={() => setIsHovered(true)}
          onPointerLeave={() => setIsHovered(false)}
        >
          <div className="status-main">
            <div
              className={`status-icon-wrap ${
                state.phase === 'done' ? 'is-done' : state.phase === 'error' ? 'is-error' : ''
              }`}
            >
              {state.phase === 'done' ? (
                <Check size={16} strokeWidth={2.5} />
              ) : state.phase === 'error' ? (
                <AlertCircle size={16} strokeWidth={2.2} />
              ) : (
                <Loader2 size={16} strokeWidth={2.2} className="spin" />
              )}
            </div>

            <div className="status-copy">
              <div className="status-title">{state.statusText || 'Working...'}</div>
              <div className="status-sub">
                {state.currentStep || state.lastTranscript || `${providerMeta.short} · ${state.model}`}
              </div>
            </div>

            <div className="status-controls">
              {(state.phase === 'acting' || state.phase === 'transcribing') && (
                <button
                  type="button"
                  className="stop-chip"
                  title="Emergency stop (Esc ×2)"
                  onClick={() => send('emergency_stop')}
                >
                  <Square size={10} fill="currentColor" />
                  <span>Stop</span>
                </button>
              )}

              <button
                type="button"
                className="pill-ghost-btn"
                title={timelineOpen ? 'Hide activity details' : 'Show activity details'}
                onClick={() => setTimelineOpen((v) => !v)}
              >
                {timelineOpen ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
              </button>

              {(state.phase === 'done' || state.phase === 'error') && (
                <button
                  type="button"
                  className="pill-ghost-btn"
                  title="Dismiss"
                  onClick={() => {
                    setTimelineOpen(false);
                    send('dismiss_status');
                  }}
                >
                  <X size={14} />
                </button>
              )}
            </div>
          </div>

          {timelineOpen && recentFeed.length > 0 && (
            <div className="status-timeline">
              {recentFeed.map((entry) => (
                <div key={entry.id} className={`timeline-row is-${entry.kind}`}>
                  <span className="timeline-ts">{entry.ts}</span>
                  <span className="timeline-text">{entry.text}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ---- 4. LISTENING VOICE-REACTIVE CAPSULE ---- */}
      {state.phase === 'listening' && (
        <div
          className="listening-pill hud-interactive"
          role="status"
          aria-live="polite"
          onPointerEnter={() => setIsHovered(true)}
          onPointerLeave={() => setIsHovered(false)}
        >
          <div className="rec-dot-wrap">
            <span className="rec-dot" />
            <span className="rec-timer">{formatTimer(elapsedSec)}</span>
          </div>

          <WaveformCanvas levels={audio.levels} active={true} width={156} height={24} />

          <div className="listening-actions">
            <button
              type="button"
              className="pill-ghost-btn"
              title="Cancel recording"
              onClick={() => send('cancel_mic')}
            >
              <X size={15} strokeWidth={2.2} />
            </button>
            <button
              type="button"
              className="send-circle-btn"
              title="Finish & Send"
              onClick={() => send('ptt_stop')}
            >
              <ArrowUp size={15} strokeWidth={2.3} />
            </button>
          </div>
        </div>
      )}

      {/* ---- 5. COMPACT IDLE PILL ---- */}
      {state.phase !== 'listening' && state.phase !== 'safety' && !showStatusCard && (
        <div
          className={`idle-pill hud-interactive ${hideIdlePill ? 'is-hidden' : ''}`}
          onPointerEnter={() => setIsHovered(true)}
          onPointerLeave={() => setIsHovered(false)}
        >
          <div
            className="pill-drag-handle"
            title="Drag to move · Double-click to recenter"
            onPointerDown={handleDragStart}
            onPointerMove={handleDragMove}
            onPointerUp={handleDragEnd}
            onDoubleClick={() => window.bungee?.recenterHud()}
          >
            <BrandMark size={24} radius={7} />
            <span
              className="provider-dot"
              style={{ background: providerMeta.colorVar }}
              title={`Active: ${providerMeta.label} (${state.model})`}
            />
          </div>

          <button
            type="button"
            className="pill-trigger"
            onClick={() => setPaletteOpen((v) => !v)}
            title="Click to type a command (Ctrl+Shift+K)"
          >
            <span className="kbd-chip">{hotkeyLabel}</span>
            {state.dryRun && <span className="dry-tag">Dry</span>}
          </button>

          <button
            type="button"
            className="pill-mic-btn"
            title={`Click to talk (or hold ${hotkeyLabel})`}
            onClick={() => send('toggle_mic')}
          >
            <Mic size={13} strokeWidth={2.3} />
          </button>

          <button
            type="button"
            className="pill-ghost-btn"
            title="Control Panel & Settings"
            onClick={() => window.bungee?.openSettings('overview')}
          >
            <SlidersHorizontal size={13} strokeWidth={2} />
          </button>
        </div>
      )}
    </div>
  );
};

import React, { useEffect, useState } from 'react';
import {
  Check,
  ChevronDown,
  ChevronRight,
  Command,
  Cpu,
  ExternalLink,
  Eye,
  EyeOff,
  Home,
  Maximize2,
  Mic,
  Minus,
  Monitor,
  Moon,
  Palette,
  Power,
  RefreshCw,
  Shield,
  Sparkles,
  Sun,
  Terminal,
  Trash2,
  X,
} from 'lucide-react';
import { useBungee } from '../hooks/useBungee';
import { PROVIDER_META, ProviderId, ThemePref } from '../types';
import { BrandMark } from './BrandMark';
import '../styles/settings.css';

type TabId = 'overview' | 'providers' | 'voice' | 'safety' | 'appearance';

const WHISPER_MODELS: Array<{ id: 'tiny.en' | 'base.en' | 'small.en' | 'base'; label: string; note: string }> = [
  { id: 'tiny.en', label: 'tiny.en', note: 'Fastest (~150ms), English only' },
  { id: 'base.en', label: 'base.en', note: 'Balanced default (~350ms), English' },
  { id: 'small.en', label: 'small.en', note: 'Higher accuracy (~750ms), English' },
  { id: 'base', label: 'base', note: 'Multilingual speech recognition' },
];

export const SettingsApp: React.FC = () => {
  const { state, logs, send } = useBungee();
  const [tab, setTab] = useState<TabId>('overview');
  const [expandedProvider, setExpandedProvider] = useState<ProviderId | null>('gemini');
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [showKey, setShowKey] = useState<Record<string, boolean>>({});
  const [ollamaDraft, setOllamaDraft] = useState(state.ollamaUrl || 'http://127.0.0.1:11434');
  const [savedNotice, setSavedNotice] = useState<string>('');
  const [systemDark, setSystemDark] = useState<boolean>(() =>
    window.matchMedia('(prefers-color-scheme: dark)').matches
  );

  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (e: MediaQueryListEvent) => setSystemDark(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    setOllamaDraft(state.ollamaUrl || 'http://127.0.0.1:11434');
  }, [state.ollamaUrl]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const initial = params.get('tab');
    if (initial === 'onboarding' || initial === 'providers') {
      setTab('providers');
    }
    return window.bungee?.onNavigateTab((next) => {
      if (next === 'onboarding') setTab('providers');
      else if (['overview', 'providers', 'voice', 'safety', 'appearance'].includes(next)) {
        setTab(next as TabId);
      }
    });
  }, []);

  const flashSaved = (label: string) => {
    setSavedNotice(label);
    setTimeout(() => setSavedNotice(''), 2200);
  };

  const activeMeta = PROVIDER_META[state.backend] || PROVIDER_META.gemini;

  const navItems: Array<{ id: TabId; label: string; icon: React.ReactNode }> = [
    { id: 'overview', label: 'Overview', icon: <Home size={15} strokeWidth={2} /> },
    { id: 'providers', label: 'Providers', icon: <Cpu size={15} strokeWidth={2} /> },
    { id: 'voice', label: 'Voice & Hotkeys', icon: <Mic size={15} strokeWidth={2} /> },
    { id: 'safety', label: 'Safety & Activity', icon: <Shield size={15} strokeWidth={2} /> },
    { id: 'appearance', label: 'Appearance & HUD', icon: <Palette size={15} strokeWidth={2} /> },
  ];

  const renderToggle = (checked: boolean, onToggle: () => void, label: string) => (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={`switch-btn ${checked ? 'is-on' : ''}`}
      onClick={onToggle}
    >
      <span className="switch-thumb" />
    </button>
  );

  return (
    <div className="app-frame">
      {/* ---- SIDEBAR ---- */}
      <aside className="sidebar">
        <div className="sidebar-drag-top">
          <BrandMark size={26} radius={8} />
          <span className="sidebar-wordmark">bungee</span>
          <span className="sidebar-version">v0.3</span>
        </div>

        <nav className="sidebar-nav" aria-label="Control panel navigation">
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${tab === item.id ? 'is-active' : ''}`}
              onClick={() => setTab(item.id)}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-status-box">
            <div className="sidebar-status-row">
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <span
                  className="provider-dot"
                  style={{ background: activeMeta.colorVar }}
                />
                {activeMeta.label}
              </span>
              <span className={`status-tag ${state.dryRun ? 'is-muted' : 'is-ready'}`}>
                {state.dryRun ? 'Dry-run' : 'Live'}
              </span>
            </div>
            <div className="sidebar-status-sub">{state.model || 'Default model'}</div>
          </div>

          <button
            type="button"
            className="quit-btn"
            onClick={() => window.bungee?.quitApp()}
          >
            <Power size={14} />
            <span>Quit Bungee</span>
          </button>
        </div>
      </aside>

      {/* ---- MAIN PANEL ---- */}
      <div className="main-col">
        <header className="titlebar">
          <div className="window-controls">
            <button
              type="button"
              className="win-btn"
              title="Minimize"
              onClick={() => window.bungee?.minimizeWindow()}
            >
              <Minus size={14} />
            </button>
            <button
              type="button"
              className="win-btn"
              title="Maximize"
              onClick={() => window.bungee?.toggleMaximizeWindow()}
            >
              <Maximize2 size={12} />
            </button>
            <button
              type="button"
              className="win-btn is-close"
              title="Hide to system tray"
              onClick={() => window.bungee?.closeWindow()}
            >
              <X size={14} />
            </button>
          </div>
        </header>

        <main className="content-scroll">
          <div className="content-inner">
            {/* First-run gentle completion strip */}
            {!state.onboardingDone && (
              <div className="onboarding-banner">
                <div className="row-info">
                  <div className="row-title">
                    <Sparkles size={15} style={{ color: 'var(--accent)' }} />
                    Finish quick setup
                  </div>
                  <div className="row-sub">
                    Connect a provider below, then launch Bungee into the floating pill.
                  </div>
                </div>
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => {
                    send('finish_onboarding', { backend: state.backend, dryRun: state.dryRun });
                    window.bungee?.closeWindow();
                  }}
                >
                  Start using Bungee
                </button>
              </div>
            )}

            {/* ============ 1. OVERVIEW ============ */}
            {tab === 'overview' && (
              <>
                <div className="page-header">
                  <h1 className="page-title">Talk. Click. Done.</h1>
                  <p className="page-desc">
                    Bungee runs quietly in your floating pill and system tray. Hold your push-to-talk
                    hotkey anywhere on Windows to act across apps with offline Whisper transcription.
                  </p>
                </div>

                <div className="section-block">
                  <div className="section-heading">System readiness</div>
                  <div className="panel-list">
                    <div className="panel-row">
                      <div className="row-info">
                        <div className="row-title">Microphone</div>
                        <div className="row-sub">Audio stays 100% local on your machine</div>
                      </div>
                      <div className="row-meta">{state.hw.mic}</div>
                    </div>
                    <div className="panel-row">
                      <div className="row-info">
                        <div className="row-title">Display capture</div>
                        <div className="row-sub">DPI-aware screen & Windows UI tree</div>
                      </div>
                      <div className="row-meta">{state.hw.screen}</div>
                    </div>
                    <div className="panel-row">
                      <div className="row-info">
                        <div className="row-title">Local Whisper STT</div>
                        <div className="row-sub">Model: {state.whisperModel}</div>
                      </div>
                      <span className={`status-tag ${state.whisperReady ? 'is-ready' : 'is-muted'}`}>
                        {state.whisperReady ? 'Ready' : 'Loading...'}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="section-block">
                  <div className="section-heading">Essential controls</div>
                  <div className="shortcut-grid">
                    <div className="shortcut-card">
                      <div className="shortcut-keys">
                        {state.hotkey === 'right_alt' ? 'Hold Right Alt' : 'Hold Ctrl + Space'}
                      </div>
                      <div className="shortcut-label">Speak a command, release to execute</div>
                    </div>
                    <div className="shortcut-card">
                      <div className="shortcut-keys">Ctrl + Shift + K</div>
                      <div className="shortcut-label">Open floating command palette</div>
                    </div>
                    <div className="shortcut-card">
                      <div className="shortcut-keys">Esc × 2</div>
                      <div className="shortcut-label">Instant emergency stop anytime</div>
                    </div>
                    <div className="shortcut-card">
                      <div className="shortcut-keys">"Switch to Claude"</div>
                      <div className="shortcut-label">Change AI provider live by voice</div>
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', gap: 10 }}>
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={() => setTab('providers')}
                  >
                    Configure providers
                  </button>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => send('probe_hardware')}
                  >
                    <RefreshCw size={13} />
                    Recheck hardware
                  </button>
                </div>
              </>
            )}

            {/* ============ 2. PROVIDERS ============ */}
            {tab === 'providers' && (
              <>
                <div className="page-header">
                  <h1 className="page-title">AI Providers</h1>
                  <p className="page-desc">
                    Connect one or more providers using your existing CLI subscriptions, API keys, or
                    local Ollama. Click any provider to configure it.
                  </p>
                </div>

                {savedNotice && (
                  <div
                    role="status"
                    style={{
                      fontSize: 12.5,
                      fontWeight: 500,
                      color: 'var(--status-live)',
                      background: 'var(--status-live-bg)',
                      padding: '8px 12px',
                      borderRadius: 10,
                    }}
                  >
                    {savedNotice}
                  </div>
                )}

                <div className="panel-list">
                  {(['gemini', 'claude', 'openai', 'ollama'] as ProviderId[]).map((pid) => {
                    const meta = PROVIDER_META[pid];
                    const isOpen = expandedProvider === pid;
                    const isActive = state.backend === pid;
                    const isReady = state.providersReady[pid];

                    return (
                      <div key={pid} className="provider-item">
                        <button
                          type="button"
                          className="provider-header"
                          aria-expanded={isOpen}
                          onClick={() => setExpandedProvider(isOpen ? null : pid)}
                        >
                          <div className="provider-header-left">
                            <span
                              className="provider-dot-lg"
                              style={{ background: meta.colorVar }}
                            />
                            <div className="row-info">
                              <div className="row-title">{meta.label}</div>
                              <div className="row-sub">{meta.tagline}</div>
                            </div>
                          </div>

                          <div className="provider-header-right">
                            {isActive && <span className="status-tag is-active">Active</span>}
                            <span className={`status-tag ${isReady ? 'is-ready' : 'is-muted'}`}>
                              {isReady ? 'Ready' : 'Setup'}
                            </span>
                            {isOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                          </div>
                        </button>

                        {isOpen && (
                          <div className="provider-drawer">
                            {/* GEMINI */}
                            {pid === 'gemini' && (
                              <>
                                <div className="field-row" style={{ justifyContent: 'space-between' }}>
                                  <div className="segmented">
                                    <button
                                      type="button"
                                      className={`seg-option ${state.geminiAuth === 'api_key' ? 'is-selected' : ''}`}
                                      onClick={() => send('save_provider', { provider: 'gemini', auth: 'api_key' })}
                                    >
                                      API key
                                    </button>
                                    <button
                                      type="button"
                                      className={`seg-option ${state.geminiAuth === 'cli' ? 'is-selected' : ''}`}
                                      onClick={() => send('save_provider', { provider: 'gemini', auth: 'cli' })}
                                    >
                                      Gemini CLI
                                    </button>
                                  </div>
                                  <button
                                    type="button"
                                    className="btn-link"
                                    onClick={() => send('open_url', { url: 'https://aistudio.google.com/apikey' })}
                                  >
                                    Get free key <ExternalLink size={12} />
                                  </button>
                                </div>

                                {state.geminiAuth === 'api_key' ? (
                                  <div className="field-row">
                                    <input
                                      type={showKey.gemini ? 'text' : 'password'}
                                      className="text-field"
                                      placeholder={
                                        state.hasGeminiKey
                                          ? 'Saved locally (paste new key to replace)'
                                          : 'Paste GEMINI_API_KEY'
                                      }
                                      value={keyDrafts.gemini || ''}
                                      onChange={(e) => setKeyDrafts({ ...keyDrafts, gemini: e.target.value })}
                                    />
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      title="Toggle visibility"
                                      onClick={() => setShowKey({ ...showKey, gemini: !showKey.gemini })}
                                    >
                                      {showKey.gemini ? <EyeOff size={14} /> : <Eye size={14} />}
                                    </button>
                                    <button
                                      type="button"
                                      className="btn-primary"
                                      disabled={!keyDrafts.gemini?.trim()}
                                      onClick={() => {
                                        send('save_provider', {
                                          provider: 'gemini',
                                          auth: 'api_key',
                                          apiKey: keyDrafts.gemini,
                                        });
                                        setKeyDrafts({ ...keyDrafts, gemini: '' });
                                        flashSaved('Gemini API key saved locally.');
                                      }}
                                    >
                                      Save
                                    </button>
                                  </div>
                                ) : (
                                  <div className="field-row" style={{ justifyContent: 'space-between' }}>
                                    <span className="row-sub">{state.hw.geminiCli}</span>
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      onClick={() => send('launch_gemini_login')}
                                    >
                                      <Terminal size={13} />
                                      Sign in via CLI
                                    </button>
                                  </div>
                                )}
                              </>
                            )}

                            {/* CLAUDE */}
                            {pid === 'claude' && (
                              <>
                                <div className="segmented" style={{ alignSelf: 'flex-start' }}>
                                  <button
                                    type="button"
                                    className={`seg-option ${state.claudeAuth === 'subscription' ? 'is-selected' : ''}`}
                                    onClick={() => send('save_provider', { provider: 'claude', auth: 'subscription' })}
                                  >
                                    Claude CLI subscription
                                  </button>
                                  <button
                                    type="button"
                                    className={`seg-option ${state.claudeAuth === 'api_key' ? 'is-selected' : ''}`}
                                    onClick={() => send('save_provider', { provider: 'claude', auth: 'api_key' })}
                                  >
                                    API key
                                  </button>
                                </div>

                                {state.claudeAuth === 'subscription' ? (
                                  <div className="field-row" style={{ justifyContent: 'space-between' }}>
                                    <span className="row-sub">{state.hw.claudeCli}</span>
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      onClick={() => send('launch_claude_login')}
                                    >
                                      <Terminal size={13} />
                                      Run claude auth login
                                    </button>
                                  </div>
                                ) : (
                                  <div className="field-row">
                                    <input
                                      type={showKey.claude ? 'text' : 'password'}
                                      className="text-field"
                                      placeholder={
                                        state.hasAnthropicKey
                                          ? 'Saved locally (paste new key to replace)'
                                          : 'Paste ANTHROPIC_API_KEY'
                                      }
                                      value={keyDrafts.claude || ''}
                                      onChange={(e) => setKeyDrafts({ ...keyDrafts, claude: e.target.value })}
                                    />
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      onClick={() => setShowKey({ ...showKey, claude: !showKey.claude })}
                                    >
                                      {showKey.claude ? <EyeOff size={14} /> : <Eye size={14} />}
                                    </button>
                                    <button
                                      type="button"
                                      className="btn-primary"
                                      disabled={!keyDrafts.claude?.trim()}
                                      onClick={() => {
                                        send('save_provider', {
                                          provider: 'claude',
                                          auth: 'api_key',
                                          apiKey: keyDrafts.claude,
                                        });
                                        setKeyDrafts({ ...keyDrafts, claude: '' });
                                        flashSaved('Anthropic API key saved locally.');
                                      }}
                                    >
                                      Save
                                    </button>
                                  </div>
                                )}
                              </>
                            )}

                            {/* OPENAI */}
                            {pid === 'openai' && (
                              <>
                                <div className="segmented" style={{ alignSelf: 'flex-start' }}>
                                  <button
                                    type="button"
                                    className={`seg-option ${state.openaiAuth === 'subscription' ? 'is-selected' : ''}`}
                                    onClick={() => send('save_provider', { provider: 'openai', auth: 'subscription' })}
                                  >
                                    Codex CLI subscription
                                  </button>
                                  <button
                                    type="button"
                                    className={`seg-option ${state.openaiAuth === 'api_key' ? 'is-selected' : ''}`}
                                    onClick={() => send('save_provider', { provider: 'openai', auth: 'api_key' })}
                                  >
                                    API key
                                  </button>
                                </div>

                                {state.openaiAuth === 'subscription' ? (
                                  <div className="field-row" style={{ justifyContent: 'space-between' }}>
                                    <span className="row-sub">{state.hw.codexCli}</span>
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      onClick={() => send('launch_codex_login')}
                                    >
                                      <Terminal size={13} />
                                      Run codex login
                                    </button>
                                  </div>
                                ) : (
                                  <div className="field-row">
                                    <input
                                      type={showKey.openai ? 'text' : 'password'}
                                      className="text-field"
                                      placeholder={
                                        state.hasOpenaiKey
                                          ? 'Saved locally (paste new key to replace)'
                                          : 'Paste OPENAI_API_KEY'
                                      }
                                      value={keyDrafts.openai || ''}
                                      onChange={(e) => setKeyDrafts({ ...keyDrafts, openai: e.target.value })}
                                    />
                                    <button
                                      type="button"
                                      className="btn-secondary"
                                      onClick={() => setShowKey({ ...showKey, openai: !showKey.openai })}
                                    >
                                      {showKey.openai ? <EyeOff size={14} /> : <Eye size={14} />}
                                    </button>
                                    <button
                                      type="button"
                                      className="btn-primary"
                                      disabled={!keyDrafts.openai?.trim()}
                                      onClick={() => {
                                        send('save_provider', {
                                          provider: 'openai',
                                          auth: 'api_key',
                                          apiKey: keyDrafts.openai,
                                        });
                                        setKeyDrafts({ ...keyDrafts, openai: '' });
                                        flashSaved('OpenAI API key saved locally.');
                                      }}
                                    >
                                      Save
                                    </button>
                                  </div>
                                )}
                              </>
                            )}

                            {/* OLLAMA */}
                            {pid === 'ollama' && (
                              <>
                                <div className="field-row">
                                  <input
                                    type="text"
                                    className="text-field"
                                    value={ollamaDraft}
                                    onChange={(e) => setOllamaDraft(e.target.value)}
                                    placeholder="http://127.0.0.1:11434"
                                  />
                                  <button
                                    type="button"
                                    className="btn-secondary"
                                    onClick={() => {
                                      send('detect_ollama', { url: ollamaDraft });
                                      flashSaved('Scanning local Ollama models...');
                                    }}
                                  >
                                    Detect models
                                  </button>
                                </div>
                                <div className="row-sub">{state.hw.ollama}</div>
                              </>
                            )}

                            {/* Active Provider Model Picker + Set Active */}
                            <div
                              className="field-row"
                              style={{ justifyContent: 'space-between', paddingTop: 4 }}
                            >
                              {isActive && state.models.length > 0 ? (
                                <div className="model-chips">
                                  {state.models.map((m) => (
                                    <button
                                      key={m}
                                      type="button"
                                      className={`model-pill ${state.model === m ? 'is-selected' : ''}`}
                                      onClick={() => send('select_model', { model: m })}
                                    >
                                      {m}
                                    </button>
                                  ))}
                                </div>
                              ) : (
                                <span className="row-sub">
                                  {isActive ? 'Using default model' : `Switch active engine to ${meta.label}`}
                                </span>
                              )}

                              {!isActive && (
                                <button
                                  type="button"
                                  className="btn-primary"
                                  onClick={() => send('switch_backend', { name: pid })}
                                >
                                  Use {meta.label}
                                </button>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </>
            )}

            {/* ============ 3. VOICE & HOTKEYS ============ */}
            {tab === 'voice' && (
              <>
                <div className="page-header">
                  <h1 className="page-title">Voice & Hotkeys</h1>
                  <p className="page-desc">
                    Customize your global push-to-talk shortcut and offline speech recognition engine.
                  </p>
                </div>

                <div className="section-block">
                  <div className="section-heading">Push-to-talk hotkey</div>
                  <div className="choice-grid">
                    <button
                      type="button"
                      className={`choice-card ${state.hotkey === 'ctrl+space' ? 'is-selected' : ''}`}
                      onClick={() => send('set_setting', { key: 'hotkey', value: 'ctrl+space' })}
                    >
                      <div className="choice-title">
                        <Command size={14} /> Ctrl + Space
                        {state.hotkey === 'ctrl+space' && <Check size={14} style={{ color: 'var(--accent)' }} />}
                      </div>
                      <div className="choice-sub">Hold to speak, release to send</div>
                    </button>
                    <button
                      type="button"
                      className={`choice-card ${state.hotkey === 'right_alt' ? 'is-selected' : ''}`}
                      onClick={() => send('set_setting', { key: 'hotkey', value: 'right_alt' })}
                    >
                      <div className="choice-title">
                        <Command size={14} /> Right Alt
                        {state.hotkey === 'right_alt' && <Check size={14} style={{ color: 'var(--accent)' }} />}
                      </div>
                      <div className="choice-sub">Single-key thumb hold for dictation</div>
                    </button>
                  </div>
                </div>

                <div className="section-block">
                  <div className="section-heading">Offline Whisper model</div>
                  <div className="choice-grid">
                    {WHISPER_MODELS.map((wm) => (
                      <button
                        key={wm.id}
                        type="button"
                        className={`choice-card ${state.whisperModel === wm.id ? 'is-selected' : ''}`}
                        onClick={() => send('set_setting', { key: 'whisperModel', value: wm.id })}
                      >
                        <div className="choice-title">
                          <span style={{ fontFamily: 'var(--font-mono)' }}>{wm.label}</span>
                          {state.whisperModel === wm.id && <Check size={14} style={{ color: 'var(--accent)' }} />}
                        </div>
                        <div className="choice-sub">{wm.note}</div>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="panel-list">
                  <div className="panel-row">
                    <div className="row-info">
                      <div className="row-title">Spoken confirmations</div>
                      <div className="row-sub">Read Bungee completion replies aloud via Windows TTS</div>
                    </div>
                    {renderToggle(
                      state.speakReplies,
                      () => send('set_setting', { key: 'speakReplies', value: !state.speakReplies }),
                      'Toggle spoken confirmations'
                    )}
                  </div>
                </div>
              </>
            )}

            {/* ============ 4. SAFETY & ACTIVITY ============ */}
            {tab === 'safety' && (
              <>
                <div className="page-header">
                  <h1 className="page-title">Safety & Activity</h1>
                  <p className="page-desc">
                    Control how cautiously Bungee acts on your desktop and inspect recent session steps.
                  </p>
                </div>

                <div className="panel-list">
                  <div className="panel-row">
                    <div className="row-info">
                      <div className="row-title">Dry-run mode</div>
                      <div className="row-sub">
                        Observe the screen and plan actions without actually clicking or typing
                      </div>
                    </div>
                    {renderToggle(
                      state.dryRun,
                      () => send('set_setting', { key: 'dryRun', value: !state.dryRun }),
                      'Toggle dry-run mode'
                    )}
                  </div>

                  <div className="panel-row">
                    <div className="row-info">
                      <div className="row-title">Confirm risky actions</div>
                      <div className="row-sub">
                        Pause for your approval before sends, deletes, payments, passwords, or Alt+F4
                      </div>
                    </div>
                    {renderToggle(
                      state.confirmRisky,
                      () => send('set_setting', { key: 'confirmRisky', value: !state.confirmRisky }),
                      'Toggle confirm risky actions'
                    )}
                  </div>
                </div>

                <div className="section-block">
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                    }}
                  >
                    <div className="section-heading">
                      Session activity ({state.historyCount} turns remembered)
                    </div>
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ height: 28, fontSize: 11.5 }}
                      onClick={() => send('clear_history')}
                    >
                      <Trash2 size={12} />
                      Clear history
                    </button>
                  </div>

                  <div className="activity-feed">
                    {logs.length === 0 ? (
                      <div className="activity-empty">
                        No actions recorded yet. Hold {state.hotkey === 'right_alt' ? 'Right Alt' : 'Ctrl+Space'} to try a command.
                      </div>
                    ) : (
                      logs.slice(-30).map((entry) => (
                        <div key={entry.id} className={`timeline-row is-${entry.kind}`}>
                          <span className="timeline-ts">{entry.ts}</span>
                          <span className="timeline-text">{entry.text}</span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </>
            )}

            {/* ============ 5. APPEARANCE & HUD ============ */}
            {tab === 'appearance' && (
              <>
                <div className="page-header">
                  <h1 className="page-title">Appearance & HUD</h1>
                  <p className="page-desc">
                    Tune Bungee's Refract theme and floating pill behavior to stay effortless and out
                    of your way.
                  </p>
                </div>

                <div className="section-block">
                  <div className="section-heading">Theme</div>
                  <div className="choice-grid cols-3">
                    {(
                      [
                        {
                          id: 'system',
                          label: 'System',
                          sub: `Currently ${systemDark ? 'Twilight' : 'Daylight'}`,
                          icon: <Monitor size={14} />,
                        },
                        {
                          id: 'daylight',
                          label: 'Daylight',
                          sub: 'Crisp Refract light',
                          icon: <Sun size={14} />,
                        },
                        {
                          id: 'twilight',
                          label: 'Twilight',
                          sub: 'Deep midnight glass',
                          icon: <Moon size={14} />,
                        },
                      ] as Array<{ id: ThemePref; label: string; sub: string; icon: React.ReactNode }>
                    ).map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        className={`choice-card ${state.theme === opt.id ? 'is-selected' : ''}`}
                        onClick={() => send('set_setting', { key: 'theme', value: opt.id })}
                      >
                        <div className="choice-title">
                          {opt.icon}
                          <span>{opt.label}</span>
                        </div>
                        <div className="choice-sub">{opt.sub}</div>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="panel-list">
                  <div className="panel-row">
                    <div className="row-info">
                      <div className="row-title">Auto-hide floating pill when idle</div>
                      <div className="row-sub">
                        Keep the screen completely clear until you press your hotkey or open the palette
                      </div>
                    </div>
                    {renderToggle(
                      state.autoHide,
                      () => send('set_setting', { key: 'autoHide', value: !state.autoHide }),
                      'Toggle auto-hide floating pill'
                    )}
                  </div>

                  <div className="panel-row">
                    <div className="row-info">
                      <div className="row-title">Floating pill position</div>
                      <div className="row-sub">
                        Drag the pill by its Bungee emblem anytime, or snap it back to bottom-center
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn-secondary"
                      onClick={() => window.bungee?.recenterHud()}
                    >
                      Recenter pill
                    </button>
                  </div>
                </div>
              </>
            )}
          </div>
        </main>
      </div>
    </div>
  );
};

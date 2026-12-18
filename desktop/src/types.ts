export type ProviderId = 'gemini' | 'claude' | 'openai' | 'ollama';
export type ThemePref = 'system' | 'daylight' | 'twilight';
export type HudPhase = 'idle' | 'listening' | 'transcribing' | 'acting' | 'safety' | 'done' | 'error';

export interface SafetyRequest {
  reason: string;
  action: string;
}

export interface HardwareStatus {
  mic: string;
  screen: string;
  geminiCli: string;
  claudeCli: string;
  codexCli: string;
  ollama: string;
}

export interface BungeeState {
  phase: HudPhase;
  backend: ProviderId;
  model: string;
  models: string[];
  dryRun: boolean;
  confirmRisky: boolean;
  speakReplies: boolean;
  theme: ThemePref;
  autoHide: boolean;
  hotkey: 'ctrl+space' | 'right_alt';
  whisperModel: 'tiny.en' | 'base.en' | 'small.en' | 'base';
  whisperReady: boolean;
  whisperError: string;
  onboardingDone: boolean;
  statusText: string;
  currentStep: string;
  lastTranscript: string;
  safetyRequest: SafetyRequest | null;
  providersReady: Record<ProviderId, boolean>;
  geminiAuth: 'api_key' | 'cli';
  claudeAuth: 'subscription' | 'api_key';
  openaiAuth: 'subscription' | 'api_key';
  hasGeminiKey: boolean;
  hasAnthropicKey: boolean;
  hasOpenaiKey: boolean;
  ollamaUrl: string;
  ollamaModels: string[];
  hw: HardwareStatus;
  historyCount: number;
}

export interface LogEntry {
  id: number;
  ts: string;
  kind: 'user' | 'heard' | 'step' | 'info' | 'error';
  text: string;
}

export interface AudioLevelPacket {
  levels: number[];
  rms: number;
}

export interface BungeeApi {
  bootstrap: () => Promise<{ state: BungeeState | null; logs: LogEntry[] }>;
  sendCommand: (cmd: string, args?: Record<string, unknown>) => void;
  onState: (cb: (state: BungeeState) => void) => () => void;
  onAudioLevel: (cb: (pkt: AudioLevelPacket) => void) => () => void;
  onLog: (cb: (entry: LogEntry) => void) => () => void;
  onTogglePalette: (cb: (open: boolean) => void) => () => void;
  onNavigateTab: (cb: (tab: string) => void) => () => void;
  onHudBlurred: (cb: () => void) => () => void;
  setHudLayout: (layout: { mode: string; hidden: boolean }) => void;
  focusHud: () => void;
  blurHud: () => void;
  moveHudBy: (dx: number, dy: number) => void;
  recenterHud: () => void;
  openSettings: (tab?: string) => void;
  minimizeWindow: () => void;
  toggleMaximizeWindow: () => void;
  closeWindow: () => void;
  quitApp: () => void;
}

declare global {
  interface Window {
    bungee?: BungeeApi;
  }
}

export const DEFAULT_STATE: BungeeState = {
  phase: 'idle',
  backend: 'gemini',
  model: 'gemini-3.5-flash-lite',
  models: ['gemini-3.5-flash-lite'],
  dryRun: false,
  confirmRisky: true,
  speakReplies: false,
  theme: 'system',
  autoHide: false,
  hotkey: 'ctrl+space',
  whisperModel: 'base.en',
  whisperReady: false,
  whisperError: '',
  onboardingDone: true,
  statusText: 'Ready',
  currentStep: '',
  lastTranscript: '',
  safetyRequest: null,
  providersReady: { gemini: false, claude: false, openai: false, ollama: false },
  geminiAuth: 'api_key',
  claudeAuth: 'subscription',
  openaiAuth: 'subscription',
  hasGeminiKey: false,
  hasAnthropicKey: false,
  hasOpenaiKey: false,
  ollamaUrl: 'http://127.0.0.1:11434',
  ollamaModels: [],
  hw: {
    mic: 'Checking...',
    screen: 'Checking...',
    geminiCli: 'Checking...',
    claudeCli: 'Checking...',
    codexCli: 'Checking...',
    ollama: 'Checking...',
  },
  historyCount: 0,
};

export const PROVIDER_META: Record<
  ProviderId,
  { label: string; short: string; tagline: string; colorVar: string }
> = {
  gemini: {
    label: 'Gemini',
    short: 'Gemini',
    tagline: 'Google AI Studio free-tier key or Gemini CLI',
    colorVar: 'var(--provider-gemini)',
  },
  claude: {
    label: 'Claude',
    short: 'Claude',
    tagline: 'Claude Code subscription or Anthropic API key',
    colorVar: 'var(--provider-claude)',
  },
  openai: {
    label: 'OpenAI',
    short: 'OpenAI',
    tagline: 'ChatGPT / Codex CLI subscription or OpenAI API key',
    colorVar: 'var(--provider-openai)',
  },
  ollama: {
    label: 'Ollama',
    short: 'Ollama',
    tagline: '100% private local vision models on your machine',
    colorVar: 'var(--provider-ollama)',
  },
};

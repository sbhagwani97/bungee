import React from 'react';
import { HudApp } from './components/HudApp';
import { SettingsApp } from './components/SettingsApp';

export const App: React.FC = () => {
  const params = new URLSearchParams(window.location.search);
  const mode = params.get('window');

  if (mode === 'settings') {
    return <SettingsApp />;
  }
  return <HudApp />;
};

export default App;

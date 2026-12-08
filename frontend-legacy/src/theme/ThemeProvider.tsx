import React, { createContext, useContext, useLayoutEffect, useMemo, useState } from 'react';
import CssBaseline from '@mui/material/CssBaseline';
import IconButton from '@mui/material/IconButton';
import DarkMode from '@mui/icons-material/DarkMode';
import LightMode from '@mui/icons-material/LightMode';
import { ThemeProvider as MuiThemeProvider } from '@mui/material/styles';
import { useI18n } from '../i18n';
import { createAppTheme } from './createAppTheme';
import { applyThemeVariables } from './cssVariables';
import {
  DEFAULT_CUSTOM_PALETTE,
  THEME_MODE_KEY,
  THEME_PALETTE_KEY,
  THEME_PRESET_KEY,
  isThemeMode,
  isThemePalette,
  isThemePreset,
  normalizePalette,
  paletteForPreset,
} from './presets';
import type { QuantAgentThemeContext, ThemeMode, ThemePalette, ThemePreset } from './types';

const ThemeContext = createContext<QuantAgentThemeContext | null>(null);

function initialMode(): ThemeMode {
  const stored = window.localStorage.getItem(THEME_MODE_KEY);
  if (isThemeMode(stored)) return stored;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function initialPreset(): ThemePreset {
  const stored = window.localStorage.getItem(THEME_PRESET_KEY);
  return isThemePreset(stored) ? stored : 'quantagent';
}

function initialPalette(): ThemePalette {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(THEME_PALETTE_KEY) ?? 'null');
    if (isThemePalette(parsed)) return normalizePalette(parsed);
  } catch {
    return DEFAULT_CUSTOM_PALETTE;
  }
  return DEFAULT_CUSTOM_PALETTE;
}

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setThemeState] = useState<ThemeMode>(initialMode);
  const [preset, setPresetState] = useState<ThemePreset>(initialPreset);
  const [customPalette, setCustomPalette] = useState<ThemePalette>(initialPalette);
  const effectivePalette = useMemo(
    () => paletteForPreset(preset, customPalette),
    [customPalette, preset],
  );
  const muiTheme = useMemo(
    () => createAppTheme(theme, preset, effectivePalette),
    [effectivePalette, preset, theme],
  );

  useLayoutEffect(() => {
    applyThemeVariables(theme, preset, effectivePalette);
  }, [effectivePalette, preset, theme]);

  const value = useMemo<QuantAgentThemeContext>(() => ({
    theme,
    preset,
    palette: customPalette,
    toggleTheme: () => {
      setThemeState(current => {
        const next = current === 'dark' ? 'light' : 'dark';
        window.localStorage.setItem(THEME_MODE_KEY, next);
        return next;
      });
    },
    setTheme: (mode: ThemeMode) => {
      window.localStorage.setItem(THEME_MODE_KEY, mode);
      setThemeState(mode);
    },
    setPreset: (nextPreset: ThemePreset) => {
      window.localStorage.setItem(THEME_PRESET_KEY, nextPreset);
      setPresetState(nextPreset);
    },
    setPalette: (palette: ThemePalette) => {
      if (!isThemePalette(palette)) return false;
      const normalized = normalizePalette(palette);
      window.localStorage.setItem(THEME_PALETTE_KEY, JSON.stringify(normalized));
      window.localStorage.setItem(THEME_PRESET_KEY, 'custom');
      setCustomPalette(normalized);
      setPresetState('custom');
      return true;
    },
    resetTheme: () => {
      window.localStorage.removeItem(THEME_MODE_KEY);
      window.localStorage.removeItem(THEME_PRESET_KEY);
      window.localStorage.removeItem(THEME_PALETTE_KEY);
      setThemeState(initialMode());
      setPresetState('quantagent');
      setCustomPalette(DEFAULT_CUSTOM_PALETTE);
    },
  }), [customPalette, preset, theme]);

  return (
    <ThemeContext.Provider value={value}>
      <MuiThemeProvider theme={muiTheme}>
        <CssBaseline />
        {children}
      </MuiThemeProvider>
    </ThemeContext.Provider>
  );
}

export function useTheme() {
  const context = useContext(ThemeContext);
  if (!context) throw new Error('useTheme must be used within ThemeProvider');
  return context;
}

export function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  const { t } = useI18n();
  const isDark = theme === 'dark';

  return (
    <IconButton
      type="button"
      className="qa-theme-toggle"
      aria-label={isDark ? t('theme.toLight') : t('theme.toDark')}
      title={isDark ? t('theme.toLight') : t('theme.toDark')}
      onClick={toggleTheme}
      color="inherit"
      size="small"
    >
      {isDark ? <LightMode fontSize="small" /> : <DarkMode fontSize="small" />}
      <span>{isDark ? t('theme.light') : t('theme.dark')}</span>
    </IconButton>
  );
}

export type { ThemeMode, ThemePalette, ThemePreset };

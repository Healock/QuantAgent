import type { ThemeMode, ThemePalette, ThemePreset, ThemePresetDefinition } from './types';

export const THEME_MODE_KEY = 'quantagent.theme';
export const THEME_PRESET_KEY = 'quantagent.themePreset';
export const THEME_PALETTE_KEY = 'quantagent.palette';

export const FIXED_TRADING_COLORS = {
  positive: { light: '#187f5c', dark: '#43c693' },
  negative: { light: '#c74444', dark: '#ef756c' },
  warning: { light: '#a86d19', dark: '#e3b05a' },
  information: { light: '#266cb3', dark: '#72b5ff' },
};

export const THEME_PRESETS: ThemePresetDefinition[] = [
  {
    id: 'quantagent',
    nameKey: 'theme.preset.quantagent',
    descriptionKey: 'theme.preset.quantagentDesc',
    palette: {
      light: { brand: '#ea5252', accent: '#9c6ade' },
      dark: { brand: '#e05252', accent: '#a07be0' },
    },
  },
  {
    id: 'neumorphism',
    nameKey: 'theme.preset.neumorphism',
    descriptionKey: 'theme.preset.neumorphismDesc',
    palette: {
      light: { brand: '#257c69', accent: '#306da9' },
      dark: { brand: '#4fc39c', accent: '#72b5ff' },
    },
  },
];

export const DEFAULT_CUSTOM_PALETTE: ThemePalette = {
  light: { brand: '#7e57c2', accent: '#26a69a' },
  dark: { brand: '#9575cd', accent: '#4db6ac' },
};

export function isThemeMode(value: string | null): value is ThemeMode {
  return value === 'light' || value === 'dark';
}

export function isThemePreset(value: string | null): value is ThemePreset {
  return value === 'quantagent' || value === 'neumorphism' || value === 'custom';
}

export function isHexColor(value: string): boolean {
  return /^#[0-9a-fA-F]{6}$/.test(value.trim());
}

export function isThemePalette(value: unknown): value is ThemePalette {
  if (!value || typeof value !== 'object') return false;
  const candidate = value as ThemePalette;
  return Boolean(
    candidate.light
      && candidate.dark
      && isHexColor(candidate.light.brand)
      && isHexColor(candidate.light.accent)
      && isHexColor(candidate.dark.brand)
      && isHexColor(candidate.dark.accent),
  );
}

export function normalizeHex(value: string): string {
  const trimmed = value.trim();
  if (!trimmed.startsWith('#')) return `#${trimmed}`.toLowerCase();
  return trimmed.toLowerCase();
}

export function normalizePalette(palette: ThemePalette): ThemePalette {
  return {
    light: {
      brand: normalizeHex(palette.light.brand),
      accent: normalizeHex(palette.light.accent),
    },
    dark: {
      brand: normalizeHex(palette.dark.brand),
      accent: normalizeHex(palette.dark.accent),
    },
  };
}

export function paletteForPreset(preset: ThemePreset, customPalette: ThemePalette): ThemePalette {
  if (preset === 'custom') return customPalette;
  return THEME_PRESETS.find(item => item.id === preset)?.palette ?? THEME_PRESETS[0].palette;
}

export type ThemeMode = 'light' | 'dark';
export type ThemePreset = 'quantagent' | 'neumorphism' | 'custom';

export type PaletteSide = {
  brand: string;
  accent: string;
};

export type ThemePalette = {
  light: PaletteSide;
  dark: PaletteSide;
};

export type ThemePresetDefinition = {
  id: Exclude<ThemePreset, 'custom'>;
  nameKey: string;
  descriptionKey: string;
  palette: ThemePalette;
};

export type QuantAgentThemeContext = {
  theme: ThemeMode;
  preset: ThemePreset;
  palette: ThemePalette;
  toggleTheme: () => void;
  setTheme: (mode: ThemeMode) => void;
  setPreset: (preset: ThemePreset) => void;
  setPalette: (palette: ThemePalette) => boolean;
  resetTheme: () => void;
};

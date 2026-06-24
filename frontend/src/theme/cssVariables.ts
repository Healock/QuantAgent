import type { ThemeMode, ThemePalette, ThemePreset } from './types';
import { FIXED_TRADING_COLORS } from './presets';

const nekroSurfaces = {
  light: {
    bg: '#f3f5fa',
    page: '#f3f5fa',
    panel: 'rgba(255, 255, 255, 0.84)',
    inset: 'rgba(239, 232, 242, 0.72)',
    input: 'rgba(255, 255, 255, 0.9)',
    text: '#172033',
    sub: '#657084',
    line: 'rgba(23, 32, 51, 0.11)',
    overlay: 'rgba(18, 23, 35, 0.28)',
    chart: '#f8f3f6',
    terminalBg: '#16181f',
    terminalRow: '#20232d',
    terminalText: '#f6dede',
    terminalMuted: '#a8afc0',
    shadowLight: 'rgba(255, 255, 255, 0.72)',
    shadowDark: 'rgba(33, 40, 58, 0.18)',
    sidebarBg: 'rgba(22, 24, 31, 0.94)',
    sidebarText: 'rgba(247, 239, 241, 0.86)',
    sidebarMuted: 'rgba(247, 239, 241, 0.58)',
    topbarBg: 'rgba(255, 255, 255, 0.72)',
    topbarText: '#172033',
    cardBorder: 'rgba(116, 72, 92, 0.15)',
    panelShadow: '0 18px 48px rgba(32, 38, 54, 0.13)',
    softShadow: '0 10px 28px rgba(32, 38, 54, 0.1)',
    glowShadow: '0 0 0 1px rgba(234, 82, 82, 0.16), 0 18px 44px rgba(156, 106, 222, 0.14)',
  },
  dark: {
    bg: '#111217',
    page: '#111217',
    panel: 'rgba(36, 34, 42, 0.82)',
    inset: 'rgba(18, 17, 23, 0.72)',
    input: 'rgba(21, 21, 28, 0.86)',
    text: '#f2eef3',
    sub: '#aaa3b5',
    line: 'rgba(246, 239, 244, 0.11)',
    overlay: 'rgba(8, 8, 12, 0.72)',
    chart: '#17151e',
    terminalBg: '#0c0d12',
    terminalRow: '#171821',
    terminalText: '#f1d9dc',
    terminalMuted: '#928ba0',
    shadowLight: 'rgba(255, 255, 255, 0.05)',
    shadowDark: 'rgba(0, 0, 0, 0.42)',
    sidebarBg: 'rgba(20, 21, 28, 0.94)',
    sidebarText: 'rgba(248, 241, 244, 0.88)',
    sidebarMuted: 'rgba(248, 241, 244, 0.56)',
    topbarBg: 'rgba(19, 20, 27, 0.76)',
    topbarText: '#f2eef3',
    cardBorder: 'rgba(255, 255, 255, 0.1)',
    panelShadow: '0 20px 54px rgba(0, 0, 0, 0.32)',
    softShadow: '0 12px 34px rgba(0, 0, 0, 0.24)',
    glowShadow: '0 0 0 1px rgba(224, 82, 82, 0.2), 0 18px 46px rgba(160, 123, 224, 0.16)',
  },
};

const neumorphismSurfaces = {
  light: {
    bg: '#eef2f8',
    page: '#eef2f8',
    panel: 'rgba(255, 255, 255, 0.78)',
    inset: 'rgba(219, 227, 239, 0.72)',
    input: 'rgba(255, 255, 255, 0.86)',
    text: '#1e293b',
    sub: '#66758c',
    line: 'rgba(36, 48, 71, 0.1)',
    overlay: 'rgba(229, 235, 243, 0.82)',
    chart: '#edf2f8',
    terminalBg: '#f4f7fb',
    terminalRow: '#eaf0f7',
    terminalText: '#1e293b',
    terminalMuted: '#66758c',
    shadowLight: 'rgba(255, 255, 255, 0.9)',
    shadowDark: 'rgba(163, 177, 198, 0.5)',
    sidebarBg: 'rgba(255, 255, 255, 0.74)',
    sidebarText: '#1e293b',
    sidebarMuted: '#66758c',
    topbarBg: 'linear-gradient(90deg, rgba(37, 124, 105, 0.76), rgba(48, 109, 169, 0.62))',
    topbarText: '#ffffff',
    cardBorder: 'rgba(36, 48, 71, 0.08)',
    panelShadow: '-8px -8px 18px rgba(255, 255, 255, 0.9), 8px 8px 18px rgba(163, 177, 198, 0.5)',
    softShadow: '-4px -4px 10px rgba(255, 255, 255, 0.9), 4px 4px 10px rgba(163, 177, 198, 0.5)',
    glowShadow: '-8px -8px 18px rgba(255, 255, 255, 0.9), 8px 8px 18px rgba(163, 177, 198, 0.5)',
  },
  dark: {
    bg: '#101827',
    page: '#101827',
    panel: 'rgba(21, 31, 48, 0.86)',
    inset: 'rgba(9, 15, 25, 0.72)',
    input: 'rgba(12, 20, 32, 0.92)',
    text: '#e3eaf4',
    sub: '#91a1b8',
    line: 'rgba(219, 228, 242, 0.1)',
    overlay: 'rgba(10, 15, 24, 0.8)',
    chart: '#0f1826',
    terminalBg: '#070d16',
    terminalRow: '#0e1725',
    terminalText: '#c7efe2',
    terminalMuted: '#7c8da6',
    shadowLight: 'rgba(39, 52, 72, 0.5)',
    shadowDark: 'rgba(2, 8, 16, 0.58)',
    sidebarBg: 'rgba(21, 31, 48, 0.9)',
    sidebarText: '#e3eaf4',
    sidebarMuted: '#91a1b8',
    topbarBg: 'linear-gradient(90deg, rgba(19, 36, 56, 0.84), rgba(27, 79, 88, 0.7))',
    topbarText: '#ffffff',
    cardBorder: 'rgba(219, 228, 242, 0.1)',
    panelShadow: '-8px -8px 18px rgba(39, 52, 72, 0.5), 8px 8px 18px rgba(2, 8, 16, 0.58)',
    softShadow: '-4px -4px 10px rgba(39, 52, 72, 0.5), 4px 4px 10px rgba(2, 8, 16, 0.58)',
    glowShadow: '-8px -8px 18px rgba(39, 52, 72, 0.5), 8px 8px 18px rgba(2, 8, 16, 0.58)',
  },
};

function setVar(name: string, value: string) {
  document.documentElement.style.setProperty(name, value);
}

export function applyThemeVariables(mode: ThemeMode, preset: ThemePreset, palette: ThemePalette) {
  const side = palette[mode];
  const surfaces = (preset === 'neumorphism' ? neumorphismSurfaces : nekroSurfaces)[mode];
  const positive = FIXED_TRADING_COLORS.positive[mode];
  const negative = FIXED_TRADING_COLORS.negative[mode];
  const warning = FIXED_TRADING_COLORS.warning[mode];
  const information = FIXED_TRADING_COLORS.information[mode];

  document.documentElement.dataset.theme = mode;
  document.documentElement.dataset.themePreset = preset;

  setVar('--qc-brand', side.brand);
  setVar('--qc-accent', side.accent);
  setVar('--brand-accent', side.accent);
  setVar('--color-primary', side.brand);
  setVar('--color-info', information);
  setVar('--color-warning', warning);
  setVar('--color-danger', negative);
  setVar('--bg-color', surfaces.bg);
  setVar('--page-bg', surfaces.page);
  setVar('--panel-bg', surfaces.panel);
  setVar('--panel-inset', surfaces.inset);
  setVar('--input-bg', surfaces.input);
  setVar('--text-main', surfaces.text);
  setVar('--text-sub', surfaces.sub);
  setVar('--line-color', surfaces.line);
  setVar('--overlay-bg', surfaces.overlay);
  setVar('--positive', positive);
  setVar('--negative', negative);
  setVar('--warning', warning);
  setVar('--information', information);
  setVar('--chart-bg', surfaces.chart);
  setVar('--qc-surface', surfaces.panel);
  setVar('--qc-surface-strong', surfaces.input);
  setVar('--qc-card-border', surfaces.cardBorder);
  setVar('--qc-panel-shadow', surfaces.panelShadow);
  setVar('--qc-soft-shadow', surfaces.softShadow);
  setVar('--qc-glow-shadow', surfaces.glowShadow);
  setVar('--qc-sidebar-bg', surfaces.sidebarBg);
  setVar('--qc-sidebar-text', surfaces.sidebarText);
  setVar('--qc-sidebar-muted', surfaces.sidebarMuted);
  setVar('--qc-topbar-bg', surfaces.topbarBg);
  setVar('--qc-topbar-text', surfaces.topbarText);
  setVar('--terminal-bg', surfaces.terminalBg);
  setVar('--terminal-row', surfaces.terminalRow);
  setVar('--terminal-text', surfaces.terminalText);
  setVar('--terminal-muted', surfaces.terminalMuted);
  setVar('--shadow-light', surfaces.shadowLight);
  setVar('--shadow-dark', surfaces.shadowDark);

  if (preset === 'neumorphism') {
    setVar('--radius-box', '24px');
    setVar('--neu-shadow', '-8px -8px 18px var(--shadow-light), 8px 8px 18px var(--shadow-dark)');
    setVar('--neu-shadow-sm', '-4px -4px 10px var(--shadow-light), 4px 4px 10px var(--shadow-dark)');
  } else {
    setVar('--radius-box', '18px');
    setVar('--neu-shadow', '0 16px 38px rgba(15, 23, 42, 0.12)');
    setVar('--neu-shadow-sm', '0 8px 22px rgba(15, 23, 42, 0.1)');
  }
}

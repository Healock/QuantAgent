import { createTheme, alpha } from '@mui/material/styles';
import type { ThemeMode, ThemePalette, ThemePreset } from './types';
import { FIXED_TRADING_COLORS } from './presets';

const fontFamily = '"Noto Sans SC", "Microsoft YaHei UI", "PingFang SC", "Hiragino Sans GB", "Segoe UI", Arial, sans-serif';

export function createAppTheme(mode: ThemeMode, preset: ThemePreset, palette: ThemePalette) {
  const colors = palette[mode];
  const isDark = mode === 'dark';
  const isNeumorphism = preset === 'neumorphism';
  const panel = isNeumorphism
    ? (isDark ? '#151f30' : '#ffffff')
    : (isDark ? '#24222a' : '#ffffff');
  const background = isNeumorphism
    ? (isDark ? '#101827' : '#eef2f8')
    : (isDark ? '#111217' : '#f3f5fa');
  const paper = isNeumorphism
    ? (isDark ? alpha('#151f30', 0.92) : alpha('#ffffff', 0.86))
    : (isDark ? alpha('#24222a', 0.84) : alpha('#ffffff', 0.86));
  const radius = isNeumorphism ? 24 : 12;
  const divider = isDark ? 'rgba(246, 239, 244, 0.11)' : 'rgba(23, 32, 51, 0.11)';

  return createTheme({
    palette: {
      mode,
      primary: { main: colors.brand },
      secondary: { main: colors.accent },
      success: { main: FIXED_TRADING_COLORS.positive[mode] },
      error: { main: FIXED_TRADING_COLORS.negative[mode] },
      warning: { main: FIXED_TRADING_COLORS.warning[mode] },
      info: { main: FIXED_TRADING_COLORS.information[mode] },
      background: {
        default: background,
        paper,
      },
      text: {
        primary: isNeumorphism ? (isDark ? '#e3eaf4' : '#1e293b') : (isDark ? '#f2eef3' : '#172033'),
        secondary: isNeumorphism ? (isDark ? '#91a1b8' : '#66758c') : (isDark ? '#aaa3b5' : '#657084'),
      },
      divider: isNeumorphism ? (isDark ? 'rgba(219, 228, 242, 0.1)' : 'rgba(36, 48, 71, 0.1)') : divider,
    },
    typography: {
      fontFamily,
      button: {
        fontWeight: 700,
        textTransform: 'none',
      },
      h4: { fontWeight: 800 },
      h5: { fontWeight: 800 },
      h6: { fontWeight: 800 },
    },
    shape: {
      borderRadius: radius,
    },
    components: {
      MuiCssBaseline: {
        styleOverrides: {
          body: {
            background,
            color: isNeumorphism ? (isDark ? '#e3eaf4' : '#1e293b') : (isDark ? '#f2eef3' : '#172033'),
            fontFamily,
          },
        },
      },
      MuiPaper: {
        defaultProps: {
          elevation: 0,
        },
        styleOverrides: {
          root: {
            backgroundImage: 'none',
            border: `1px solid ${isNeumorphism ? (isDark ? 'rgba(219, 228, 242, 0.1)' : 'rgba(36, 48, 71, 0.08)') : divider}`,
            boxShadow: isNeumorphism
              ? 'var(--neu-shadow)'
              : 'var(--qa-panel-shadow)',
            backdropFilter: isNeumorphism ? undefined : 'blur(18px)',
          },
        },
      },
      MuiButton: {
        styleOverrides: {
          root: {
            borderRadius: radius,
            fontWeight: 800,
            textTransform: 'none',
            boxShadow: 'none',
            minHeight: 38,
          },
        },
      },
      MuiDrawer: {
        styleOverrides: {
          paper: {
            background: isNeumorphism ? (isDark ? alpha(panel, 0.92) : alpha(panel, 0.86)) : 'var(--qa-sidebar-bg)',
            backdropFilter: 'blur(18px)',
            borderRight: `1px solid ${isNeumorphism ? alpha(colors.brand, isDark ? 0.16 : 0.1) : 'rgba(255, 255, 255, 0.08)'}`,
          },
        },
      },
      MuiTableCell: {
        styleOverrides: {
          root: {
            borderColor: isNeumorphism ? (isDark ? 'rgba(219, 228, 242, 0.08)' : 'rgba(36, 48, 71, 0.08)') : divider,
          },
          head: {
            fontWeight: 800,
            color: isNeumorphism ? (isDark ? '#dbe7ff' : '#334155') : (isDark ? '#f2eef3' : '#172033'),
          },
        },
      },
      MuiDialog: {
        styleOverrides: {
          paper: {
            borderRadius: radius + 4,
            background: isDark ? alpha(panel, 0.96) : alpha(panel, 0.96),
            backdropFilter: 'blur(18px)',
          },
        },
      },
    },
  });
}

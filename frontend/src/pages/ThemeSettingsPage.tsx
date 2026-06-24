import { useEffect, useState } from 'react';
import type { CSSProperties } from 'react';
import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import InputBase from '@mui/material/InputBase';
import Paper from '@mui/material/Paper';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import DarkMode from '@mui/icons-material/DarkMode';
import LightMode from '@mui/icons-material/LightMode';
import PaletteIcon from '@mui/icons-material/Palette';
import RestartAlt from '@mui/icons-material/RestartAlt';
import { HexColorPicker } from 'react-colorful';
import { useI18n } from '../i18n';
import { useTheme } from '../components/ThemeProvider';
import {
  DEFAULT_CUSTOM_PALETTE,
  THEME_PRESETS,
  isHexColor,
  normalizePalette,
} from '../theme';
import type { ThemePalette, ThemePreset } from '../theme';

function paletteToState(palette: ThemePalette) {
  return normalizePalette(palette);
}

function ThemePresetPreview({ palette, variant }: { palette: ThemePalette; variant: ThemePreset }) {
  const style = {
    '--preview-brand': palette.light.brand,
    '--preview-accent': palette.light.accent,
    '--preview-dark-brand': palette.dark.brand,
    '--preview-dark-accent': palette.dark.accent,
  } as CSSProperties;

  return (
    <span className={`qa-theme-preset__preview qa-theme-preset__preview--${variant}`} style={style} aria-hidden="true">
      <span className="qa-theme-preset__preview-sidebar">
        <i />
        <i />
        <i />
      </span>
      <span className="qa-theme-preset__preview-main">
        <span className="qa-theme-preset__preview-line" />
        <span className="qa-theme-preset__preview-panel">
          <i />
          <i />
          <i />
        </span>
      </span>
    </span>
  );
}

export default function ThemeSettingsPage() {
  const { t } = useI18n();
  const theme = useTheme();
  const [draft, setDraft] = useState<ThemePalette>(() => paletteToState(theme.palette));
  const [feedback, setFeedback] = useState<string | null>(null);

  useEffect(() => {
    setDraft(paletteToState(theme.palette));
  }, [theme.palette]);

  const setPreset = (preset: ThemePreset) => {
    setFeedback(null);
    theme.setPreset(preset);
  };

  const setDraftColor = (mode: keyof ThemePalette, field: 'brand' | 'accent', value: string) => {
    setDraft(current => ({
      ...current,
      [mode]: {
        ...current[mode],
        [field]: value.startsWith('#') || value === '' ? value : `#${value}`,
      },
    }));
  };

  const applyCustomPalette = () => {
    const normalized = paletteToState(draft);
    if (
      !isHexColor(normalized.light.brand)
      || !isHexColor(normalized.light.accent)
      || !isHexColor(normalized.dark.brand)
      || !isHexColor(normalized.dark.accent)
    ) {
      setFeedback(t('theme.palette.invalid'));
      return;
    }

    theme.setPalette(normalized);
    setFeedback(t('theme.palette.saved'));
  };

  const resetCustomPalette = () => {
    setDraft(DEFAULT_CUSTOM_PALETTE);
    setFeedback(null);
  };

  return (
    <Box className="qa-page qa-theme-settings-page">
      <Box className="qa-page-header">
        <Box>
          <Typography className="qa-page-title" variant="h4" component="h1">
            <PaletteIcon fontSize="inherit" />{t('theme.settings.title')}
          </Typography>
          <Typography className="qa-page-subtitle" color="text.secondary">
            {t('theme.settings.subtitle')}
          </Typography>
        </Box>
      </Box>

      <Paper className="qa-theme-card" sx={{ p: 3 }}>
        <Stack spacing={2}>
          <Typography variant="h6">{t('theme.mode.title')}</Typography>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
            <Button
              variant={theme.theme === 'light' ? 'contained' : 'outlined'}
              startIcon={<LightMode />}
              onClick={() => theme.setTheme('light')}
            >
              {t('theme.light')}
            </Button>
            <Button
              variant={theme.theme === 'dark' ? 'contained' : 'outlined'}
              startIcon={<DarkMode />}
              onClick={() => theme.setTheme('dark')}
            >
              {t('theme.dark')}
            </Button>
          </Stack>
        </Stack>
      </Paper>

      <Paper className="qa-theme-card" sx={{ p: 3 }}>
        <Stack spacing={2}>
          <Typography variant="h6">{t('theme.preset.title')}</Typography>
          <Box className="qa-theme-preset-grid">
            {THEME_PRESETS.map(preset => (
              <Button
                key={preset.id}
                variant={theme.preset === preset.id ? 'contained' : 'outlined'}
                className="qa-theme-preset"
                onClick={() => setPreset(preset.id)}
              >
                <ThemePresetPreview palette={preset.palette} variant={preset.id} />
                <span className="qa-theme-preset__content">
                  <strong>{t(preset.nameKey)}</strong>
                  <small>{t(preset.descriptionKey)}</small>
                </span>
              </Button>
            ))}
            <Button
              variant={theme.preset === 'custom' ? 'contained' : 'outlined'}
              className="qa-theme-preset"
              aria-label={t('theme.preset.custom')}
              onClick={() => setPreset('custom')}
            >
              <ThemePresetPreview palette={draft} variant="custom" />
              <span className="qa-theme-preset__content">
                <strong>{t('theme.preset.custom')}</strong>
                <small>{t('theme.preset.customDesc')}</small>
              </span>
            </Button>
          </Box>
        </Stack>
      </Paper>

      <Paper className="qa-theme-card" sx={{ p: 3 }}>
        <Stack spacing={2.5}>
          <Typography variant="h6">{t('theme.palette.title')}</Typography>
          {feedback && <Alert severity={feedback === t('theme.palette.saved') ? 'success' : 'error'}>{feedback}</Alert>}
          <Box className="qa-theme-custom-grid">
            <Box className="qa-theme-custom-panel">
              <Typography variant="subtitle1">{t('theme.palette.light')}</Typography>
              <label className={`qa-theme-color-field ${!isHexColor(draft.light.brand) ? 'qa-theme-color-field--error' : ''}`}>
                <span>{t('theme.palette.lightBrand')}</span>
                <InputBase
                  value={draft.light.brand}
                  onChange={event => setDraftColor('light', 'brand', event.target.value)}
                  inputProps={{ 'aria-label': t('theme.palette.lightBrand') }}
                  fullWidth
                />
              </label>
              <label className={`qa-theme-color-field ${!isHexColor(draft.light.accent) ? 'qa-theme-color-field--error' : ''}`}>
                <span>{t('theme.palette.lightAccent')}</span>
                <InputBase
                  value={draft.light.accent}
                  onChange={event => setDraftColor('light', 'accent', event.target.value)}
                  inputProps={{ 'aria-label': t('theme.palette.lightAccent') }}
                  fullWidth
                />
              </label>
              <HexColorPicker color={draft.light.brand} onChange={value => setDraftColor('light', 'brand', value)} />
            </Box>
            <Box className="qa-theme-custom-panel">
              <Typography variant="subtitle1">{t('theme.palette.dark')}</Typography>
              <label className={`qa-theme-color-field ${!isHexColor(draft.dark.brand) ? 'qa-theme-color-field--error' : ''}`}>
                <span>{t('theme.palette.darkBrand')}</span>
                <InputBase
                  value={draft.dark.brand}
                  onChange={event => setDraftColor('dark', 'brand', event.target.value)}
                  inputProps={{ 'aria-label': t('theme.palette.darkBrand') }}
                  fullWidth
                />
              </label>
              <label className={`qa-theme-color-field ${!isHexColor(draft.dark.accent) ? 'qa-theme-color-field--error' : ''}`}>
                <span>{t('theme.palette.darkAccent')}</span>
                <InputBase
                  value={draft.dark.accent}
                  onChange={event => setDraftColor('dark', 'accent', event.target.value)}
                  inputProps={{ 'aria-label': t('theme.palette.darkAccent') }}
                  fullWidth
                />
              </label>
              <HexColorPicker color={draft.dark.brand} onChange={value => setDraftColor('dark', 'brand', value)} />
            </Box>
          </Box>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
            <Button variant="contained" onClick={applyCustomPalette}>
              {t('theme.palette.apply')}
            </Button>
            <Button variant="outlined" startIcon={<RestartAlt />} onClick={resetCustomPalette}>
              {t('theme.palette.reset')}
            </Button>
          </Stack>
        </Stack>
      </Paper>
    </Box>
  );
}

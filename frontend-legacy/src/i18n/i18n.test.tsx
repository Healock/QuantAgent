import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { I18nProvider, LanguageSwitcher, parseProperties, SUPPORTED_LOCALES, translations, useI18n } from './index';

function Probe() {
  const { locale, setLocale, t } = useI18n();

  return (
    <div>
      <p>{locale}</p>
      <p>{t('test.greeting', { name: 'QuantAgent' })}</p>
      <p>{t('test.zhFallback')}</p>
      <p>{t('test.missingEverywhere')}</p>
      <button type="button" onClick={() => setLocale('ja-JP')}>ja</button>
    </div>
  );
}

describe('i18n', () => {
  it('parses properties files with comments, separators, interpolation-friendly values, and escapes', () => {
    expect(parseProperties(`
      # comment
      app.title = QuantAgent
      app.subtitle: AI Trading OS
      app.greeting = Hello {name}
      app.path = C:\\\\data\\\\quantagent
      app.unicode = \\u4eea\\u8868\\u76d8
    `)).toEqual({
      'app.title': 'QuantAgent',
      'app.subtitle': 'AI Trading OS',
      'app.greeting': 'Hello {name}',
      'app.path': 'C:\\data\\quantagent',
      'app.unicode': '仪表盘',
    });
  });

  it('uses Chinese by default, persists manual language switching, and falls back safely', async () => {
    const user = userEvent.setup();
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );

    expect(screen.getByText('zh-CN')).toBeInTheDocument();
    expect(screen.getByText('你好 QuantAgent')).toBeInTheDocument();
    expect(screen.getByText('仅中文回退')).toBeInTheDocument();
    expect(screen.getByText('test.missingEverywhere')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'ja' }));

    expect(screen.getByText('ja-JP')).toBeInTheDocument();
    expect(localStorage.getItem('quantagent.locale')).toBe('ja-JP');
    expect(screen.getByText('こんにちは QuantAgent')).toBeInTheDocument();
    expect(screen.getByText('仅中文回退')).toBeInTheDocument();
  });

  it('renders a compact language switcher with all supported locales', async () => {
    const user = userEvent.setup();
    render(
      <I18nProvider>
        <LanguageSwitcher />
      </I18nProvider>,
    );

    const selector = screen.getByLabelText('界面语言');
    expect(selector).toHaveValue('zh-CN');
    expect(screen.getByRole('option', { name: '中文' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'English' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: '日本語' })).toBeInTheDocument();

    await user.selectOptions(selector, 'en-US');

    expect(localStorage.getItem('quantagent.locale')).toBe('en-US');
  });

  it('keeps locale files complete across Chinese, English, and Japanese', () => {
    const baseKeys = Object.keys(translations['zh-CN']).sort();

    expect(SUPPORTED_LOCALES).toEqual(['zh-CN', 'en-US', 'ja-JP']);
    for (const locale of SUPPORTED_LOCALES) {
      expect(Object.keys(translations[locale]).sort()).toEqual(baseKeys);
    }
  });
});

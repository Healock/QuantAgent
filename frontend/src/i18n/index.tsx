import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import zhRaw from './locales/zh-CN.properties?raw';
import enRaw from './locales/en-US.properties?raw';
import jaRaw from './locales/ja-JP.properties?raw';

export const SUPPORTED_LOCALES = ['zh-CN', 'en-US', 'ja-JP'] as const;
export type SupportedLocale = (typeof SUPPORTED_LOCALES)[number];
export type TranslationParams = Record<string, string | number | boolean | null | undefined>;

type I18nContextValue = {
  locale: SupportedLocale;
  localeOptions: Array<{ locale: SupportedLocale; label: string }>;
  setLocale: (locale: SupportedLocale) => void;
  t: (key: string, params?: TranslationParams) => string;
};

export const LOCALE_STORAGE_KEY = 'quantagent.locale';
const DEFAULT_LOCALE: SupportedLocale = 'zh-CN';
const I18nContext = createContext<I18nContextValue | null>(null);

function decodeEscape(sequence: string) {
  switch (sequence) {
    case 't':
      return '\t';
    case 'n':
      return '\n';
    case 'r':
      return '\r';
    case 'f':
      return '\f';
    default:
      return sequence;
  }
}

function unescapePropertyValue(value: string) {
  return value.replace(/\\u([0-9a-fA-F]{4})|\\(.)/g, (match, unicode, escaped) => {
    if (unicode) return String.fromCharCode(Number.parseInt(unicode, 16));
    if (escaped) return decodeEscape(escaped);
    return match;
  });
}

function splitPropertyLine(line: string) {
  let escaped = false;
  for (let index = 0; index < line.length; index += 1) {
    const char = line[index];
    if (escaped) {
      escaped = false;
      continue;
    }
    if (char === '\\') {
      escaped = true;
      continue;
    }
    if (char === '=' || char === ':') {
      return [line.slice(0, index), line.slice(index + 1)] as const;
    }
  }

  const whitespaceMatch = line.match(/\s/);
  if (!whitespaceMatch || whitespaceMatch.index === undefined) return [line, ''] as const;
  return [line.slice(0, whitespaceMatch.index), line.slice(whitespaceMatch.index + 1)] as const;
}

export function parseProperties(raw: string) {
  const output: Record<string, string> = {};

  raw.split(/\r?\n/).forEach(originalLine => {
    const line = originalLine.trim();
    if (!line || line.startsWith('#') || line.startsWith('!')) return;
    const [rawKey, rawValue] = splitPropertyLine(line);
    const key = unescapePropertyValue(rawKey.trim());
    if (!key) return;
    output[key] = unescapePropertyValue(rawValue.trim());
  });

  return output;
}

export const translations: Record<SupportedLocale, Record<string, string>> = {
  'zh-CN': parseProperties(zhRaw),
  'en-US': parseProperties(enRaw),
  'ja-JP': parseProperties(jaRaw),
};

function isSupportedLocale(value: string | null): value is SupportedLocale {
  return SUPPORTED_LOCALES.includes(value as SupportedLocale);
}

function initialLocale() {
  if (typeof window === 'undefined') return DEFAULT_LOCALE;
  const stored = window.localStorage.getItem(LOCALE_STORAGE_KEY);
  return isSupportedLocale(stored) ? stored : DEFAULT_LOCALE;
}

function interpolate(value: string, params: TranslationParams = {}) {
  return value.replace(/\{([a-zA-Z0-9_.-]+)\}/g, (match, key) => {
    const param = params[key];
    return param === null || param === undefined ? '' : String(param);
  });
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<SupportedLocale>(initialLocale);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const value = useMemo<I18nContextValue>(() => {
    const translate = (key: string, params?: TranslationParams) => {
      const template = translations[locale][key] ?? translations[DEFAULT_LOCALE][key] ?? key;
      return interpolate(template, params);
    };

    return {
      locale,
      localeOptions: SUPPORTED_LOCALES.map(item => ({
        locale: item,
        label: translations[locale][`language.${item}`] ?? translations[DEFAULT_LOCALE][`language.${item}`] ?? item,
      })),
      setLocale: nextLocale => {
        window.localStorage.setItem(LOCALE_STORAGE_KEY, nextLocale);
        setLocaleState(nextLocale);
      },
      t: translate,
    };
  }, [locale]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const context = useContext(I18nContext);
  if (!context) throw new Error('useI18n must be used within I18nProvider');
  return context;
}

export function LanguageSwitcher({ className = '' }: { className?: string }) {
  const { locale, localeOptions, setLocale, t } = useI18n();

  return (
    <label className={`qa-language-switcher ${className}`.trim()}>
      <span>{t('language.label')}</span>
      <select
        className="neu-input"
        aria-label={t('language.label')}
        value={locale}
        onChange={event => setLocale(event.target.value as SupportedLocale)}
      >
        {localeOptions.map(option => <option key={option.locale} value={option.locale}>{option.label}</option>)}
      </select>
    </label>
  );
}

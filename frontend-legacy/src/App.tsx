import { DisplayTimezoneProvider } from './services/displayTimezone';
import React, { Suspense, lazy } from 'react';
import { BrowserRouter as Router, Navigate, Routes, Route } from 'react-router-dom';
import { AppShell } from './components/AppShell';
import { ThemeProvider } from './components/ThemeProvider';
import { I18nProvider, useI18n } from './i18n';

const DashboardPage = lazy(() => import('./pages/DashboardPage'));
const MarketPage = lazy(() => import('./pages/MarketPage'));
const BotsPage = lazy(() => import('./pages/BotsPage'));
const BotPersonasPage = lazy(() => import('./pages/BotPersonasPage'));
const ConversationPage = lazy(() => import('./pages/ConversationPage'));
const PluginsPage = lazy(() => import('./pages/PluginsPage'));
const LogsPage = lazy(() => import('./pages/LogsPage'));
const StrategiesPage = lazy(() => import('./pages/StrategiesPage'));
const StrategyBacktestsPage = lazy(() => import('./pages/StrategyBacktestsPage'));
const ProfilePage = lazy(() => import('./pages/ProfilePage'));
const UserPreferencesPage = lazy(() => import('./pages/UserPreferencesPage'));
const ThemeSettingsPage = lazy(() => import('./pages/ThemeSettingsPage'));
const AdaptersPage = lazy(() => import('./pages/AdaptersPage'));
const AnalysisPage = lazy(() => import('./pages/AnalysisPage'));
const BasicConfigPage = lazy(() => import('./pages/BasicConfigPage'));
const OpenClawConfigPage = lazy(() => import('./pages/OpenClawConfigPage'));
const ModelConfigPage = lazy(() => import('./pages/ModelConfigPage'));
const DataSourcesPage = lazy(() => import('./pages/DataSourcesPage'));

const PageFallback = () => {
  const { t } = useI18n();
  return (
    <div className="neu-card qa-loading-panel">
      {t('app.loadingPage')}
    </div>
  );
};

const NotFound = () => {
  const { t } = useI18n();
  return <div className="neu-card qa-empty">{t('app.notFound')}</div>;
};

const App = () => {
  return (
    <I18nProvider>
      <ThemeProvider>
        <DisplayTimezoneProvider>
          <Router basename={import.meta.env.BASE_URL}>
            <AppShell>
              <Suspense fallback={<PageFallback />}>
                <Routes>
                  <Route path="/" element={<DashboardPage />} />
                  <Route path="/market" element={<MarketPage />} />
                  <Route path="/analysis" element={<AnalysisPage />} />
                  <Route path="/bots" element={<BotsPage />} />
                  <Route path="/bots/personas" element={<BotPersonasPage />} />
                  <Route path="/conversation" element={<ConversationPage />} />
                  <Route path="/strategies" element={<StrategiesPage />} />
                  <Route path="/strategies/:strategyId/backtests" element={<StrategyBacktestsPage />} />
                  <Route path="/data-sources" element={<DataSourcesPage />} />
                  <Route path="/plugins" element={<PluginsPage />} />
                  <Route path="/adapters" element={<AdaptersPage />} />
                  <Route path="/logs" element={<LogsPage />} />
                  <Route path="/profile" element={<ProfilePage />} />
                  <Route path="/profile/preferences" element={<UserPreferencesPage />} />
                  <Route path="/settings/theme" element={<ThemeSettingsPage />} />
                  <Route path="/config/basic" element={<BasicConfigPage />} />
                  <Route path="/config/openclaw" element={<OpenClawConfigPage />} />
                  <Route path="/config/market" element={<Navigate to="/data-sources" replace />} />
                  <Route path="/config/models" element={<ModelConfigPage />} />
                  <Route path="*" element={<NotFound />} />
                </Routes>
              </Suspense>
            </AppShell>
          </Router>
        </DisplayTimezoneProvider>
      </ThemeProvider>
    </I18nProvider>
  );
};

export default App;

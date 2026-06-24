import { readFileSync } from 'node:fs';

function css(path: string) {
  return readFileSync(new URL(path, import.meta.url), 'utf-8');
}

function projectFile(path: string) {
  return readFileSync(new URL(path, import.meta.url), 'utf-8');
}

describe('visual layout regression guards', () => {
  it('loads the canonical neu-ui stylesheet from the CDN instead of the local foundation import', () => {
    const indexHtml = projectFile('../../index.html');
    const stylesheetIndex = css('./index.css');

    expect(indexHtml).toContain('https://cdn.healock.cc/css/neu-ui.css');
    expect(stylesheetIndex).not.toContain("@import './foundation/neu-ui.css';");
  });

  it('keeps Nekro default and Neumorphism as distinct visual systems', () => {
    const theme = css('./theme.css');

    expect(theme).toContain(':root[data-theme-preset="quantagent"] .neu-card');
    expect(theme).toContain(':root[data-theme-preset="quantagent"] .neu-btn');
    expect(theme).toContain(':root[data-theme-preset="quantagent"] .neu-input');
    expect(theme).toContain('--qa-panel-shadow');
    expect(theme).toContain(':root[data-theme-preset="neumorphism"]');
    expect(theme).toContain('--neu-shadow');
  });

  it('moves the default shell away from the oversized color-strip layout', () => {
    const layout = css('./layout.css');

    expect(layout).toContain(':root[data-theme-preset="quantagent"] .qa-shell');
    expect(layout).toContain(':root[data-theme-preset="quantagent"] .qa-topbar');
    expect(layout).toContain(':root[data-theme-preset="quantagent"] .qa-sidebar');
    expect(layout).toContain('backdrop-filter: blur(18px);');
  });

  it('renders theme preset cards as mini layout previews instead of plain swatches', () => {
    const layout = css('./layout.css');

    expect(layout).toContain('.qa-theme-preset__preview');
    expect(layout).toContain('.qa-theme-preset__preview-sidebar');
    expect(layout).toContain('.qa-theme-preset__preview-panel');
  });

  it('keeps resource card actions horizontal and responsive', () => {
    const legacy = css('./features/legacy-pages.css');

    expect(legacy).toContain('grid-template-columns: repeat(2, minmax(0, 1fr)) auto;');
    expect(legacy).toContain('.qa-resource-card__actions .neu-input');
    expect(legacy).toContain('.qa-resource-card__actions .qa-icon-btn');
  });

  it('keeps exchange adapter actions compact and grouped', () => {
    const legacy = css('./features/legacy-pages.css');

    expect(legacy).toContain('.qa-adapter-actions');
    expect(legacy).toContain('.qa-adapter-actions__testnet');
    expect(legacy).toContain('grid-template-columns: minmax(0, 1fr) auto;');
    expect(legacy).toContain('.qa-adapter-actions__danger');
  });

  it('keeps Bot settings modal spacious with bounded scrolling', () => {
    const bots = css('./features/bots.css');

    expect(bots).toContain('width: min(1120px, calc(100vw - 48px));');
    expect(bots).toContain('max-height: calc(100vh - 260px);');
    expect(bots).toContain('.qa-market-config-box');
  });

  it('keeps conversation tools and market toolbar from overlapping content', () => {
    const analytics = css('./features/analytics.css');
    const dataPages = css('./features/data-pages.css');

    expect(analytics).toContain('position: sticky;');
    expect(analytics).toContain('overflow-x: auto;');
    expect(dataPages).toContain('grid-template-columns: minmax(280px, 1fr) minmax(320px, auto);');
  });

  it('uses a Chinese-first sans font stack and keeps profile toggles compact', () => {
    const foundation = css('./foundation/neu-ui.css');
    const components = css('./components.css');

    expect(foundation).toContain('--font-sans: "Noto Sans SC", "Microsoft YaHei UI"');
    expect(components).toContain('.qa-sidebar-footer');
    expect(components).toContain('grid-template-columns: minmax(0, 1fr) auto;');
    expect(components).toContain('.qa-theme-toggle span');
  });

  it('keeps system logs dense and scannable', () => {
    const bots = css('./features/bots.css');

    expect(bots).toContain('.qa-log-console');
    expect(bots).toContain('.qa-logs-summary');
    expect(bots).toContain('grid-template-columns: 92px 82px minmax(140px, 220px) minmax(0, 1fr);');
    expect(bots).toContain('.qa-log-row--error');
    expect(bots).toContain(':root:not([data-theme="dark"]) .qa-log-console');
    expect(bots).toContain(':root:not([data-theme="dark"]) .qa-log-console__head');
  });

  it('keeps persona library content bounded inside cards', () => {
    const dataPages = css('./features/data-pages.css');

    expect(dataPages).toContain('.qa-persona-page');
    expect(dataPages).toContain('.qa-base-persona-card');
    expect(dataPages).toContain('.qa-persona-editor-layout');
    expect(dataPages).toContain('white-space: pre-wrap;');
    expect(dataPages).toContain('overflow-wrap: anywhere;');
    expect(dataPages).toContain(':root:not([data-theme="dark"]) .qa-base-persona-text');
    expect(dataPages).toContain('.qa-persona-list-card .qa-model-list');
    expect(dataPages).toContain('gap: 12px;');
  });

  it('keeps strategy cards and backtest controls from overflowing', () => {
    const dataPages = css('./features/data-pages.css');
    const analytics = css('./features/analytics.css');

    expect(dataPages).toContain('.qa-strategy-metrics');
    expect(dataPages).toContain('grid-template-columns: repeat(auto-fit, minmax(96px, 1fr));');
    expect(dataPages).toContain('.qa-strategy-metrics strong');
    expect(dataPages).toContain('max-width: 100%;');
    expect(analytics).toContain('grid-template-columns: minmax(0, 1.25fr) minmax(280px, 0.75fr);');
    expect(analytics).toContain('.qa-backtest-controls .neu-input');
    expect(analytics).toContain('.qa-backtest-controls .qa-inline-check');
    expect(analytics).toContain('display: inline-flex;');
  });

  it('groups strategy backtest controls into clear setup, batch, window, and action sections', () => {
    const analytics = css('./features/analytics.css');

    expect(analytics).toContain('.qa-backtest-controls__setup');
    expect(analytics).toContain('.qa-backtest-controls__batch');
    expect(analytics).toContain('.qa-backtest-controls__window');
    expect(analytics).toContain('.qa-backtest-controls__actions');
    expect(analytics).toContain('grid-column: 1 / -1;');
  });

  it('adds dedicated workbench and table shell styles for strategy backtests', () => {
    const analytics = css('./features/analytics.css');

    expect(analytics).toContain('.qa-backtest-workbench');
    expect(analytics).toContain('.qa-table-card');
    expect(analytics).toContain('.qa-table-scroll');
    expect(analytics).toContain('.qa-empty-cell');
  });

  it('keeps profile and conversation action rows from using floating round buttons', () => {
    const legacy = css('./features/legacy-pages.css');
    const analytics = css('./features/analytics.css');

    expect(legacy).toContain('.qa-input-action .neu-btn');
    expect(legacy).toContain('border-radius: 16px;');
    expect(analytics).toContain('.qa-conversation-input .neu-btn');
    expect(analytics).toContain('box-shadow: none;');
  });
});

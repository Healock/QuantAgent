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

    expect(theme).toContain(':root[data-theme-preset="quantclaw"] .neu-card');
    expect(theme).toContain(':root[data-theme-preset="quantclaw"] .neu-btn');
    expect(theme).toContain(':root[data-theme-preset="quantclaw"] .neu-input');
    expect(theme).toContain('--qc-panel-shadow');
    expect(theme).toContain(':root[data-theme-preset="neumorphism"]');
    expect(theme).toContain('--neu-shadow');
  });

  it('moves the default shell away from the oversized color-strip layout', () => {
    const layout = css('./layout.css');

    expect(layout).toContain(':root[data-theme-preset="quantclaw"] .qc-shell');
    expect(layout).toContain(':root[data-theme-preset="quantclaw"] .qc-topbar');
    expect(layout).toContain(':root[data-theme-preset="quantclaw"] .qc-sidebar');
    expect(layout).toContain('backdrop-filter: blur(18px);');
  });

  it('renders theme preset cards as mini layout previews instead of plain swatches', () => {
    const layout = css('./layout.css');

    expect(layout).toContain('.qc-theme-preset__preview');
    expect(layout).toContain('.qc-theme-preset__preview-sidebar');
    expect(layout).toContain('.qc-theme-preset__preview-panel');
  });

  it('keeps resource card actions horizontal and responsive', () => {
    const legacy = css('./features/legacy-pages.css');

    expect(legacy).toContain('grid-template-columns: repeat(2, minmax(0, 1fr)) auto;');
    expect(legacy).toContain('.qc-resource-card__actions .neu-input');
    expect(legacy).toContain('.qc-resource-card__actions .qc-icon-btn');
  });

  it('keeps exchange adapter actions compact and grouped', () => {
    const legacy = css('./features/legacy-pages.css');

    expect(legacy).toContain('.qc-adapter-actions');
    expect(legacy).toContain('.qc-adapter-actions__testnet');
    expect(legacy).toContain('grid-template-columns: minmax(0, 1fr) auto;');
    expect(legacy).toContain('.qc-adapter-actions__danger');
  });

  it('keeps Bot settings modal spacious with bounded scrolling', () => {
    const bots = css('./features/bots.css');

    expect(bots).toContain('width: min(1120px, calc(100vw - 48px));');
    expect(bots).toContain('max-height: calc(100vh - 260px);');
    expect(bots).toContain('.qc-market-config-box');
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
    expect(components).toContain('.qc-sidebar-footer');
    expect(components).toContain('grid-template-columns: minmax(0, 1fr) auto;');
    expect(components).toContain('.qc-theme-toggle span');
  });

  it('keeps system logs dense and scannable', () => {
    const bots = css('./features/bots.css');

    expect(bots).toContain('.qc-log-console');
    expect(bots).toContain('.qc-logs-summary');
    expect(bots).toContain('grid-template-columns: 92px 82px minmax(140px, 220px) minmax(0, 1fr);');
    expect(bots).toContain('.qc-log-row--error');
    expect(bots).toContain(':root:not([data-theme="dark"]) .qc-log-console');
    expect(bots).toContain(':root:not([data-theme="dark"]) .qc-log-console__head');
  });

  it('keeps persona library content bounded inside cards', () => {
    const dataPages = css('./features/data-pages.css');

    expect(dataPages).toContain('.qc-persona-page');
    expect(dataPages).toContain('.qc-base-persona-card');
    expect(dataPages).toContain('.qc-persona-editor-layout');
    expect(dataPages).toContain('white-space: pre-wrap;');
    expect(dataPages).toContain('overflow-wrap: anywhere;');
    expect(dataPages).toContain(':root:not([data-theme="dark"]) .qc-base-persona-text');
    expect(dataPages).toContain('.qc-persona-list-card .qc-model-list');
    expect(dataPages).toContain('gap: 12px;');
  });

  it('keeps strategy cards and backtest controls from overflowing', () => {
    const dataPages = css('./features/data-pages.css');
    const analytics = css('./features/analytics.css');

    expect(dataPages).toContain('.qc-strategy-metrics');
    expect(dataPages).toContain('grid-template-columns: repeat(auto-fit, minmax(96px, 1fr));');
    expect(dataPages).toContain('.qc-strategy-metrics strong');
    expect(dataPages).toContain('max-width: 100%;');
    expect(analytics).toContain('grid-template-columns: minmax(0, 1.25fr) minmax(280px, 0.75fr);');
    expect(analytics).toContain('.qc-backtest-controls .neu-input');
    expect(analytics).toContain('.qc-backtest-controls .qc-inline-check');
    expect(analytics).toContain('display: inline-flex;');
  });

  it('groups strategy backtest controls into clear setup, batch, window, and action sections', () => {
    const analytics = css('./features/analytics.css');

    expect(analytics).toContain('.qc-backtest-controls__setup');
    expect(analytics).toContain('.qc-backtest-controls__batch');
    expect(analytics).toContain('.qc-backtest-controls__window');
    expect(analytics).toContain('.qc-backtest-controls__actions');
    expect(analytics).toContain('grid-column: 1 / -1;');
  });

  it('adds dedicated workbench and table shell styles for strategy backtests', () => {
    const analytics = css('./features/analytics.css');

    expect(analytics).toContain('.qc-backtest-workbench');
    expect(analytics).toContain('.qc-table-card');
    expect(analytics).toContain('.qc-table-scroll');
    expect(analytics).toContain('.qc-empty-cell');
  });

  it('keeps profile and conversation action rows from using floating round buttons', () => {
    const legacy = css('./features/legacy-pages.css');
    const analytics = css('./features/analytics.css');

    expect(legacy).toContain('.qc-input-action .neu-btn');
    expect(legacy).toContain('border-radius: 16px;');
    expect(analytics).toContain('.qc-conversation-input .neu-btn');
    expect(analytics).toContain('box-shadow: none;');
  });
});

# 前端

当前工作台位于 `frontend-next/`，依据 NapCat WebUI 模板实现。旧版控制台位于 `frontend-legacy/`，通过 `/legacy/` 访问。以下为旧版控制台的结构。

## 栈

- React 18
- TypeScript
- Vite
- React Router
- Axios
- lucide-react
- lightweight-charts
- CodeMirror
- Vitest + Testing Library

## 结构

- `src/components/AppShell.tsx`：应用壳层。
- `src/components/TradingChart.tsx`：行情图。
- `src/components/StrategyCodeEditor.tsx`：策略源码编辑。
- `src/components/StrategyVersionTimeline.tsx`：策略版本时间线。
- `src/components/MarketOverlayControls.tsx`：图表覆盖物控制。
- `src/services/apiClient.ts`：API 客户端。
- `src/services/apiCache.ts` 与 `useCachedQuery.ts`：轻量缓存和查询。
- `src/pages/*`：页面级编排。

## 样式

样式已拆分为：

- `styles/foundation/neu-ui.css`
- `styles/theme.css`
- `styles/layout.css`
- `styles/components.css`
- `styles/features/*.css`

交易 UI 要避免低对比度。实盘状态、风险、盈亏和错误必须比装饰性 Soft UI 更优先。

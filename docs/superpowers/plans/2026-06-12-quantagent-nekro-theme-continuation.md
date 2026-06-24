# QuantAgent Nekro 默认主题改造接续计划

## 背景

本计划用于接续一次中断中的前端主题改造工作。目标是把当前默认 `quantagent` 主题重做成 NekroAgent-inspired 的全局默认工作台风格，并保留 `neumorphism` 作为可选旧主题。

参考来源：

- NekroAgent 仓库：<https://github.com/KroMiose/nekro-agent>
- NekroAgent WebUI 截图：<https://github.com/KroMiose/nekro-agent/raw/main/images/README/na_webui.png>

设计目标不是复制 NekroAgent 品牌，而是采用类似的界面语言：深色侧栏、紧凑监控面板、暗色半透明 surface、红紫/冷色强调和数据工作台密度。当前问题是默认主题看起来只是把 Neumorphism 换成绿色/蓝色，顶栏色带突兀，页面仍然由大白拟物卡片主导。

## 当前已完成

已完成并落地的改动：

- 新增回归测试：
  - `frontend/src/styles/layoutRegression.test.ts`
  - `frontend/src/components/ThemeProvider.test.tsx`
  - `frontend/src/pages/ThemeSettingsPage.test.tsx`
- `frontend/index.html` 已引入 CDN 版 `neu-ui.css`：
  - `https://cdn.healock.cc/css/neu-ui.css`
- `frontend/src/styles/index.css` 已移除本地 `foundation/neu-ui.css` import。
- `frontend/src/theme/presets.ts` 已把默认 `quantagent` preset 改为 Nekro 红紫色系：
  - light: `#ea5252 / #9c6ade`
  - dark: `#e05252 / #a07be0`
- `frontend/src/theme/cssVariables.ts` 已加入 Nekro surface、shadow、sidebar、topbar 等变量。
- `frontend/src/theme/createAppTheme.ts` 已让默认主题下的 MUI Paper/Button/Drawer/Dialog 使用 flat/glass 工作台风格。
- `frontend/src/styles/theme.css` 已加入默认主题下对 `neu-card`、`neu-btn`、`neu-input`、`neu-tag`、`neu-alert` 的兼容覆盖。
- `frontend/src/components/AppShell.tsx` 已把顶栏从 MUI inline 渐变改为 CSS 变量控制：
  - `background: var(--qa-topbar-bg)`
  - `color: var(--qa-topbar-text)`

## 当前测试状态

已运行：

```powershell
cd C:\Users\Administrator\Desktop\QuantAgent\frontend
npm run test -- --run src/components/ThemeProvider.test.tsx src/pages/ThemeSettingsPage.test.tsx src/styles/layoutRegression.test.ts
```

当前结果：

```text
24 passed, 1 failed
```

唯一失败测试：

```text
src/styles/layoutRegression.test.ts
it('moves the default shell away from the oversized color-strip layout')
```

失败原因：`frontend/src/styles/layout.css` 还没有添加默认 `quantagent` shell 覆盖选择器。测试正在等待以下关键字符串出现：

```css
:root[data-theme-preset="quantagent"] .qa-shell
:root[data-theme-preset="quantagent"] .qa-topbar
:root[data-theme-preset="quantagent"] .qa-sidebar
backdrop-filter: blur(18px);
```

## 接续实施步骤

### 1. 修复 `layout.css` 默认主题覆盖

修改文件：

```text
frontend/src/styles/layout.css
```

添加默认主题覆盖。目标是让全局 shell 明确脱离旧的大色带/拟物卡片语言。

建议实现：

```css
:root[data-theme-preset="quantagent"] .qa-shell,
:root[data-theme-preset="custom"] .qa-shell {
  background:
    radial-gradient(circle at 12% 6%, color-mix(in srgb, var(--qa-brand) 18%, transparent), transparent 28rem),
    radial-gradient(circle at 86% 4%, color-mix(in srgb, var(--qa-accent) 14%, transparent), transparent 30rem),
    var(--page-bg);
}

:root[data-theme-preset="quantagent"] .qa-topbar,
:root[data-theme-preset="custom"] .qa-topbar {
  background: var(--qa-topbar-bg);
  color: var(--qa-topbar-text);
  backdrop-filter: blur(18px);
  border-bottom: 1px solid var(--qa-card-border);
  box-shadow: var(--qa-soft-shadow);
}

:root[data-theme-preset="quantagent"] .qa-sidebar,
:root[data-theme-preset="custom"] .qa-sidebar {
  background: var(--qa-sidebar-bg);
  color: var(--qa-sidebar-text);
  border-right: 1px solid rgba(255, 255, 255, 0.08);
  box-shadow: 18px 0 44px rgba(0, 0, 0, 0.18);
  backdrop-filter: blur(18px);
}

:root[data-theme-preset="quantagent"] .qa-sidebar .qa-brand strong,
:root[data-theme-preset="custom"] .qa-sidebar .qa-brand strong {
  color: var(--qa-sidebar-text);
}

:root[data-theme-preset="quantagent"] .qa-sidebar .qa-brand span,
:root[data-theme-preset="custom"] .qa-sidebar .qa-brand span {
  color: var(--qa-sidebar-muted);
}

:root[data-theme-preset="quantagent"] .qa-sidebar .qa-nav-link,
:root[data-theme-preset="custom"] .qa-sidebar .qa-nav-link {
  color: var(--qa-sidebar-muted);
}

:root[data-theme-preset="quantagent"] .qa-sidebar .qa-nav-link:hover,
:root[data-theme-preset="quantagent"] .qa-sidebar .qa-nav-link.active,
:root[data-theme-preset="custom"] .qa-sidebar .qa-nav-link:hover,
:root[data-theme-preset="custom"] .qa-sidebar .qa-nav-link.active {
  color: var(--qa-sidebar-text);
  background: color-mix(in srgb, var(--qa-brand) 18%, transparent);
}
```

保留 `neumorphism` 默认样式，不要把上述深色侧栏覆盖应用到 `neumorphism`。

### 2. 改造调色盘 preset 卡片

修改文件：

```text
frontend/src/pages/ThemeSettingsPage.tsx
frontend/src/styles/layout.css
```

目标：预设卡片不再只是 4 个圆点，而是展示 mini preview。

建议新增类名：

```text
qa-theme-preset__preview
qa-theme-preset__preview-sidebar
qa-theme-preset__preview-main
qa-theme-preset__preview-panel
qa-theme-preset__preview-line
qa-theme-preset__content
```

预期表现：

- `QuantAgent Nekro` preview：深色侧栏、面板、红紫高亮。
- `Neumorphism` preview：浅色拟物面板、柔和阴影。
- `Custom` preview：使用用户自定义颜色，但仍说明它只是自定义调色盘，不是第三套组件体系。

### 3. 补充 CSS 回归测试

修改文件：

```text
frontend/src/styles/layoutRegression.test.ts
```

在现有测试基础上补充断言：

```ts
expect(layout).toContain('.qa-theme-preset__preview');
expect(layout).toContain('.qa-theme-preset__preview-sidebar');
expect(layout).toContain('.qa-theme-preset__preview-panel');
```

确保后续不会退回纯 swatch 卡片。

### 4. 重新运行前端测试

```powershell
cd C:\Users\Administrator\Desktop\QuantAgent\frontend
npm run test -- --run src/components/ThemeProvider.test.tsx src/pages/ThemeSettingsPage.test.tsx src/styles/layoutRegression.test.ts
```

预期：

```text
25 passed
```

如果新增了 preview 测试，预期通过数会更多，关键是不能再有失败。

### 5. 运行前端构建

```powershell
cd C:\Users\Administrator\Desktop\QuantAgent\frontend
npm run build
```

预期：

```text
tsc && vite build 成功
```

### 6. 本地视觉验收

启动本地前端：

```powershell
cd C:\Users\Administrator\Desktop\QuantAgent\frontend
npm run dev
```

检查页面：

```text
/settings/theme
/
/bots
/strategies
```

验收标准：

- 默认主题不再是绿色/蓝色 Neumorphism。
- 顶栏没有刺眼整条色带。
- 侧栏、卡片、按钮、输入框属于同一套 Nekro-style 工作台语言。
- `Neumorphism` 切换后仍明显是保留的拟物主题。
- 桌面和窄屏没有文字溢出、遮挡、按钮挤压。

## 部署规则

如果后续要同步到服务器，遵守 `AGENTS.md` 中的新规则：

- 主 Agent 负责本地源码、测试和构建。
- 部署交给单个部署子 Agent 串行执行。
- 不要运行：
  - `docker system prune`
  - `docker image prune`
  - `docker builder prune`
  - 全局清理
  - 递归删除
  - `rsync --delete`
- 除非用户明确要求并确认风险。

默认服务器上下文：

```text
root@43.165.64.62:/root/QuantAgent
```

前端/engine 发布通常需要：

```bash
cd /root/QuantAgent
docker compose build engine
docker compose up -d engine
docker compose ps engine
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:7800/
```


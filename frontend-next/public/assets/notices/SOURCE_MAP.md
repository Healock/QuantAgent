# NapCat 模板复用说明

来源：用户提供的 `napcat-webui-template-0.1.0.zip`。模板说明记载，上游为 `XingYunStar/NapCatQQ`，归档提交 `72912f293924f43463b5976b01fc094a8ae11481`。NapCat WebUI 按 MIT 授权（© 2024 bietiaop），xterm.js 及 Fit Addon 按 MIT 授权；许可证随本目录发布。

| 新版区域 | 模板模块 | QuantAgent 适配 |
| --- | --- | --- |
| 应用框架 | `layout.jsx`、`sidebar/`、`hooks/use_theme.js`；正文入场参考 Nekro 文档主题的 `contentScaleIn` | 新品牌、React Router 导航、独立主题存储；使用模板已有的 Framer Motion，只在路径切换时让正文缩放淡入；移动导航保留模板侧栏和 HeroUI 按钮，使用 React Aria FocusScope 管理键盘焦点；不接演示登录 |
| 登录与首次加载 | `pages/web_login.jsx`、`layouts/pure.tsx`、`effect_card.tsx`、`components/theme-switch.jsx`、`page_loading.tsx` | 保留模板卡片布局、动效、主题切换与反馈；仅接 QuantAgent 的单 Token 认证 |
| 普通页面加载反馈 | `page_loading.tsx` 的 HeroUI Spinner | 快速请求不显示提示；慢请求显示小号、无文字、非遮挡式加载指示。登录和日志仍保留各自的加载界面 |
| 信号列表空态 | `reference/napcat-webui/src/pages/dashboard/extension.tsx` 的扩展页空态 | 复用居中的「图标＋标题＋说明」结构，区分列表为空和状态筛选无结果 |
| 配置表单与弹窗 | `components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 复用模板的 HeroUI 字段、样式类、弹窗布局和按钮；使用业务现有受控状态，按同一字段样式增加文本区 |
| 小组、运行详情和日志外框 | `components/display_card/container.tsx` | 复用卡片与操作插槽展示运行配置、数据源、策略与日志；共享圆角和内缩沿用 NapCat 组件及 HeroUI 主题配置 |
| AI 模型管理 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 模型组卡片只列摘要，弹窗按需添加绑定；沿用模板卡片、表单、按钮和主题，不增加独立样式 |
| 主题与排版 | `styles/`、`fonts/`、`tailwind.config.js` | 保留 Radix 色阶和 HeroUI 样式，正文用 Switzer，代码和终端用 Maple Mono |
| 系统日志 | `pages/dashboard/logs.tsx`、`components/log_com/`、`components/xterm.tsx` | 复用实时/历史标签、终端与过滤工具栏；接 QuantAgent 的会话 WebSocket 和有限历史缓冲区 |
| Bot 日志内容 | QuantAgent `src/bots/logs.tsx` | 原模板通用终端不直接对应三种已有 HTTP 返回类型；这里保留按来源选择、可选择的纯文本记录以及各自的空状态 |
| 策略与回测 | `components/display_card/container.tsx`、上游 `components/network_edit/generic_form.tsx` 与 `components/network_edit/modal.tsx` | 复用卡片、配置下拉框和成交明细弹窗；成交表沿用现有主题变量 |
| 发起研究与研究详情 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 复用卡片与表单弹窗；用原模板输入框搜索、下拉框选择交易对及周期，执行窗口复用配置弹窗与小组时间线样式 |
| 行情源管理 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 复用卡片、表单弹窗及 HeroUI 开关，不增加独立样式 |
| Agent 架构 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 复用卡片、表单弹窗及配置文本框，用于架构登记、声明查看与移除确认，不增加独立样式 |
| 小组会话工作台 | `pages/dashboard/logs.tsx`、`onebot/message.jsx`、`components/chat_input/index.jsx`、`components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 参照用户的沙盒通讯界面：用模板标签切换角色，复用消息气泡与聊天输入的结构、类名和主题，固定输入区，工具单独折叠展示；文字、结构化会议回复及运行错误均沿用原会话主题；结构化回复按字段分段，证据文件读取显示摘要；会议摘要使用主题色，概况与操作复用模板卡片和 HeroUI 按钮，窄屏使用同款按钮跳到管理区；无 Quill 或附件；编辑小组沿用模板选择框和弹窗 |
| 系统管理 · 显示时区 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx` | 复用模板卡片与 HeroUI 下拉框、输入框和按钮，集中设置平台显示时区 |
| DSH 自动会议设置 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 复用研究的行情源、交易对与周期表单；会议自动推进 |

未复制 `src/demo/`、上游参考快照、OneBot 模块或 Quill。

| `0.0.1-alpha` 区域 | 模板模块 | QuantAgent 适配 |
| --- | --- | --- |
| 研究议题、补充评审、自动研究设置 | `components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 复用表单和弹窗；仅追加研究模式和业务字段 |
| 角色对话、共享工作区 | `components/chat_input/`、`components/display_card/container.tsx` | 延用聊天输入框与卡片；历史用内部路由定位到会话或资料版本 |
| Agent 活动胶囊 | NapCat `napcat-surface` / playground 主题、HeroUI Button / Spinner | 全局状态类业务展示，采用模板主题变量。行为参考用户提供的 NA 开发指南，未移植 NA 源代码 |
| 小组成员运行指示 | `components/page_loading.tsx` 的 HeroUI Spinner | 标签和对话标题显示角色阶段，与活动胶囊共用数据 |
| 控制台页眉与系统管理 · 版本 | `layout.jsx`、`components/display_card/container.tsx` | 页眉和模板卡片共用引擎版本数据 |

新版和旧版共用 `src/napcat/fonts/webfonts.css`。Maple Mono 使用上游 v7.9 的可变字体，转换为 WOFF2，并附 `Maple-Mono-OFL.txt`。Switzer 使用 Fontshare 提供的 400/500/600/700 原版 WOFF2。自托管时从 `https://www.fontshare.com/fonts/switzer` 下载对应文件，放入 `frontend-next/public/assets/fonts/switzer/`，该目录为站点部署资源。浏览器也可以从 Fontshare 的字体 CDN 加载。

| `0.0.2-beta.1` 区域 | 模板模块 | QuantAgent 适配 |
| --- | --- | --- |
| 研究证据清单 | `components/display_card/container.tsx` | 复用模板显示卡片及现有事实列表，展示证据截点、清单哈希、条目来源和时间。 |
| 小组账户、执行设置、平台账户与信号 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx` | 使用原有卡片、下拉框与按钮呈现账户时间、风控和处理结果。 |
| 因子中心与回测依据 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx`、`network_form_modal.jsx` | 使用原有字段和弹窗查看版本、参数、计算结果和发布确认。 |
| 宏观日历与设置 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx` | 通过原有卡片和字段查询日历，查看逐来源观测与覆盖状态。 |
| 小组策略草稿和启用确认 | `components/display_card/container.tsx`、`network_form_modal.jsx` | 复用卡片、HeroUI 按钮和模板弹窗，登记精确版本、打开回测及确认启用。 |
| 小组对话 · 新消息入场 | `layout.jsx` 的 Framer Motion 淡入 | 沿用模板透明度过渡，实时追加的对话和工具记录依次淡入，尊重减少动态效果偏好。模型请求与关联工具调用、结果复用消息气泡样式合并显示，明细按需展开。实时回复沿用模板消息气泡和 Spinner，思考文本与正文按渲染后的行淡入，时间线缓动跟随。历史思考文本在模型请求明细中展开。调用与结果在卡片内分别入场。 |
| 小组对话 · Markdown | `components/tailwind_markdown.tsx` | 复用 NapCat 的 React Markdown 和 GFM 渲染方式，按消息气泡密度调整排版。 |
| 小组对话 · 滚动条和思考预览 | `reference/napcat-webui/src/styles/globals.css`、`onebot/message.jsx` | 复用模板的细圆角滚动条与选区样式，以现有 Plum 主题配色。思考过程默认展示末六个渲染行，长文本沿用现有明细的展开样式。 |
| 系统管理 · Agent 运行配置 | `components/display_card/container.tsx`、`components/network_edit/generic_form.tsx`、`reference/napcat-webui/src/components/switch_card.tsx` | 复用模板卡片及底部操作插槽、数字字段、模型选择、SwitchCard 和按钮；高级选项用现有明细交互展开。 |
| 小组对话 · 斜杠命令 | `components/chat_input/`、NapCat `napcat-surface` 与 HeroUI Button | 复用聊天输入框、模板表面和轻量按钮显示命令与反馈，支持键盘选择。 |

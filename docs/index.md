---
layout: home
hero:
  name: QuantAgent
  text: AI 量化操作系统文档
  tagline: 从模拟交易闭环、策略工作台到实盘安全门禁的完整项目百科。
  actions:
    - theme: brand
      text: 快速启动
      link: /guide/quickstart
    - theme: alt
      text: 系统架构
      link: /developer/architecture
features:
  - title: 清晰边界
    details: QuantAgent 负责风控、执行和审计，OpenClaw 或 AI 交易员只产出信号。
  - title: 模拟优先
    details: 当前重点是 mock/CCXT 行情、Python 策略、回测、Bot sandbox 和模拟交易闭环。
  - title: 实盘门禁
    details: 实盘路径必须经过 adapter eligibility、testnet verification、paper history 和 emergency stop 等门禁。
---

## 文档地图

- [项目概览](/guide/overview)：理解 QuantAgent 的定位、边界和当前状态。
- [用户手册](/user/dashboard)：按页面说明如何操作 Bot、策略、行情、数据源和模型配置。
- [开发者文档](/developer/architecture)：说明后端、前端、API、数据库、插件和策略 SDK。
- [交易与风控](/trading/live-trading-safety)：记录模拟交易、实盘门禁和风险控制原则。
- [运维文档](/operations/docker)：Docker、环境变量、测试、安全和故障排查。

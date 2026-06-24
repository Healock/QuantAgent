import { defineConfig } from 'vitepress'

export default defineConfig({
  title: 'QuantAgent Docs',
  description: 'QuantAgent AI 量化操作系统文档',
  lang: 'zh-CN',
  cleanUrls: true,
  lastUpdated: false,
  themeConfig: {
    logo: undefined,
    siteTitle: 'QuantAgent 文档',
    nav: [
      { text: '指南', link: '/guide/overview' },
      { text: '用户手册', link: '/user/dashboard' },
      { text: '开发者', link: '/developer/architecture' },
      { text: '运维', link: '/operations/docker' }
    ],
    sidebar: [
      {
        text: '入门',
        items: [
          { text: '项目概览', link: '/guide/overview' },
          { text: '快速启动', link: '/guide/quickstart' },
          { text: '核心概念', link: '/guide/concepts' }
        ]
      },
      {
        text: '用户手册',
        items: [
          { text: '仪表盘', link: '/user/dashboard' },
          { text: 'Bot 管理', link: '/user/bots' },
          { text: '策略工作台', link: '/user/strategies' },
          { text: '行情页面', link: '/user/market' },
          { text: '数据源', link: '/user/data-sources' },
          { text: '模型配置', link: '/user/model-config' },
          { text: '交易所适配器', link: '/user/adapters' }
        ]
      },
      {
        text: '开发者',
        items: [
          { text: '系统架构', link: '/developer/architecture' },
          { text: '后端', link: '/developer/backend' },
          { text: '前端', link: '/developer/frontend' },
          { text: 'API', link: '/developer/api' },
          { text: '数据库', link: '/developer/database' },
          { text: '插件', link: '/developer/plugins' },
          { text: '策略 SDK', link: '/developer/strategy-sdk' }
        ]
      },
      {
        text: '交易与风控',
        items: [
          { text: '模拟交易', link: '/trading/paper-trading' },
          { text: '实盘安全', link: '/trading/live-trading-safety' },
          { text: '风险控制', link: '/trading/risk-control' }
        ]
      },
      {
        text: '集成',
        items: [
          { text: 'OpenClaw', link: '/integrations/openclaw' },
          { text: '市场数据', link: '/integrations/market-data' },
          { text: '新闻上下文', link: '/integrations/news' },
          { text: '模型提供商', link: '/integrations/model-providers' }
        ]
      },
      {
        text: '运维',
        items: [
          { text: 'Docker', link: '/operations/docker' },
          { text: '环境变量', link: '/operations/environment' },
          { text: '测试', link: '/operations/testing' },
          { text: '安全', link: '/operations/security' },
          { text: '故障排查', link: '/operations/troubleshooting' }
        ]
      },
      {
        text: '路线图',
        items: [{ text: '路线图', link: '/roadmap/roadmap' }]
      }
    ],
    search: {
      provider: 'local'
    },
    socialLinks: []
  },
  markdown: {
    lineNumbers: true
  }
})

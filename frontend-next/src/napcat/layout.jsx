// Adapted from NapCat WebUI layouts/default.tsx (MIT, bietiaop).
import { Suspense, useLayoutEffect, useRef } from 'react'
import { BreadcrumbItem, Breadcrumbs } from '@heroui/breadcrumbs'
import { Button } from '@heroui/button'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import MenuRounded from '@mui/icons-material/MenuRounded'
import MenuOpenRounded from '@mui/icons-material/MenuOpenRounded'
import SideBar from './sidebar/index.jsx'
import { InlineLoading } from './page_loading'
import { useLinkClickHandler, useLocation } from 'react-router-dom'

export const navBreakpoint = '(max-width: 767px)'

export default function Layout({ items, active, brand, name, homeHref, username, onLogout, open, setOpen, status, isDark, toggleTheme, children }) {
  const title = items.find(item => item.key === active)?.label ?? name
  const contentRef = useRef(null)
  const reducedMotion = useReducedMotion()
  const duration = reducedMotion ? 0 : .25
  const { pathname } = useLocation()
  const close = () => setOpen(false)
  const navigateHome = useLinkClickHandler(homeHref)
  useLayoutEffect(() => { contentRef.current?.scrollTo(0, 0) }, [pathname])

  return <div className="nw-shell relative flex items-stretch overflow-hidden">
    <SideBar open={open} items={items} active={active} brand={brand} name={name} username={username} onLogout={onLogout} isDark={isDark} toggleTheme={toggleTheme}
      onClose={close} onNavigate={() => { if (window.matchMedia(navBreakpoint).matches) close() }} duration={duration} />
    <div ref={contentRef} className="flex-1 min-w-0 overflow-y-auto pb-10 md:pb-0">
      <header className="nw-header sticky top-2 z-30 flex items-center gap-2 m-2 mb-0 rounded-full backdrop-blur-lg">
        <Button isIconOnly radius="full" variant="light" data-nw-ui size="sm" aria-expanded={open} aria-controls="nw-sidebar"
          aria-label={open ? '收起导航' : '展开导航'} onPress={() => setOpen(!open)}>
          {open ? <MenuOpenRounded fontSize="small" /> : <MenuRounded fontSize="small" />}
        </Button>
        <Breadcrumbs aria-label="当前位置" size="sm">
          <BreadcrumbItem href={homeHref} onClick={navigateHome}>{name}</BreadcrumbItem>
          <BreadcrumbItem isCurrent>
            {reducedMotion ? title : <AnimatePresence mode="wait" initial={false}>
              <motion.span key={title} className="inline-block" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 6 }} transition={{ duration: duration / 2, ease: 'easeOut' }}>{title}</motion.span>
            </AnimatePresence>}
          </BreadcrumbItem>
        </Breadcrumbs>
        {status}
      </header>
      <Suspense key={pathname} fallback={<main className="nw-content"><InlineLoading /></main>}>
        <motion.main className="nw-content origin-top"
          initial={reducedMotion ? false : { opacity: 0, scale: 0.98 }}
          animate={{ opacity: 1, scale: 1 }} transition={{ duration: reducedMotion ? 0 : 0.4, ease: [0.16, 1, 0.3, 1] }}>
          <h1 className="sr-only">{title}</h1>
          {children}
        </motion.main>
      </Suspense>
    </div>
  </div>
}

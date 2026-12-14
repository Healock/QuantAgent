// Adapted from NapCat WebUI layouts/default.tsx (MIT, bietiaop).
import { Suspense, useCallback, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { BreadcrumbItem, Breadcrumbs } from '@heroui/breadcrumbs'
import { Button } from '@heroui/button'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import MenuRounded from '@mui/icons-material/MenuRounded'
import MenuOpenRounded from '@mui/icons-material/MenuOpenRounded'
import SideBar from './sidebar/index.jsx'
import { InlineLoading } from './page_loading'
import { useLinkClickHandler, useLocation } from 'react-router-dom'

const navBreakpoint = '(max-width: 767px)'
const mobileSnapshot = () => window.matchMedia(navBreakpoint).matches
const subscribeMobile = (listener) => {
  const media = window.matchMedia(navBreakpoint)
  media.addEventListener('change', listener)
  return () => media.removeEventListener('change', listener)
}

export default function Layout({ items, active, brand, name, homeHref, username, onLogout, status, isDark, toggleTheme, children }) {
  const title = items.find(item => item.key === active)?.label ?? name
  const contentRef = useRef(null)
  const toggleRef = useRef(null)
  const returnFocus = useRef(false)
  const mobile = useSyncExternalStore(subscribeMobile, mobileSnapshot)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [desktopOpen, setDesktopOpen] = useState(true)
  const modalNav = mobile && mobileOpen
  const open = mobile ? mobileOpen : desktopOpen
  const closeMobile = useCallback(() => setMobileOpen(false), [])
  const reducedMotion = useReducedMotion()
  const duration = reducedMotion ? 0 : .25
  const { pathname } = useLocation()
  const navigateHome = useLinkClickHandler(homeHref)
  useLayoutEffect(() => { contentRef.current?.scrollTo(0, 0) }, [pathname])
  useLayoutEffect(() => {
    if (!mobile) closeMobile()
  }, [mobile, closeMobile])
  useLayoutEffect(() => {
    if (!modalNav && returnFocus.current) toggleRef.current?.focus()
    returnFocus.current = modalNav
  }, [modalNav])

  return <div className="nw-shell relative flex items-stretch overflow-hidden">
    <SideBar open={open} items={items} active={active} brand={brand} name={name} username={username} onLogout={onLogout} isDark={isDark} toggleTheme={toggleTheme}
      modal={modalNav} onClose={closeMobile} onNavigate={mobile ? closeMobile : undefined} duration={duration} />
    <div ref={contentRef} inert={modalNav ? '' : undefined} className="flex-1 min-w-0 overflow-y-auto pb-10 md:pb-0">
      <header className="nw-header sticky top-2 z-30 flex items-center gap-2 m-2 mb-0 rounded-full backdrop-blur-lg">
        <Button ref={toggleRef} isIconOnly radius="full" variant="light" data-nw-ui size="sm" aria-expanded={open} aria-controls="nw-sidebar"
          aria-label={open ? '收起导航' : '展开导航'} onPress={() => {
            if (mobile) setMobileOpen(value => !value)
            else setDesktopOpen(value => !value)
          }}>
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

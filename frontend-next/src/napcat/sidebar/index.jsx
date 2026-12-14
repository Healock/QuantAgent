// Adapted from NapCat WebUI components/sidebar/index.tsx (MIT, bietiaop).
import { useLayoutEffect, useRef } from 'react'
import { FocusScope } from '@react-aria/focus'
import { Button } from '@heroui/button'
import clsx from 'clsx'
import { AnimatePresence, motion } from 'framer-motion'
import CloseRounded from '@mui/icons-material/CloseRounded'
import DarkModeOutlined from '@mui/icons-material/DarkModeOutlined'
import LightModeOutlined from '@mui/icons-material/LightModeOutlined'
import LogoutRounded from '@mui/icons-material/LogoutRounded'
import Menus from './menus.jsx'

export default function SideBar({ open, modal, items, active, brand, name, username, onClose, onNavigate, onLogout, duration, isDark, toggleTheme }) {
  const closeRef = useRef(null)
  useLayoutEffect(() => {
    if (modal) closeRef.current?.focus()
  }, [modal])

  return (
    <>
      <AnimatePresence initial={false}>
        {modal && (
          <motion.div
            className='fixed inset-y-0 left-[min(16rem,85vw)] right-0 nw-sidebar-overlay backdrop-blur-[1px] z-40 md:hidden'
            aria-hidden='true'
            onClick={onClose}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration }}
          />
        )}
      </AnimatePresence>
      <motion.aside
        id='nw-sidebar' role={modal ? 'dialog' : undefined} aria-modal={modal || undefined}
        aria-label={modal ? '工作台导航' : undefined} aria-hidden={!open} inert={open ? undefined : ''}
        onKeyDown={event => { if (modal && event.key === 'Escape') { event.stopPropagation(); onClose() } }}
        className={clsx('nw-sidebar-surface',
          'overflow-hidden fixed top-0 left-0 h-full z-50 md:static md:shrink-0 md:shadow-none rounded-r-2xl md:rounded-none',
          'backdrop-blur-xl',
          'md:bg-transparent md:backdrop-blur-none md:backdrop-saturate-100 md:shadow-none'
        )}
        initial={false}
        animate={{ width: open ? 'min(16rem, 85vw)' : 0 }}
        transition={{ duration, ease: 'easeOut' }}
        style={{ overflow: 'hidden' }}
      >
        <FocusScope contain={modal}>
          <motion.div className='w-[min(16rem,85vw)] flex flex-col items-stretch h-full z-30 relative float-right p-4'>
            <div className='flex items-center justify-between gap-2 ps-4 pe-2 my-8' onClick={event => {
              if (event.target.closest('a')) onNavigate?.()
            }}>
              {brand}
              {modal && <Button ref={closeRef} isIconOnly data-nw-ui radius='full' size='sm' variant='light'
                aria-label='关闭导航' onPress={onClose}>
                <CloseRounded fontSize='small' aria-hidden='true' />
              </Button>}
            </div>
            <div className='overflow-y-auto flex flex-col flex-1 px-2'>
              <Menus name={name} items={items} active={active} onNavigate={onNavigate} />
              <div className='mt-auto mb-10 md:mb-0 pt-4 space-y-3 px-2'>
                <Button
                  data-nw-ui
                  className='w-full nw-secondary-action font-medium backdrop-blur-sm'
                  radius='full'
                  variant='flat'
                  onPress={toggleTheme}
                  startContent={
                    !isDark ? <LightModeOutlined fontSize="small" /> : <DarkModeOutlined fontSize="small" />
                  }
                >
                  切换主题
                </Button>
                {onLogout && <Button
                  data-nw-ui
                  className='w-full mb-2 nw-secondary-action font-medium backdrop-blur-sm'
                  title={username}
                  radius='full'
                  variant='flat'
                  onPress={onLogout}
                  startContent={<LogoutRounded fontSize="small" />}
                >
                  退出登录
                </Button>}
              </div>
            </div>
          </motion.div>
        </FocusScope>
      </motion.aside>
    </>
  );
}

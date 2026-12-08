// Adapted from NapCat WebUI components/sidebar/index.tsx (MIT, bietiaop).
import { Button } from '@heroui/button'
import clsx from 'clsx'
import { AnimatePresence, motion } from 'framer-motion'
import DarkModeOutlined from '@mui/icons-material/DarkModeOutlined'
import LightModeOutlined from '@mui/icons-material/LightModeOutlined'
import LogoutRounded from '@mui/icons-material/LogoutRounded'
import Menus from './menus.jsx'

export default function SideBar({ open, items, active, brand, name, username, onClose, onNavigate, onLogout, duration, isDark, toggleTheme }) {
  return (
    <>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            className='fixed inset-y-0 left-64 right-0 nw-sidebar-overlay backdrop-blur-[1px] z-40 md:hidden'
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
        id='nw-sidebar' aria-hidden={!open} inert={open ? undefined : ''}
        className={clsx('nw-sidebar-surface',
          'overflow-hidden fixed top-0 left-0 h-full z-50 md:static md:shadow-none rounded-r-2xl md:rounded-none',
          'backdrop-blur-xl',
          'md:bg-transparent md:backdrop-blur-none md:backdrop-saturate-100 md:shadow-none'
        )}
        initial={false}
        animate={{ width: open ? '16rem' : 0 }}
        transition={{ duration, ease: 'easeOut' }}
        style={{ overflow: 'hidden' }}
      >
        <motion.div className='w-64 flex flex-col items-stretch h-full z-30 relative float-right p-4'>
          <div className='flex items-center justify-start gap-3 px-2 my-8 ml-2'>
            {brand}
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
      </motion.aside>
    </>
  );
}

// Adapted from NapCat WebUI components/theme-switch.tsx (MIT, bietiaop).
import { useSwitch } from '@heroui/switch'
import DarkModeOutlined from '@mui/icons-material/DarkModeOutlined'
import LightModeOutlined from '@mui/icons-material/LightModeOutlined'
import clsx from 'clsx'

export default function ThemeSwitch({ dark, toggleTheme, className }: { dark: boolean; toggleTheme: () => void; className?: string }) {
  const { Component, slots, getBaseProps, getInputProps, getWrapperProps } = useSwitch({
    isSelected: dark,
    onValueChange: toggleTheme,
    'aria-label': '深色模式',
  })

  return (
    <Component {...getBaseProps({ className: clsx('group cursor-pointer hover:opacity-80', className) })}>
      <span className='sr-only'><input {...getInputProps()} /></span>
      <div
        {...getWrapperProps()}
        className={slots.wrapper({
          class: '!m-0 !h-auto !w-auto !bg-transparent !p-0 flex items-center justify-center group-data-[focus-visible=true]:outline group-data-[focus-visible=true]:outline-2 group-data-[focus-visible=true]:outline-primary',
        })}
      >
        {dark ? <LightModeOutlined fontSize='small' /> : <DarkModeOutlined fontSize='small' />}
      </div>
    </Component>
  )
}

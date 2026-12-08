// Adapted from NapCat WebUI components/sidebar/menus.tsx (MIT, bietiaop).
import { Button } from '@heroui/button'
import clsx from 'clsx'
import { Link } from 'react-router-dom'

export default function Menus({ name, items, active, onNavigate }) {
  return <nav aria-label={`${name}导航`} className="flex flex-col flex-1 gap-2">
    {items.map(({ key, label, Icon, href }) => {
      const isActive = key === active
      return <Button
        key={key}
        as={Link}
        role="link"
        to={href}
        aria-current={isActive ? 'page' : undefined}
        onClick={onNavigate}
        className={clsx('nw-menu-item flex w-full items-center justify-start text-left',
          isActive ? 'bg-[var(--plum-4)] text-[var(--plum-12)] font-semibold' : 'text-[var(--mauve-11)] data-[hover=true]:bg-[var(--mauve-3)]')}
        startContent={Icon ? <Icon fontSize="small" aria-hidden="true" /> : undefined}
        endContent={<span aria-hidden="true" className={clsx('w-3 h-1.5 rounded-full ml-auto', isActive ? 'bg-[var(--plum-9)]' : 'bg-[var(--plum-6)]')} />}
        variant="light"
      >{label}</Button>
    })}
  </nav>
}

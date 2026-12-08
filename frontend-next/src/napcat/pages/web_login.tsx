// Adapted from NapCat WebUI pages/web_login.tsx (MIT, bietiaop).
import { useState, type FormEvent, type ReactNode } from 'react'
import { Button } from '@heroui/button'
import { CardBody, CardHeader } from '@heroui/card'
import { Input } from '@heroui/input'
import LockOutlined from '@mui/icons-material/LockOutlined'
import HoverEffectCard from '../effect_card'
import PureLayout from '../layouts/pure'
import ThemeSwitch from '../components/theme-switch'
import { motion, useReducedMotion } from 'framer-motion'

const fields = {
  label: 'nw-login-label',
  input: 'nw-input nw-login-input',
  inputWrapper: 'nw-login-input-box',
  innerWrapper: 'nw-login-input-inner',
}

interface LoginProps {
  name: string
  icon: ReactNode
  onSubmit: (token: string) => Promise<void>
  dark: boolean
  toggleTheme: () => void
}

export default function Login({ name, icon, onSubmit, dark, toggleTheme }: LoginProps) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const reducedMotion = useReducedMotion()
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const token = String(new FormData(event.currentTarget).get('token') ?? '').trim()
    setError('')
    setBusy(true)
    try {
      await onSubmit(token)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
      <PureLayout dark={dark}>
        <motion.div
          initial={reducedMotion ? false : { opacity: 0, y: 20, scale: 0.95 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: reducedMotion ? 0 : 0.25, ease: 'easeOut' }}
          className='w-[608px] max-w-full py-8 px-2 md:px-8 overflow-hidden'
        >
          <HoverEffectCard
            className='nw-auth-card items-center gap-4 pt-0 pb-6'
            lightClassName='nw-auth-light'
            shadow='none'
            maxXRotation={3}
            maxYRotation={3}
          >
            <CardHeader className='relative inline-block max-w-lg text-center justify-center'>
              <div className='flex items-center justify-center w-full gap-2 pt-10'>
                <span className='nw-auth-mark' aria-hidden='true'>{icon}</span>
                <div className='text-left'>
                  <h1 className='text-2xl font-bold text-[var(--mauve-12)]'>{name}</h1>
                  <span className='text-sm text-[var(--mauve-11)]'>管理员登录</span>
                </div>
              </div>
              <ThemeSwitch dark={dark} toggleTheme={toggleTheme}
                className='absolute right-4 top-4 text-[var(--mauve-11)]' />
            </CardHeader>

            <CardBody className='relative flex gap-5 py-5 px-5 md:px-10'>
              <form className="flex flex-col gap-4" onSubmit={submit}>
                <Input name="token" label="登录 Token" placeholder="输入登录 Token" autoComplete="current-password" autoFocus
                  isDisabled={busy} isRequired type="password" variant="flat" radius="lg" labelPlacement="inside"
                  classNames={fields} startContent={<LockOutlined aria-hidden="true" />} />
                {error && <p className="nw-error" role="alert">{error}</p>}
                <Button type="submit" color="primary" radius="full" className="mx-6 mt-4 text-base py-6" isLoading={busy} data-nw-ui>
                  {busy ? '正在验证…' : '登录'}
                </Button>
              </form>
              <p className="text-sm text-[var(--mauve-11)]">首次登录或忘记 Token？在容器终端运行 <code>token</code> 生成一个新的 Token。</p>
            </CardBody>
          </HoverEffectCard>
        </motion.div>
      </PureLayout>
  )
}

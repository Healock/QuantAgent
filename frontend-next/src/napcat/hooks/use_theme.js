import { useLayoutEffect, useState } from 'react'

export function useTheme(storageKey) {
  const [dark, setDark] = useState(() => {
    try {
      const stored = window.localStorage.getItem(storageKey)
      if (stored === 'dark' || stored === 'light') return stored === 'dark'
    } catch { /* Storage may be disabled. */ }
    return window.matchMedia('(prefers-color-scheme: dark)').matches
  })
  useLayoutEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    try { window.localStorage.setItem(storageKey, dark ? 'dark' : 'light') } catch { /* Keep the current theme. */ }
  }, [dark, storageKey])
  return { dark, toggleTheme: () => setDark(value => !value) }
}

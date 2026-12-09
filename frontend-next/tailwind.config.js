import { fileURLToPath } from 'node:url'
import { heroui } from '@heroui/theme'
import { amber, amberDark, jade, jadeDark, mauve, mauveDark, plum, plumDark, red, redDark } from '@radix-ui/colors'

function scale(palette, name) {
  return Object.fromEntries([50, 100, 200, 300, 400, 500, 600, 700, 800, 900].map((key, index) => [key, palette[`${name}${index + 3}`]]))
}

function theme(neutral, accent, success, warning, danger) {
  return { colors: {
    background: neutral.mauve2,
    foreground: neutral.mauve12,
    divider: neutral.mauve6,
    content1: neutral.mauve1,
    content2: neutral.mauve2,
    content3: neutral.mauve3,
    content4: neutral.mauve4,
    default: { ...scale(neutral, 'mauve'), DEFAULT: neutral.mauve4, foreground: neutral.mauve12 },
    primary: { ...scale(accent, 'plum'), DEFAULT: plum.plum11, foreground: plum.plum1 },
    secondary: { ...scale(accent, 'plum'), DEFAULT: accent.plum4, foreground: accent.plum12 },
    success: { ...scale(success, 'jade'), DEFAULT: success.jade9, foreground: jade.jade1 },
    warning: { ...scale(warning, 'amber'), DEFAULT: warning.amber9, foreground: amber.amber12 },
    danger: { ...scale(danger, 'red'), DEFAULT: red.red11, foreground: red.red1 },
    focus: accent.plum11,
  } }
}

export default {
  content: [
    fileURLToPath(new URL('./src/**/*.{js,jsx,ts,tsx}', import.meta.url)),
    fileURLToPath(new URL('./node_modules/@heroui/theme/dist/components/{breadcrumbs,button,card,form,input,listbox,modal,popover,ripple,scroll-shadow,select,spinner,tabs,toggle}.js', import.meta.url)),
  ],
  darkMode: 'class',
  theme: { extend: { fontFamily: { sans: ['var(--font-family-base)'], mono: ['var(--font-family-mono)'] } } },
  plugins: [heroui({ layout: { radius: { small: 'var(--nw-compact-radius)', medium: 'var(--nw-control-radius)', large: '1.25rem' } }, themes: {
    light: theme(mauve, plum, jade, amber, red),
    dark: theme(mauveDark, plumDark, jadeDark, amberDark, redDark),
  } })],
}

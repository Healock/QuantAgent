import type { ComponentType, ReactNode } from 'react';

export const navBreakpoint: string;
export default function Layout(props: {
  items: { key: string; label: string; href: string; Icon?: ComponentType<{ fontSize: 'small' }> }[];
  active: string;
  brand: ReactNode;
  name: string;
  homeHref: string;
  open: boolean;
  setOpen: (open: boolean) => void;
  status?: ReactNode;
  isDark: boolean;
  toggleTheme: () => void;
  children: ReactNode;
}): ReactNode;

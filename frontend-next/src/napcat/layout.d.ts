import type { ComponentType, ReactNode } from 'react';

export default function Layout(props: {
  items: { key: string; label: string; href: string; Icon?: ComponentType<{ fontSize: 'small' }> }[];
  active: string;
  brand: ReactNode;
  name: string;
  homeHref: string;
  status?: ReactNode;
  isDark: boolean;
  toggleTheme: () => void;
  children: ReactNode;
}): ReactNode;

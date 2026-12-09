// Adapted from NapCat WebUI components/switch_card.tsx (MIT, bietiaop).
import { Switch, type SwitchProps } from '@heroui/switch';

type Props = Pick<SwitchProps, 'name' | 'defaultSelected'> & { label: string };

export default function SwitchCard({ label, ...props }: Props) {
  return <Switch {...props} classNames={{
    base: 'flex-row-reverse w-full max-w-full bg-default-100/50 dark:bg-white/5 hover:bg-default-200/50 dark:hover:bg-white/10 ' +
      'justify-between rounded-xl gap-2 p-4 border border-transparent transition-all duration-200 ' +
      'data-[selected=true]:border-primary/50 data-[selected=true]:bg-primary/5 backdrop-blur-md',
    label: 'ms-0',
  }}>
    <span className="text-medium">{label}</span>
  </Switch>;
}

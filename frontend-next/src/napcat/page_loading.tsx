// NapCat WebUI components/page_loading.tsx, copyright 2024 bietiaop (MIT).
import { Spinner } from '@heroui/spinner';
import clsx from 'clsx';
import { useEffect, useState } from 'react';

export interface PageLoadingProps {
  loading?: boolean;
}
const PageLoading: React.FC<PageLoadingProps> = ({ loading }) => {
  return (
    <div
      role="status"
      className={clsx(
        'absolute top-0 left-0 w-full h-full bg-background/10 z-30 flex justify-center items-center backdrop-blur',
        {
          hidden: !loading,
        }
      )}
    >
      <Spinner size='lg' label='正在加载…' />
    </div>
  );
};

export function InlineLoading() {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setVisible(true), 400);
    return () => window.clearTimeout(timer);
  }, []);
  if (!visible) return null;
  return <div role="status" className="flex justify-center py-3">
    <span className="sr-only">正在读取数据…</span>
    <Spinner size="sm" aria-hidden="true" classNames={{ circle1: 'motion-reduce:animate-none', circle2: 'motion-reduce:animate-none' }} />
  </div>;
}

export default PageLoading;

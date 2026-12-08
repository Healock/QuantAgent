// NapCat WebUI components/page_loading.tsx, copyright 2024 bietiaop (MIT).
import { Spinner } from '@heroui/spinner';
import clsx from 'clsx';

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

export default PageLoading;

// Adapted from NapCat WebUI components/display_card/container.tsx (MIT, bietiaop).
import { Card, CardBody, CardFooter, CardHeader } from '@heroui/card';
import clsx from 'clsx';

export interface ContainerProps {
  title: React.ReactNode;
  action?: React.ReactNode;
  enableSwitch?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

const DisplayCardContainer: React.FC<ContainerProps> = ({
  title: _title,
  action,
  enableSwitch,
  children,
  className,
}) => {
  return (
    <Card className={clsx(
      'napcat-surface backdrop-blur-sm rounded-2xl overflow-hidden',
      className
    )} shadow='none'
    >
      <CardHeader className='p-4 pb-2 flex items-center justify-between gap-3'>
        <div className='flex-1 min-w-0 mr-2'>
          <div className='inline-flex items-center px-3 py-1 rounded-lg bg-[var(--plum-3)]'>
            <span className='font-bold text-[var(--plum-12)] text-sm truncate select-text'>
              {_title}
            </span>
          </div>
        </div>
        {enableSwitch && <div className='flex-shrink-0'>{enableSwitch}</div>}
      </CardHeader>
      <CardBody className='px-4 py-2 text-sm text-default-600'>{children}</CardBody>
      {action && <CardFooter className='px-4 pb-4 pt-2'>{action}</CardFooter>}
    </Card>
  );
};

export default DisplayCardContainer;

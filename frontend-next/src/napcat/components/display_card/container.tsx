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
      'napcat-surface nw-display-card backdrop-blur-sm rounded-[var(--nw-panel-radius)] overflow-hidden',
      className
    )} shadow='none'
    >
      <CardHeader className='px-[var(--nw-panel-inset)] pt-[var(--nw-panel-inset)] pb-2 flex items-start justify-between gap-3'>
        <div className='flex-1 min-w-0 mr-2'>
          <div className='inline-flex items-center px-2.5 py-1 rounded-[var(--nw-control-radius)] bg-[var(--plum-3)]'>
            <span className='font-bold text-[var(--plum-12)] text-sm truncate select-text'>
              {_title}
            </span>
          </div>
        </div>
        {enableSwitch && <div className='nw-edge-actions flex-shrink-0'>{enableSwitch}</div>}
      </CardHeader>
      <CardBody className={clsx('px-[var(--nw-panel-inset)] pt-2 text-sm text-default-600',
        action ? 'pb-2' : 'pb-[var(--nw-panel-inset)]')}>{children}</CardBody>
      {action && <CardFooter className='nw-edge-actions px-[var(--nw-panel-inset)] pb-[var(--nw-panel-inset)] pt-2'>{action}</CardFooter>}
    </Card>
  );
};

export default DisplayCardContainer;

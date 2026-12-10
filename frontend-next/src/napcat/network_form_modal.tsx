// Adapted from NapCat WebUI components/network_edit/modal.tsx (MIT, bietiaop).
import { Modal, ModalContent, ModalHeader, type ModalProps } from '@heroui/modal';
import type { ReactNode } from 'react';

type ConfigModalProps = Pick<ModalProps, 'size'> & {
  title: string;
  onClose: () => void;
  busy: boolean;
  children: ReactNode;
};

export default function ConfigModal({ title, onClose, busy, size = 'lg', children }: ConfigModalProps) {
  return <Modal isOpen backdrop="blur" isDismissable={false} isKeyboardDismissDisabled={busy}
    hideCloseButton size={size} scrollBehavior="inside" onOpenChange={open => { if (!open && !busy) onClose(); }}
    classNames={{ base: 'rounded-[var(--nw-panel-radius)]', header: 'px-[var(--nw-panel-inset)]',
      body: 'px-[var(--nw-panel-inset)]', footer: 'nw-edge-actions flex-wrap px-[var(--nw-panel-inset)] pb-[var(--nw-panel-inset)]' }}>
    <ModalContent>
      <ModalHeader className="flex flex-col gap-1">{title}</ModalHeader>
      {children}
    </ModalContent>
  </Modal>;
}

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
    hideCloseButton size={size} scrollBehavior="inside" onOpenChange={open => { if (!open && !busy) onClose(); }}>
    <ModalContent>
      <ModalHeader className="flex flex-col gap-1">{title}</ModalHeader>
      {children}
    </ModalContent>
  </Modal>;
}

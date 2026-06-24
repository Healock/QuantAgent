import React from 'react';
import { X } from 'lucide-react';
import { useI18n } from '../../i18n';

type BotModalFrameProps = {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  onClose: () => void;
  children: React.ReactNode;
};

export function BotModalFrame({ title, subtitle, actions, onClose, children }: BotModalFrameProps) {
  const { t } = useI18n();

  return (
    <div className="qc-modal-backdrop">
      <div className="neu-card qc-modal qc-modal--wide" role="dialog" aria-modal="true" aria-label={title}>
        <div className="qc-modal__header">
          <div>
            <h3 className="qc-modal__title">{title}</h3>
            {subtitle && <p className="qc-modal__subtitle">{subtitle}</p>}
          </div>
          <div className="qc-action-group">
            {actions}
            <button type="button" className="neu-btn qc-icon-btn" onClick={onClose} aria-label={t('common.close')}>
              <X size={18} />
            </button>
          </div>
        </div>
        {children}
      </div>
    </div>
  );
}

import React from 'react';
import { Key, LogOut, SlidersHorizontal, User } from 'lucide-react';
import { Link } from 'react-router-dom';
import { FormField, PageHeader, StatusBadge } from '../components/ui';
import { useI18n } from '../i18n';

const ProfilePage = () => {
  const { t } = useI18n();
  return (
    <div className="qc-page">
      <PageHeader
        icon={<User size={24} />}
        title={t('profile.title')}
        subtitle={t('profile.subtitle')}
      />

      <div className="qc-profile-layout">
        <section className="neu-card qc-profile-summary">
          <div className="neu-card-inset qc-avatar">
            <User size={38} />
          </div>
          <div>
            <h2>Healock</h2>
            <StatusBadge tone="success">System Admin</StatusBadge>
          </div>
          <div className="qc-profile-actions">
            <Link className="neu-btn" to="/profile/preferences">
              <SlidersHorizontal size={16} /> {t('profile.userPreferences')}
            </Link>
            <button className="neu-btn qc-danger">
              <LogOut size={16} /> {t('profile.logout')}
            </button>
          </div>
        </section>

        <section className="neu-card qc-form-section">
          <h3 className="qc-section-title"><Key size={20} /> {t('profile.apiKeyTitle')}</h3>
          <p className="qc-muted">
            {t('profile.apiKeyHelp')}
          </p>
          <FormField label="Master Token">
            <div className="qc-input-action">
              <input className="neu-input" readOnly value="qc_live_8f92a3b1c4d5e6f7a8b9c0d1e2f3a4b5" />
              <button className="neu-btn">{t('common.copy')}</button>
            </div>
          </FormField>
          <div className="qc-divider" />
          <FormField label={t('profile.changePassword')}>
            <div className="qc-input-action">
              <input type="password" className="neu-input" placeholder={t('profile.newPassword')} />
              <button className="neu-btn qc-btn-primary">{t('common.update')}</button>
            </div>
          </FormField>
        </section>
      </div>
    </div>
  );
};

export default ProfilePage;

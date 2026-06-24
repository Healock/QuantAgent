import React from 'react';
import { Settings, Save, Shield, Bell } from 'lucide-react';
import { useI18n } from '../i18n';

const ConfigPage = () => {
  const { t } = useI18n();

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', height: '100%', overflowY: 'auto', paddingRight: '10px' }}>
      <h2 style={{ color: 'var(--text-main)', margin: '0 0 10px 10px', display: 'flex', alignItems: 'center', gap: '10px' }}>
        <Settings /> {t('config.title')}
      </h2>

      <div style={{ display: 'flex', gap: '25px', flexWrap: 'wrap' }}>
        <div className="neu-card" style={{ flex: '1 1 400px', padding: '30px', borderRadius: '30px' }}>
          <h3 style={{ margin: '0 0 20px 0', display: 'flex', alignItems: 'center', gap: '8px', color: '#d32f2f' }}>
            <Shield size={20}/> {t('config.riskTitle')}
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '15px' }}>
            <div>
              <label style={{ display: 'block', fontWeight: 'bold', marginBottom: '5px', fontSize: '14px' }}>{t('config.maxLeverage')}</label>
              <input type="number" className="neu-input" style={{ width: '100%' }} defaultValue={5} />
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginTop: '10px' }}>
              <input type="checkbox" defaultChecked style={{ width: '18px', height: '18px' }}/>
              <label style={{ fontSize: '14px', fontWeight: 'bold' }}>{t('config.forcePaper')}</label>
            </div>
          </div>
        </div>

        <div className="neu-card" style={{ flex: '1 1 400px', padding: '30px', borderRadius: '30px' }}>
          <h3 style={{ margin: '0 0 20px 0', display: 'flex', alignItems: 'center', gap: '8px', color: '#007bff' }}>
            <Bell size={20}/> {t('config.webhooksTitle')}
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '15px' }}>
            <div>
              <label style={{ display: 'block', fontWeight: 'bold', marginBottom: '5px', fontSize: '14px' }}>{t('config.telegramToken')}</label>
              <input type="text" className="neu-input" style={{ width: '100%' }} placeholder="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11" />
            </div>
            <div>
              <label style={{ display: 'block', fontWeight: 'bold', marginBottom: '5px', fontSize: '14px' }}>{t('config.chatId')}</label>
              <input type="text" className="neu-input" style={{ width: '100%' }} placeholder={t('config.chatIdPlaceholder')} />
            </div>
          </div>
        </div>
      </div>

      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '10px' }}>
        <button className="neu-btn" style={{ display: 'flex', alignItems: 'center', gap: '8px', background: '#3e3e5f', color: '#fff', padding: '10px 25px' }}>
          <Save size={18}/> {t('config.saveGlobal')}
        </button>
      </div>
    </div>
  );
};

export default ConfigPage;

import CodeMirror from '@uiw/react-codemirror';
import { python } from '@codemirror/lang-python';
import { oneDark } from '@codemirror/theme-one-dark';
import { useTheme } from './ThemeProvider';
import { useI18n } from '../i18n';

export function StrategyCodeEditor({
  value,
  onChange,
  validationErrors = [],
  readOnly = false,
}: {
  value: string;
  onChange: (value: string) => void;
  validationErrors?: string[];
  readOnly?: boolean;
}) {
  const { theme } = useTheme();
  const { t } = useI18n();

  return (
    <div className="qc-strategy-editor">
      <label className="qc-label" htmlFor="strategy-python-editor">{t('strategyEditor.source')}</label>
      <CodeMirror
        id="strategy-python-editor"
        aria-label={t('strategyEditor.source')}
        value={value}
        minHeight="420px"
        height="min(56vh, 620px)"
        theme={theme === 'dark' ? oneDark : undefined}
        extensions={[python()]}
        editable={!readOnly}
        onChange={onChange}
        basicSetup={{ lineNumbers: true, highlightActiveLine: true, foldGutter: true }}
      />
      {validationErrors.length > 0 && (
        <div className="qc-editor-errors" role="alert">
          {validationErrors.map(error => <div key={error}>{error}</div>)}
        </div>
      )}
    </div>
  );
}

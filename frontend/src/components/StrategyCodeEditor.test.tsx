import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { StrategyCodeEditor } from './StrategyCodeEditor';
import { ThemeProvider } from './ThemeProvider';
import { I18nProvider } from '../i18n';

describe('StrategyCodeEditor', () => {
  it('labels editable Python source and exposes validation errors', () => {
    render(
      <I18nProvider>
        <ThemeProvider>
          <StrategyCodeEditor
            value="STRATEGY = None"
            onChange={vi.fn()}
            validationErrors={['Line 2: STRATEGY export missing']}
          />
        </ThemeProvider>
      </I18nProvider>,
    );

    expect(screen.getByLabelText('Python 策略源码')).toBeInTheDocument();
    expect(screen.getByText('Line 2: STRATEGY export missing')).toBeInTheDocument();
  });
});

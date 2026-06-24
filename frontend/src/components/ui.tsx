import React, { useState } from 'react';
import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import IconButton from '@mui/material/IconButton';
import InputAdornment from '@mui/material/InputAdornment';
import InputBase from '@mui/material/InputBase';
import Paper from '@mui/material/Paper';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableContainer from '@mui/material/TableContainer';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import Typography from '@mui/material/Typography';
import Close from '@mui/icons-material/Close';
import Visibility from '@mui/icons-material/Visibility';
import VisibilityOff from '@mui/icons-material/VisibilityOff';
import { useI18n } from '../i18n';

type Tone = 'info' | 'success' | 'warning' | 'danger';

const severityByTone: Record<Tone, 'info' | 'success' | 'warning' | 'error'> = {
  info: 'info',
  success: 'success',
  warning: 'warning',
  danger: 'error',
};

const buttonColorByTone: Record<Tone, 'primary' | 'success' | 'warning' | 'error'> = {
  info: 'primary',
  success: 'success',
  warning: 'warning',
  danger: 'error',
};

export function PageHeader({
  icon,
  title,
  subtitle,
  actions,
}: {
  icon?: React.ReactNode;
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <Box component="header" className="qc-page-header">
      <Box>
        <Typography variant="h4" component="h2" className="qc-page-title">{icon}{title}</Typography>
        {subtitle && <Typography className="qc-page-subtitle" color="text.secondary">{subtitle}</Typography>}
      </Box>
      {actions && <Box className="qc-action-group">{actions}</Box>}
    </Box>
  );
}

export function Panel({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <Paper component="section" className={`neu-card qc-panel ${className}`.trim()}>{children}</Paper>;
}

export function MetricCard({ label, value, tone = 'info' }: { label: React.ReactNode; value: React.ReactNode; tone?: Tone }) {
  return (
    <Paper className="neu-card-inset qc-metric" sx={{ p: 2 }}>
      <Typography component="strong" className={`qc-${tone}`} variant="h6">{value}</Typography>
      <Typography component="span" color="text.secondary">{label}</Typography>
    </Paper>
  );
}

export function ActionButton({
  children,
  tone = 'info',
  className = '',
  ...props
}: React.ComponentProps<typeof Button> & { tone?: Tone }) {
  return (
    <Button
      type="button"
      variant={tone === 'info' ? 'outlined' : 'contained'}
      color={buttonColorByTone[tone]}
      className={`neu-btn qc-btn-${tone} ${className}`.trim()}
      {...props}
    >
      {children}
    </Button>
  );
}

export function StatusBadge({ children, tone = 'info' }: { children: React.ReactNode; tone?: Tone }) {
  return (
    <Chip
      size="small"
      label={children}
      color={severityByTone[tone]}
      className={`qc-status-pill qc-status-pill--${tone}`}
    />
  );
}

export function FeedbackBanner({ children, tone = 'info' }: { children: React.ReactNode; tone?: Tone }) {
  return (
    <Alert severity={severityByTone[tone]} className={`neu-alert qc-feedback qc-feedback--${tone}`} role="alert">
      {children}
    </Alert>
  );
}

export function EmptyState({ children }: { children: React.ReactNode }) {
  return <Paper className="neu-card-inset qc-empty">{children}</Paper>;
}

type DataTableColumn<Row> = {
  key: string;
  header: React.ReactNode;
  render: (row: Row) => React.ReactNode;
};

export function DataTable<Row>({
  columns,
  rows,
  empty,
  rowKey,
}: {
  columns: DataTableColumn<Row>[];
  rows: Row[];
  empty?: React.ReactNode;
  rowKey?: (row: Row, index: number) => React.Key;
}) {
  const { t } = useI18n();
  const emptyContent = empty ?? t('common.noData');
  return (
    <TableContainer className="qc-table-wrap" component={Paper}>
      <Table className="qc-data-table" size="small">
        <TableHead>
          <TableRow>{columns.map(column => <TableCell key={column.key}>{column.header}</TableCell>)}</TableRow>
        </TableHead>
        <TableBody>
          {rows.length === 0 ? (
            <TableRow><TableCell className="qc-empty" colSpan={columns.length}>{emptyContent}</TableCell></TableRow>
          ) : rows.map((row, index) => (
            <TableRow key={rowKey ? rowKey(row, index) : index}>
              {columns.map(column => <TableCell key={column.key}>{column.render(row)}</TableCell>)}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  );
}

export function Modal({
  title,
  subtitle,
  onClose,
  children,
  footer,
  wide = false,
}: {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
  wide?: boolean;
}) {
  const { t } = useI18n();
  return (
    <Box className="qc-modal-backdrop" role="presentation" onClick={onClose}>
      <Paper
        component="section"
        className={`MuiDialog-paper neu-card qc-modal ${wide ? 'qc-modal--wide' : ''}`.trim()}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : undefined}
        onClick={event => event.stopPropagation()}
      >
        <Box component="header" className="qc-modal__header">
        <Box>
          <Typography className="qc-modal__title" variant="h6">{title}</Typography>
          {subtitle && <Typography className="qc-page-subtitle" color="text.secondary">{subtitle}</Typography>}
        </Box>
        <IconButton type="button" className="neu-btn qc-icon-btn" aria-label={t('common.close')} onClick={onClose}>
          <Close fontSize="small" />
        </IconButton>
        </Box>
        <Box className="qc-modal__body">{children}</Box>
        {footer && <Box component="footer" className="qc-modal__footer">{footer}</Box>}
      </Paper>
    </Box>
  );
}

export function FormField({ label, hint, children }: { label: React.ReactNode; hint?: React.ReactNode; children: React.ReactNode }) {
  return (
    <Box component="label" className="qc-form-field">
      <Typography component="span" className="qc-label">{label}</Typography>
      {children}
      {hint && <Typography component="small" className="qc-field-hint">{hint}</Typography>}
    </Box>
  );
}

export function SecretField({ value, ariaLabel }: { value: string; ariaLabel: string }) {
  const [visible, setVisible] = useState(false);
  const { t } = useI18n();

  return (
    <Box className="qc-secret-field">
      <InputBase
      className="qc-secret-field"
      type={visible ? 'text' : 'password'}
      value={value}
      aria-label={ariaLabel}
      inputProps={{ readOnly: true, 'aria-label': ariaLabel }}
      fullWidth
      endAdornment={
        <InputAdornment position="end">
          <IconButton
            type="button"
            className="neu-btn qc-icon-btn"
            aria-label={visible ? t('common.hideSecret') : t('common.showSecret')}
            onClick={() => setVisible(current => !current)}
            edge="end"
          >
            {visible ? <VisibilityOff fontSize="small" /> : <Visibility fontSize="small" />}
          </IconButton>
        </InputAdornment>
      }
      />
    </Box>
  );
}

// Adapted from NapCat WebUI components/chat_input/index.tsx (MIT, bietiaop).
import { Button } from '@heroui/button';
import type { KeyboardEvent } from 'react';
import SendRounded from '@mui/icons-material/SendRounded';
import { ConfigTextarea } from '../network_edit/fields';

type Props = {
  label: string;
  text: string;
  onTextChange: (value: string) => void;
  onSend: () => void;
  disabled: boolean;
  busy: boolean;
  canSubmit?: boolean;
  placeholder?: string;
  onShortcut?: (event: KeyboardEvent) => void;
};

export default function ChatInput({ label, text, onTextChange, onSend, disabled, busy, canSubmit = !!text.trim(), placeholder, onShortcut }: Props) {
  return <form className="flex w-full min-w-0 items-end gap-2" onSubmit={event => { event.preventDefault(); if (!disabled && !busy && canSubmit) onSend(); }}>
    <ConfigTextarea aria-label={label} placeholder={placeholder ?? (disabled ? '沙盒暂不可发送' : '输入消息')} value={text} onValueChange={onTextChange}
      isDisabled={disabled || busy} minRows={1} maxRows={4} maxLength={2000} size="sm"
      onKeyDown={event => {
        if (event.nativeEvent.isComposing || event.keyCode === 229) return;
        onShortcut?.(event);
        if (!event.defaultPrevented && event.key === 'Enter' && !event.shiftKey) {
          event.preventDefault();
          if (!disabled && !busy && !event.repeat && canSubmit) onSend();
        }
      }} />
    <Button type="submit" data-nw-ui aria-label="发送" title="发送" color="primary" variant="flat" size="sm" isIconOnly
      className="h-9 w-9 shrink-0" isLoading={busy} isDisabled={disabled || busy || !canSubmit}>
      <SendRounded fontSize="small" aria-hidden="true" />
    </Button>
  </form>;
}

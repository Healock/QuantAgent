// Adapted from NapCat WebUI components/chat_input/index.tsx (MIT, bietiaop).
import { Button } from '@heroui/button';
import SendRounded from '@mui/icons-material/SendRounded';
import { ConfigTextarea } from '../network_edit/fields';

type Props = {
  label: string;
  text: string;
  onTextChange: (value: string) => void;
  onSend: () => void;
  disabled: boolean;
  busy: boolean;
};

export default function ChatInput({ label, text, onTextChange, onSend, disabled, busy }: Props) {
  return <form className="flex w-full min-w-0 items-end gap-2" onSubmit={event => { event.preventDefault(); onSend(); }}>
    <ConfigTextarea aria-label={label} placeholder={disabled ? '沙盒暂不可发送' : '输入消息'} value={text} onValueChange={onTextChange}
      isDisabled={disabled || busy} minRows={1} maxRows={4} maxLength={2000} size="sm"
      onKeyDown={event => {
        if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
          event.preventDefault();
          if (!disabled && !busy && !event.repeat && text.trim()) onSend();
        }
      }} />
    <Button type="submit" data-nw-ui aria-label="发送" title="发送" color="primary" variant="flat" size="sm" isIconOnly
      className="h-9 w-9 shrink-0" isLoading={busy} isDisabled={disabled || busy || !text.trim()}>
      <SendRounded fontSize="small" aria-hidden="true" />
    </Button>
  </form>;
}

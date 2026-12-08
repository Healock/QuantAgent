// Adapted from NapCat WebUI components/network_edit/generic_form.tsx (MIT, bietiaop).
import { Input, Textarea, type InputProps, type TextAreaProps } from '@heroui/input';
import { Select, SelectItem, type SelectProps } from '@heroui/select';

const control = 'bg-[var(--mauve-3)] border-[.5px] border-solid border-[var(--mauve-6)] data-[hover=true]:bg-[var(--mauve-4)]';
const fields = {
  inputWrapper: control,
  input: 'bg-transparent text-default-700 placeholder:text-default-400',
};

export function ConfigInput(props: InputProps) {
  return <Input {...props} classNames={fields} />;
}

export function ConfigTextarea({ monospace, ...props }: TextAreaProps & { monospace?: boolean }) {
  return <Textarea {...props} classNames={monospace ? { ...fields, input: `${fields.input} font-mono` } : fields} />;
}

type ConfigSelectProps = Omit<SelectProps, 'children' | 'selectedKeys' | 'onSelectionChange' | 'value'> & {
  value: string;
  onValueChange: (value: string) => void;
  options: { key: string; label: string }[];
};

export function ConfigSelect({ value, onValueChange, options, ...props }: ConfigSelectProps) {
  return <Select {...props} aria-disabled={props.isDisabled || undefined}
    selectedKeys={options.some(option => option.key === value) ? [value] : []}
    onSelectionChange={keys => { if (keys !== 'all') onValueChange(String(keys.values().next().value ?? '')); }}
    classNames={{ trigger: control, value: 'text-default-700' }}>
    {options.map(option => <SelectItem key={option.key}>{option.label}</SelectItem>)}
  </Select>;
}

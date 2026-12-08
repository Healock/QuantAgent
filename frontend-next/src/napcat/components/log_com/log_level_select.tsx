// Adapted from NapCat WebUI components/log_com/log_level_select.tsx (MIT, bietiaop).
import { LogLevel, type LogSelection } from '../../utils/log';
import { Select, SelectItem } from '@heroui/select';


const LogLevelSelect = (props: { selectedKeys: LogSelection; onSelectionChange: (keys: LogSelection) => void }) => {
  const { selectedKeys, onSelectionChange } = props;
  return (
    <Select
      selectedKeys={selectedKeys}
      onSelectionChange={onSelectionChange}
      label='日志级别'
      renderValue={items => items.length === Object.keys(LogLevel).length ? '全部级别' : items.map(item => item.textValue).join('、')}
      selectionMode='multiple'
      disallowEmptySelection
      aria-label='日志级别'
      classNames={{
        label: 'mb-2',
        trigger: 'bg-default-100/50 backdrop-blur-sm hover:!bg-default-200/50',
        popoverContent: 'bg-opacity-50 backdrop-blur-sm',
      }}
      size='sm'
      items={[
        { label: 'Debug', value: LogLevel.DEBUG },
        { label: 'Info', value: LogLevel.INFO },
        { label: 'Success', value: LogLevel.SUCCESS },
        { label: 'Warn', value: LogLevel.WARN },
        { label: 'Error', value: LogLevel.ERROR },
        { label: 'Critical', value: LogLevel.FATAL },
        { label: 'Other', value: LogLevel.OTHER },
      ]}
    >
      {(item) => (
        <SelectItem key={item.value}>
          {item.label}
        </SelectItem>
      )}
    </Select>
  );
};

export default LogLevelSelect;

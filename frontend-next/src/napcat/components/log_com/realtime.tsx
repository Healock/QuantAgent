// Adapted from NapCat WebUI components/log_com/realtime.tsx (MIT, bietiaop).
import { Button } from '@heroui/button'
import { useEffect, useRef, useState } from 'react'
import DownloadOutlined from '@mui/icons-material/DownloadOutlined'
import { colorizeLogLevelWithTag } from '../../utils/terminal'
import XTerm, { type XTermRef } from '../xterm'
import LogLevelSelect from './log_level_select'
import { allLogLevels, downloadLogs, logText, matchesLevel, type LogEntry, type LogSelection, type SubscribeToLogs } from '../../utils/log'

export default function RealTimeLogs({ subscribe, filename }: { subscribe: SubscribeToLogs; filename: string }) {
  const Xterm = useRef<XTermRef>(null)
  const [logLevel, setLogLevel] = useState<LogSelection>(allLogLevels)
  const [dataArr, setDataArr] = useState<LogEntry[]>([])
  const [status, setStatus] = useState('')
  const [version, setVersion] = useState(0)
  const visible = dataArr.filter(log => matchesLevel(log, logLevel))
  useEffect(() => {
    return subscribe((entries, reset) => setDataArr(previous => reset ? entries : [...previous, ...entries].slice(-300)), setStatus)
  }, [subscribe, version])
  const output = visible.map(log => colorizeLogLevelWithTag(logText(log), log.level)).join('\r\n')
  useEffect(() => {
    Xterm.current?.replace(output || '暂无日志，新的记录会自动显示。')
  }, [output])

  return <>
    <div className="napcat-log-toolbar nw-compact-frame nw-edge-actions flex flex-wrap items-center gap-2 backdrop-blur-sm">
      <div className="w-52"><LogLevelSelect selectedKeys={logLevel} onSelectionChange={setLogLevel} /></div>
      <Button data-nw-ui className="shrink-0" onPress={() => downloadLogs(visible, filename)} isDisabled={!visible.length} startContent={<DownloadOutlined fontSize="small" />} color="primary" variant="flat">下载日志</Button>
      <Button data-nw-ui variant="light" onPress={() => setVersion(current => current + 1)}>重新连接</Button>
      <Button data-nw-ui variant="light" isDisabled={!dataArr.length} onPress={() => setDataArr([])}>清空视图</Button>
      {status && <p role="status" className="text-sm">{status}</p>}
    </div>
    <div className="flex-1 min-h-0 overflow-hidden"><XTerm ref={Xterm} aria-label="实时日志输出" /></div>
  </>
}

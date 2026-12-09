// Adapted from NapCat WebUI components/log_com/history.tsx (MIT, bietiaop).
import { Button } from '@heroui/button'
import { Card, CardBody, CardHeader } from '@heroui/card'
import { Select, SelectItem } from '@heroui/select'
import { useEffect, useRef, useState } from 'react'
import { colorizeLogLevelWithTag } from '../../utils/terminal'
import XTerm, { type XTermRef } from '../xterm'
import PageLoading from '../../page_loading'
import LogLevelSelect from './log_level_select'
import { allLogLevels, downloadLogs, logText, matchesLevel, type LogEntry, type LogSelection } from '../../utils/log'

export default function HistoryLogs({ loadHistory, filename, pageSize }: {
  loadHistory: (signal: AbortSignal) => Promise<LogEntry[]>; filename: string; pageSize: number;
}) {
  const Xterm = useRef<XTermRef>(null)
  const [logLevel, setLogLevel] = useState<LogSelection>(allLogLevels)
  const [source, selectSource] = useState('')
  const [page, setPage] = useState(1)
  const [version, refresh] = useState(0)
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const sources = [...new Set(logs.map(log => log.source))].sort()
  const selectedSource = sources.includes(source) ? source : ''
  const filtered = logs.filter(log => (!selectedSource || log.source === selectedSource) && matchesLevel(log, logLevel))
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize))
  const currentPage = Math.min(page, pageCount)
  const pageEnd = filtered.length - (currentPage - 1) * pageSize
  const visible = filtered.slice(Math.max(0, pageEnd - pageSize), pageEnd)

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    loadHistory(controller.signal).then(data => {
      if (!controller.signal.aborted) {
        setLogs(data)
        setPage(1)
      }
    }).catch(err => {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : '无法读取系统日志。')
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [loadHistory, version])
  const output = visible.map(log => colorizeLogLevelWithTag(logText(log), log.level)).join('\r\n')
  useEffect(() => {
    Xterm.current?.replace(loading ? '' : output || '暂无符合条件的日志')
  }, [loading, output])

  return <Card className="napcat-log-toolbar nw-display-card w-full h-full min-h-0 rounded-[var(--nw-panel-radius)]" shadow="none">
    <CardHeader className="nw-edge-actions flex flex-wrap gap-2 px-[var(--nw-panel-inset)] pt-[var(--nw-panel-inset)]">
      <Select className="w-44" size="sm" label="来源" selectedKeys={[selectedSource ? `source:${selectedSource}` : 'all']}
        onSelectionChange={keys => { const key = keys === 'all' ? '' : String([...keys][0] ?? '');
          selectSource(key.startsWith('source:') ? key.slice(7) : '');
          setPage(1);
        }}>
        {[<SelectItem key="all">全部来源</SelectItem>, ...sources.map(item => <SelectItem key={`source:${item}`}>{item}</SelectItem>)]}
      </Select>
      <div className="w-52"><LogLevelSelect selectedKeys={logLevel} onSelectionChange={keys => { setLogLevel(keys); setPage(1) }} /></div>
      <div className="flex flex-wrap gap-2 ml-auto">
        <Button data-nw-ui onPress={() => downloadLogs(visible, filename)} isDisabled={loading || !!error || !visible.length} size="sm" variant="flat" color="primary">下载日志</Button>
        <Button data-nw-ui onPress={() => refresh(current => current + 1)} size="sm" variant="flat">刷新日志</Button>
      </div>
    </CardHeader>
    <CardBody className="relative flex-1 min-h-0">
      {error && <p className="nw-error" role="alert">{error}</p>}
      <PageLoading loading={loading} />
      <XTerm className="flex-1 min-h-0" ref={Xterm} aria-label="历史日志输出" />
    </CardBody>
    <div className="nw-edge-actions flex w-full items-center justify-end gap-2 px-[var(--nw-panel-inset)] pb-[var(--nw-panel-inset)] pt-2">
      <Button data-nw-ui size="sm" variant="flat" isDisabled={currentPage === 1 || loading} onPress={() => setPage(currentPage - 1)}>上一页</Button>
      <span className="text-xs">第 {currentPage} / {pageCount} 页</span>
      <Button data-nw-ui size="sm" variant="flat" isDisabled={currentPage >= pageCount || loading} onPress={() => setPage(currentPage + 1)}>下一页</Button>
    </div>
  </Card>
}

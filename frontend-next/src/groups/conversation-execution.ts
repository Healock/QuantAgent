import type { TimelineEvent } from './api';

type ModelEvent = Extract<TimelineEvent, { kind: 'model_request' }>;
type ToolCall = Extract<TimelineEvent, { kind: 'tool_call' }>;
type ToolResult = Extract<TimelineEvent, { kind: 'tool_result' }>;
export type ToolExecution = { call: ToolCall; result?: ToolResult } | { call?: undefined; result: ToolResult };
export type Execution = { anchor: ModelEvent | ToolCall | ToolResult; model?: ModelEvent; tools: ToolExecution[] };
type Message = Exclude<TimelineEvent, ModelEvent | ToolCall | ToolResult>;

export function conversationRows(events: TimelineEvent[]) {
  const rows: ({ event: Message; execution?: undefined } | { event: Execution['anchor']; execution: Execution })[] = [];
  let execution: Execution | undefined;
  for (const event of events) {
    if (execution && event.work_id !== execution.anchor.work_id) execution = undefined;
    if (event.kind === 'model_request') {
      execution = { anchor: event, model: event, tools: [] };
      rows.push({ event, execution });
    } else if (event.kind === 'tool_call' || event.kind === 'tool_result') {
      if (!execution) {
        execution = { anchor: event, tools: [] };
        rows.push({ event, execution });
      }
      if (event.kind === 'tool_call') execution.tools.push({ call: event });
      else {
        const pending = execution.tools.filter(tool => tool.call && !tool.result);
        const id = event.data.call_id;
        // Older records have no call IDs. Never guess which parallel call produced a result.
        const match = id ? pending.find(tool => tool.call?.data.call_id === id) :
          pending.length === 1 && !pending[0].call?.data.call_id ? pending[0] : undefined;
        if (match) match.result = event;
        else execution.tools.push({ result: event });
      }
    } else {
      if (event.kind === 'status' || event.kind === 'user_message') execution = undefined;
      if (event.kind !== 'status' || event.data.status === 'retrying' || event.data.status === 'failed' && event.data.reason) {
        rows.push({ event });
      }
    }
  }
  return rows;
}

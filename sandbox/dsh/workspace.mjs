import { request } from 'node:http';
import { defineTool } from '@deepseek-ai/dsh-tools';

export const name = 'qa-workspace';
export const inject = ['tools'];
const str = (description, required = false) => ({ type: 'string', description, ...(required ? { required } : {}) });
const id = { type: 'integer', description: 'The exact workspace revision ID' };

function call(tool, args, signal) {
  return new Promise((resolve, reject) => {
    const req = request({ socketPath: '/workspace/model.sock', path: '/qa/workspace', method: 'POST', signal,
      headers: { 'content-type': 'application/json' } }, async response => {
      try {
        let body = '';
        response.setEncoding('utf8');
        for await (const text of response) {
          body += text;
          if (body.length > 128_000) throw new Error('WORKSPACE_TOOL_OUTPUT_LIMIT');
        }
        const result = JSON.parse(body);
        if (response.statusCode !== 200) throw new Error(result.error ?? 'WORKSPACE_TOOL_FAILED');
        resolve(JSON.stringify(result.data));
      } catch (error) { reject(error); }
    });
    req.on('error', reject);
    req.end(JSON.stringify({ tool, args }));
  });
}

export function apply(ctx) {
  const definitions = [
    ['qa_workspace', 'Search/read shared versioned research or publish a Markdown note; blind review is read-only.', {
      operation: str('search, read, or publish', true), query: str('Search text'), id,
      title: str('Note title'), body: str('Note body'), document_id: str('Existing document UUID to add a revision'),
    }],
    ['qa_watch', 'Replace researcher watch rules for this group. Use only the configured market and timeframe. ' +
      'Kinds: price_cross (price, direction above/below), range_break (bars 5-50, direction above/below), ' +
      'volume_spike (bars 5-50, multiple >1), news_match (keyword). Up to 12.', {
      rules: { type: 'array', required: true, items: { type: 'object', additionalProperties: true, properties: {
        kind: str('Rule kind', true), price: { type: 'number' }, direction: str('above or below'),
        bars: { type: 'integer' }, multiple: { type: 'number' }, keyword: str('Keyword'),
      } } },
    }],
    ['qa_strategy', 'Get the strategy SDK contract and EMA/MACD examples, or save a Python strategy revision without activating it.', {
      operation: str('contract or publish', true), title: str('Strategy title'), code: str('SDK Python code'),
      document_id: str('Existing strategy document UUID to add a revision'),
    }],
    ['qa_backtest', 'Validate and backtest one saved strategy revision using the platform runner and this task’s closed market data.', {
      id: { ...id, required: true },
    }],
  ];
  for (const [tool, description, parameters] of definitions) {
    ctx.tools.register(defineTool({ name: tool, description, parameters,
      output: { schema: { type: 'string' }, render: (_args, text) => [{ type: 'text', text }] },
      execute: (args, exec) => call(tool, args, exec.signal),
    }));
  }
}

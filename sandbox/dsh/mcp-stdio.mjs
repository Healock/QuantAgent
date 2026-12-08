import { request } from 'node:http';
import { createInterface } from 'node:readline';

// The sandbox stdio bridge knows only the transport. Tool definitions and execution live in QuantAgent.
function relay(message, signal) {
  return new Promise((resolve, reject) => {
    const req = request({ socketPath: '/workspace/model.sock', method: 'POST', path: '/qa/mcp', signal,
      headers: { 'content-type': 'application/json' } }, async (reply) => {
      try {
        if (reply.statusCode === 204) return resolve(null);
        if (reply.statusCode !== 200) throw new Error('MCP broker unavailable');
        const chunks = [];
        let size = 0;
        for await (const chunk of reply) {
          if ((size += chunk.length) > 256 * 1024) throw new Error('MCP response too large');
          chunks.push(chunk);
        }
        resolve(JSON.parse(Buffer.concat(chunks).toString('utf8')));
      } catch (error) { reject(error); }
    });
    req.on('error', reject);
    req.setTimeout(35_000, () => req.destroy(new Error('MCP broker timeout')));
    req.end(JSON.stringify(message));
  });
}

const send = (message) => process.stdout.write(`${JSON.stringify(message)}\n`);
const error = (id, code, message) => send({ jsonrpc: '2.0', id, error: { code, message } });
const pending = new Map();
try {
  for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
    if (Buffer.byteLength(line) > 128 * 1024) {
      error(null, -32600, 'MCP request too large');
      continue;
    }
    let message;
    try { message = JSON.parse(line); } catch {
      error(null, -32700, 'Invalid JSON');
      continue;
    }
    if (message?.method === 'notifications/cancelled' && !Object.hasOwn(message, 'id')) {
      pending.get(message.params?.requestId)?.abort();
      continue;
    }
    if (message?.method === 'notifications/initialized' && !Object.hasOwn(message, 'id')) {
      // A client can immediately request tools/list; process the handshake in wire order.
      await relay(message).catch(() => {});
      continue;
    }
    if (message === null || typeof message !== 'object' || Array.isArray(message)) {
      error(null, -32600, 'Invalid request');
      continue;
    }
    if (!Object.hasOwn(message, 'id')) continue;
    const id = message.id;
    if (pending.has(id) || pending.size >= 8) {
      error(id, -32000, 'MCP bridge is busy');
      continue;
    }
    const controller = new AbortController();
    pending.set(id, controller);
    void relay(message, controller.signal).then((response) => {
      if (!controller.signal.aborted && response) send(response);
    }).catch(() => {
      if (!controller.signal.aborted) error(id, -32000, 'MCP broker unavailable');
    }).finally(() => pending.delete(id));
  }
} finally {
  for (const controller of pending.values()) controller.abort();
}

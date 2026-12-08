import { spawn } from 'node:child_process';
import { createServer, request } from 'node:http';

const args = ['/opt/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js', '--profile', 'sdk-minimal',
  '--patch', '/opt/dsh/quantagent.patch.yml', ...process.argv.slice(2)];
const env = { ...process.env, DEEPSEEK_BASE_URL: 'http://127.0.0.1:17391', DEEPSEEK_API_KEY: 'qa-local-broker' };
const server = createServer((incoming, outgoing) => {
  if (incoming.method !== 'POST' || !incoming.url?.startsWith('/') || incoming.url.startsWith('//')) {
    outgoing.writeHead(405).end();
    return;
  }
  const upstream = request({ socketPath: '/workspace/model.sock', method: 'POST', path: incoming.url,
    headers: { 'content-type': 'application/json' } }, (reply) => {
    outgoing.writeHead(reply.statusCode, { 'content-type': reply.headers['content-type'] ?? 'application/json' });
    reply.on('error', () => outgoing.destroy());
    reply.pipe(outgoing);
  });
  outgoing.on('close', () => upstream.destroy());
  upstream.on('error', () => {
    if (outgoing.headersSent) outgoing.destroy();
    else outgoing.writeHead(502).end();
  });
  incoming.pipe(upstream);
});
server.listen(17391, '127.0.0.1', () => {
  const child = spawn(process.execPath, args, { env, stdio: 'inherit' });
  child.on('error', () => process.exit(1));
  child.on('exit', (code) => process.exit(code ?? 1));
  process.on('SIGTERM', () => child.kill('SIGTERM'));
});

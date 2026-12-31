'use strict';

/* The MCP server: who may call it, and what it lets through. Plain Node, no framework. */

const assert = require('node:assert');
const http = require('node:http');
const net = require('node:net');
const { McpServer, isLocalAddress } = require('../src/main/mcp');

const freePort = () => new Promise((resolve) => {
  const s = net.createServer().listen(0, '127.0.0.1', () => {
    const { port } = s.address();
    s.close(() => resolve(port));
  });
});

async function main() {
  for (const ok of ['127.0.0.1', '172.17.0.1', '172.31.0.1']) assert.ok(isLocalAddress(ok), ok);
  for (const no of ['0.0.0.0', '8.8.8.8', '10.1.2.3', '192.168.1.5', '172.32.0.1', '::', 'example.com', '']) assert.ok(!isLocalAddress(no), no);

  const calls = [];
  const config = { mcp: { enabled: true, host: '', allowDanger: false }, ports: { mcp: await freePort() } };
  const mcp = new McpServer({
    config,
    logBus: { note() {}, search: () => ({ total: 1, returned: 1, lines: [{ i: 1, text: 'x'.repeat(5000) }] }) },
    getState: async () => ({ procs: [], config: { dataDir: '/secret' } }),
    doAction: async (action, payload) => { calls.push([action, payload.name]); return { ok: true }; },
  });
  mcp.start();
  await new Promise((resolve) => mcp.server.once('listening', resolve));

  const send = (body, headers = {}, method = 'POST', url = '/mcp') => new Promise((resolve, reject) => {
    const req = http.request({
      host: '127.0.0.1', port: config.ports.mcp, path: url, method,
      headers,
    }, (res) => {
      let data = '';
      res.on('data', (c) => { data += c; });
      res.on('end', () => resolve({ status: res.statusCode, body: data ? JSON.parse(data) : null }));
    });
    req.on('error', reject);
    req.end(body === undefined ? undefined : JSON.stringify(body));
  });
  const call = async (name, args) => {
    const r = await send({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: args } });
    return r.body.result;
  };
  const init = { jsonrpc: '2.0', id: 0, method: 'initialize', params: { protocolVersion: '2025-06-18' } };

  try {
    assert.strictEqual((await send(init, { origin: 'http://localhost' })).status, 403);
    assert.strictEqual((await send(init, { host: 'evil.example' })).status, 403);
    assert.strictEqual((await send(init, { host: 'host.docker.internal:7789' })).status, 200);
    assert.strictEqual((await send(undefined, {}, 'GET')).status, 405);
    assert.strictEqual((await send(init)).body.result.protocolVersion, '2025-06-18');
    assert.strictEqual((await send({ jsonrpc: '2.0', method: 'notifications/initialized' })).status, 202);

    const listed = (await send({ jsonrpc: '2.0', id: 2, method: 'tools/list' })).body.result.tools;
    assert.strictEqual(listed.length, 5);
    assert.ok(!JSON.stringify(listed).includes('purge-scylla'));

    await call('devpanel_restart_service', { name: 'horizon' });
    await call('devpanel_restart_game_server', {});
    assert.deepStrictEqual(calls.map((c) => c[0]),
      ['restart-deployment', 'stop-godot-server', 'start-godot-server']);

    for (const action of ['purge-scylla', 'delete-cluster', 'clean-env', 'set-remove', 'setup-clone']) {
      assert.strictEqual((await call('devpanel_action', { action, confirm: true })).isError, true, action);
    }
    assert.strictEqual(calls.length, 3, 'a refused action never reaches the dispatcher');
    config.mcp.allowDanger = true;
    assert.strictEqual((await call('devpanel_action', { action: 'purge-scylla' })).isError, false);

    assert.ok((await call('devpanel_logs', {})).content[0].text.length < 3000);
    assert.ok(!(await call('devpanel_state', {})).content[0].text.includes('/secret'));
  } finally {
    mcp.stop();
  }
  console.log('  OK   MCP server');
}

main().catch((err) => { console.error(err); process.exit(1); });

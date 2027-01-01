'use strict';

/*
 * "Stop everything" must stop the k3d cluster, say so when it cannot, and leave it alone when the
 * cluster module is off. No real command is run: util.run is replaced before services loads.
 */

const assert = require('node:assert');
const util = require('../src/main/util');

const calls = [];
let k3dCode = 0;
util.run = async (cmd, args) => {
  calls.push([cmd, ...args].join(' '));
  const code = cmd === 'k3d' ? k3dCode : 0;
  return { code, stdout: '', stderr: code ? 'boom' : '' };
};
const { Services } = require('../src/main/services');

function services(modules = null) {
  const noop = async () => {};
  return new Services({
    config: {}, modules,
    log: { note() {} },
    procs: { stop: noop },
    probes: { invalidate() {} },
    godot: { stopClients: noop },
    relink: { stop() {} },
  });
}

const STOP = 'k3d cluster stop dyingstar';

(async () => {
  assert.deepStrictEqual(await services().stopAll({ stopCluster: true }), { ok: true });
  assert.deepStrictEqual(calls, ['telepresence quit -s', STOP]);

  calls.length = 0;
  await services().stopAll();
  await services({ cluster: false }).stopAll({ stopCluster: true });
  assert.deepStrictEqual(calls, []);

  k3dCode = 1;
  const failing = services();
  assert.deepStrictEqual(await failing.stopAll({ stopCluster: true }), { ok: false, detail: 'boom' });
  assert.strictEqual(failing.chain.steps.find((s) => s.id === 'k3d').state, 'error');

  console.log('Result: stop-all passed.');
})().catch((err) => { console.error(err); process.exit(1); });

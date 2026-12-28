import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { apply } from '../index.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const readJson = (rel) => JSON.parse(readFileSync(path.join(ROOT, rel), 'utf8'));

function createContext() {
  const tools = new Map();
  const cleanups = [];
  const ctx = {
    tools: {
      register(tool) {
        if (tools.has(tool.name)) throw new Error(`duplicate tool ${tool.name}`);
        tools.set(tool.name, tool);
        return () => tools.delete(tool.name);
      },
    },
    effect(fn) {
      const dispose = fn();
      if (typeof dispose === 'function') cleanups.push(dispose);
      return dispose ?? (() => {});
    },
  };
  return {
    ctx,
    tools,
    dispose() {
      for (const fn of cleanups.splice(0).reverse()) {
        try { fn(); } catch { /* ignore cleanup during test teardown */ }
      }
    },
  };
}

test('package manifest is a valid DSH Host bundle declaration', () => {
  const pkg = readJson('package.json');
  assert.equal(pkg.name, 'dsh-jianhao-deskpet');
  assert.equal(pkg.version, '0.1.0');
  assert.equal(pkg.type, 'module');
  assert.equal(pkg.main, './index.js');
  assert.deepEqual(pkg.exports['.'], './index.js');
  assert.equal(pkg.exports['./icon'], './icon.svg');
  assert.equal(pkg.exports['./locale/*.json'], './locale/*.json');
  assert.equal(pkg.dsh.bundle.patch, './cordis.patch.yml');
  assert.equal(pkg.engines.dsh, '>=0.3.0-rc.3 <0.4.0');
  assert.deepEqual(pkg.os, ['win32']);
  assert.equal(pkg.dependencies, undefined, 'runtime must not require npm dependencies');
  for (const required of ['index.js', 'cordis.patch.yml', 'locale/*.json', 'icon.svg', 'docs', 'main.py', 'deskpet', 'assets']) {
    assert.ok(pkg.files.includes(required), `files should include ${required}`);
  }
  assert.ok(pkg.files.includes('docs'), 'README preview image directory must be packed');
});

test('bundle files, patch, locale metadata and artwork are complete', () => {
  const patch = readFileSync(path.join(ROOT, 'cordis.patch.yml'), 'utf8');
  assert.match(patch, /id:\s*jianhao-deskpet/);
  assert.match(patch, /name:\s*dsh-jianhao-deskpet/);
  assert.match(patch, /autoStart:\s*true/);
  assert.match(patch, /greeting:\s*true/);

  for (const locale of ['en', 'zh']) {
    const data = readJson(`locale/${locale}.json`);
    assert.ok(data.meta.title.length > 0);
    assert.ok(data.meta.description.length > 80);
    assert.equal(data.meta.detail, undefined, 'no detail document is declared, so README fallback is used');
  }
  assert.match(readJson('locale/en.json').meta.title, /^[A-Z][a-z]+/);
  assert.equal(readJson('locale/zh.json').meta.title, '建豪桌面宠物');

  const icon = readFileSync(path.join(ROOT, 'icon.svg'), 'utf8');
  assert.match(icon, /^<svg[^>]*width="36"[^>]*height="36"[^>]*viewBox="0 0 36 36"/);
  assert.ok(Buffer.byteLength(icon) < 256 * 1024);
  for (const forbidden of ['<script', '<style', '<text', '<image', '<foreignObject', 'onload=', 'onclick=', 'href=']) {
    assert.ok(!icon.includes(forbidden), `icon must be self-contained and omit ${forbidden}`);
  }
  assert.ok(existsSync(path.join(ROOT, 'docs', 'preview.png')));
  assert.ok(existsSync(path.join(ROOT, 'LICENSE')));
  assert.ok(existsSync(path.join(ROOT, 'README.md')));
});

test('bundled runtime is complete and self-contained', () => {
  assert.ok(existsSync(path.join(ROOT, 'main.py')));
  for (const file of ['__init__.py', 'app.py', 'art.py', 'controller.py', 'renderer.py', 'dsh_bridge.py']) {
    assert.ok(existsSync(path.join(ROOT, 'deskpet', file)), `missing deskpet/${file}`);
  }
  const manifest = readJson('assets/manifest.json');
  assert.equal(manifest.actions.hop.frames.length, 24);
  assert.equal(manifest.hearts.shy_frames.length, 18);
  const frames = readdirSync(path.join(ROOT, 'assets', 'frames')).filter((name) => name.endsWith('.png'));
  assert.equal(frames.length, 132);
});

test('apply registers four tools and cleans up without autoStart', () => {
  const { ctx, tools, dispose } = createContext();
  apply(ctx, { autoStart: false });
  assert.deepEqual([...tools.keys()].sort(), ['deskpet_react', 'deskpet_start', 'deskpet_status', 'deskpet_stop']);
  for (const tool of tools.values()) {
    assert.equal(tool.parameters.type, 'object');
    assert.equal(tool.output.schema.type, 'object');
    assert.equal(typeof tool.output.render, 'function');
    assert.equal(typeof tool.execute, 'function');
    assert.ok(tool.description.length > 30);
  }
  const react = tools.get('deskpet_react');
  assert.deepEqual(react.parameters.properties.action.enum, ['wave', 'pat', 'hop', 'return']);
  assert.deepEqual(react.parameters.required, ['action']);
  dispose();
});

test('live desktop pet can be started, inspected, made to react and stopped', { skip: process.platform !== 'win32', timeout: 45000 }, async () => {
  const { ctx, tools, dispose } = createContext();
  apply(ctx, { autoStart: false, python: process.env.DESKPET_PYTHON || 'python' });
  const status = tools.get('deskpet_status');
  const start = tools.get('deskpet_start');
  const stop = tools.get('deskpet_stop');
  const react = tools.get('deskpet_react');

  // 从干净状态开始，避免上一次调试遗留的实例干扰。
  const initial = await status.execute({});
  if (initial.running) await stop.execute({});
  try {
    await assert.rejects(() => react.execute({ action: 'wave' }), /没有运行/);
    await assert.rejects(() => react.execute({ action: 'dance' }), /未知动作/);

    const started = await start.execute({ greeting: false });
    assert.equal(started.started, true);
    assert.equal(started.alreadyRunning, false);
    assert.equal(started.running, true);
    assert.equal(started.managedByPlugin, true);
    assert.ok(Number.isInteger(started.pid) && started.pid > 0);
    assert.equal(started.pluginVersion, '0.1.0');

    const again = await start.execute({});
    assert.equal(again.started, false);
    assert.equal(again.alreadyRunning, true);
    assert.equal(again.running, true);
    assert.equal(again.pid, started.pid, 'second start must not spawn another pet');

    const running = await status.execute({});
    assert.equal(running.running, true);
    assert.equal(running.visible, true);
    assert.equal(running.managedByPlugin, true);

    for (const action of ['wave', 'pat', 'hop', 'return']) {
      const result = await react.execute({ action });
      assert.equal(result.delivered, true);
      assert.equal(result.action, action);
      assert.equal(result.running, true);
      await new Promise((resolve) => setTimeout(resolve, 160));
    }

    const stopped = await stop.execute({});
    assert.equal(stopped.stopped, true);
    assert.equal(stopped.running, false);
    assert.equal(stopped.managedByPlugin, true);
    const after = await status.execute({});
    assert.equal(after.running, false);

    const againStop = await stop.execute({});
    assert.equal(againStop.alreadyStopped, true);
  } finally {
    try { await stop.execute({}); } catch { /* ignore */ }
    dispose();
  }
});

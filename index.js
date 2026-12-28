/**
 * 建豪桌面宠物 · DSH Host 插件
 *
 * 将随包携带的 Windows Q 版桌宠接入 DeepSeek Harness：
 * - 插件启用时按配置自动启动桌宠（默认开启；可在配置里设 autoStart: false）
 * - 向 Agent 暴露 deskpet_status / deskpet_start / deskpet_stop / deskpet_react
 * - 所有 Windows 窗口操作都经随包 Python 桥完成，不依赖原生 Node 扩展
 */

import { execFile, spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);
const PACKAGE_ROOT = path.dirname(fileURLToPath(import.meta.url));
const MAIN_SCRIPT = path.join(PACKAGE_ROOT, 'main.py');
const BRIDGE_SCRIPT = path.join(PACKAGE_ROOT, 'deskpet', 'dsh_bridge.py');
const ASSET_MANIFEST = path.join(PACKAGE_ROOT, 'assets', 'manifest.json');
const PLUGIN_VERSION = '0.1.0';

/** @type {{ child: import('node:child_process').ChildProcess | null, python: string | null, lastExit: {code:number|null, signal:string|null, at:number} | null, startedAt: number | null }} */
const runtime = { child: null, python: null, lastExit: null, startedAt: null };

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitFor(predicate, timeoutMs, intervalMs = 150) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      if (await predicate()) return true;
    } catch {
      // 启动中的短暂失败可以等待下一轮。
    }
    await sleep(intervalMs);
  }
  return false;
}

function candidateInterpreters(config = {}) {
  const raw = [config.python, process.env.DESKPET_PYTHON, runtime.python, 'python', 'pythonw'];
  const out = [];
  for (const item of raw) {
    if (typeof item !== 'string') continue;
    const trimmed = item.trim();
    if (trimmed && !out.includes(trimmed)) out.push(trimmed);
  }
  return out;
}

function assertSupportedPlatform() {
  if (process.platform !== 'win32') {
    throw new Error('建豪桌宠使用 Win32 分层窗口，目前仅支持 Windows 10/11。');
  }
  if (!existsSync(MAIN_SCRIPT) || !existsSync(BRIDGE_SCRIPT) || !existsSync(ASSET_MANIFEST)) {
    throw new Error('插件包内缺少桌宠运行文件（main.py、dsh_bridge.py 或 assets/manifest.json）。');
  }
}

function decodeProcessError(error) {
  if (!error) return '未知错误';
  if (error.code === 'ENOENT') return '找不到 Python 解释器';
  return String(error.message || error);
}

async function runBridgeWith(executable, command, ...args) {
  const { stdout } = await execFileAsync(executable, [BRIDGE_SCRIPT, command, ...args], {
    cwd: PACKAGE_ROOT,
    windowsHide: true,
    timeout: 6000,
    maxBuffer: 64 * 1024,
    encoding: 'utf8',
    env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' },
  });
  const line = String(stdout).trim().split(/\r?\n/).filter(Boolean).pop();
  if (!line) throw new Error('桌宠桥没有返回状态。');
  return JSON.parse(line);
}

async function bridgeCall(command, args = [], config = {}) {
  let lastError = null;
  for (const executable of candidateInterpreters(config)) {
    try {
      const result = await runBridgeWith(executable, command, ...args);
      runtime.python = executable;
      return result;
    } catch (error) {
      lastError = error;
      // 解释器不存在时继续尝试下一个；已经运行但返回非零的桥结果仍带有可解析 stdout。
      if (error && error.code === 'ENOENT') continue;
      if (error && error.stdout) {
        try {
          const line = String(error.stdout).trim().split(/\r?\n/).filter(Boolean).pop();
          if (line && line.startsWith('{')) return JSON.parse(line);
        } catch {
          // 忽略解析失败，继续尝试下一个候选。
        }
      }
    }
  }
  throw new Error(`无法调用桌宠的 Windows 桥：${decodeProcessError(lastError)}。请确认已安装 Python 3.10+ 及 Pillow。`);
}

function ownedChildRunning() {
  return Boolean(runtime.child && runtime.child.exitCode === null && runtime.child.signalCode === null);
}

function publicStatus(bridge, config = {}) {
  const owned = ownedChildRunning();
  return {
    running: Boolean(bridge.running),
    visible: Boolean(bridge.visible),
    managedByPlugin: owned,
    pid: owned ? runtime.child.pid ?? null : null,
    pluginVersion: PLUGIN_VERSION,
    hostPlatform: process.platform,
    python: runtime.python ?? config.python ?? 'python',
  };
}

async function getStatus(config = {}) {
  const bridge = await bridgeCall('status', [], config);
  return publicStatus(bridge, config);
}

function spawnCandidate(executable, args, greeting) {
  return new Promise((resolve, reject) => {
    const child = spawn(executable, [MAIN_SCRIPT, ...(greeting ? [] : ['--no-greeting'])], {
      cwd: PACKAGE_ROOT,
      detached: false,
      windowsHide: true,
      stdio: 'ignore',
      env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', DESKPET_MANAGED_BY: 'dsh-jianhao-deskpet' },
    });
    const onError = (error) => {
      child.removeListener('spawn', onSpawn);
      reject(error);
    };
    const onSpawn = () => {
      child.removeListener('error', onError);
      resolve(child);
    };
    child.once('error', onError);
    child.once('spawn', onSpawn);
  });
}

async function startPet({ greeting = true } = {}, config = {}) {
  assertSupportedPlatform();
  const existing = await getStatus(config);
  if (existing.running) {
    return { started: false, alreadyRunning: true, ...existing, greeting: null };
  }

  runtime.lastExit = null;
  let child = null;
  let lastError = null;
  for (const executable of candidateInterpreters(config)) {
    try {
      child = await spawnCandidate(executable, [], greeting);
      runtime.python = executable;
      break;
    } catch (error) {
      lastError = error;
    }
  }
  if (!child) {
    throw new Error(`无法启动建豪桌宠：${decodeProcessError(lastError)}。请确认 Python 3.10+ 和 Pillow 已安装并在 PATH 中。`);
  }

  runtime.child = child;
  runtime.startedAt = Date.now();
  child.once('exit', (code, signal) => {
    if (runtime.child === child) runtime.child = null;
    runtime.lastExit = { code, signal, at: Date.now() };
  });

  const ready = await waitFor(async () => (await bridgeCall('status', [], config)).running, 8000, 160);
  if (!ready) {
    const detail = runtime.lastExit
      ? `进程提前退出（退出码 ${runtime.lastExit.code ?? '无'}）`
      : '8 秒内没有找到桌宠窗口';
    try {
      if (runtime.child) runtime.child.kill();
    } catch {
      // 已经退出则忽略。
    }
    throw new Error(`建豪桌宠启动失败：${detail}。请检查 Python 依赖 Pillow 是否可用；可在插件目录运行 python main.py 查看详细报错。`);
  }

  const status = await getStatus(config);
  return { started: true, alreadyRunning: false, greeting: Boolean(greeting), ...status };
}

async function stopPet(config = {}) {
  assertSupportedPlatform();
  const before = await getStatus(config);
  if (!before.running) {
    if (runtime.child) {
      try { runtime.child.kill(); } catch { /* ignore */ }
      runtime.child = null;
    }
    return { stopped: false, running: false, alreadyStopped: true, managedByPlugin: false };
  }

  const wasOwned = ownedChildRunning();
  let sent = false;
  try {
    const result = await bridgeCall('action', ['exit'], config);
    sent = Boolean(result.sent);
  } catch {
    // 窗口刚退出或桥不可用时，仍尝试结束本插件自己启动的子进程。
  }

  let stopped = await waitFor(async () => !(await bridgeCall('status', [], config)).running, 4500, 150);
  if (!stopped && wasOwned && runtime.child) {
    try { runtime.child.kill(); } catch { /* ignore */ }
    await waitFor(() => !ownedChildRunning(), 1500, 100);
    stopped = await waitFor(async () => !(await bridgeCall('status', [], config)).running, 2000, 150);
  }

  return {
    stopped,
    running: !stopped,
    alreadyStopped: false,
    managedByPlugin: wasOwned,
    exitRequestAccepted: sent,
  };
}

async function reactPet(action, config = {}) {
  assertSupportedPlatform();
  const allowed = ['wave', 'pat', 'hop', 'return'];
  if (!allowed.includes(action)) {
    throw new Error(`未知动作 ${JSON.stringify(action)}；可用值为 wave、pat、hop、return。`);
  }
  const result = await bridgeCall('action', [action], config);
  if (!result.ok) {
    if (result.error === 'not-running') {
      throw new Error('建豪现在没有运行；请先调用 deskpet_start。');
    }
    throw new Error(`动作 ${action} 没有送达：${result.error || '窗口消息发送失败'}。`);
  }
  return {
    delivered: true,
    action,
    running: true,
    note: action === 'wave'
      ? '每次 wave 都算一次戳；前两次克制，连续第三次会破防大笑。'
      : action === 'pat'
        ? 'pat 会遵循闷骚分级：第一次害羞只漏小爱心，快速再顺或已破防时变成月牙笑与成串爱心。'
        : null,
  };
}

const textRenderer = (_args, value) => [{ type: 'text', text: JSON.stringify(value, null, 2) }];
const STATUS_SCHEMA = {
  type: 'object',
  properties: {
    running: { type: 'boolean' },
    visible: { type: 'boolean' },
    managedByPlugin: { type: 'boolean' },
    pid: { oneOf: [{ type: 'integer' }, { type: 'null' }] },
    pluginVersion: { type: 'string' },
    hostPlatform: { type: 'string' },
    python: { type: 'string' },
  },
  additionalProperties: true,
};

function makeTools(config) {
  const statusTool = {
    name: 'deskpet_status',
    description: 'Check whether Jianhao, the Windows desktop pet shipped with this plugin, is running and whether this plugin owns the process.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: { schema: STATUS_SCHEMA, render: textRenderer },
    async execute() {
      return getStatus(config);
    },
  };

  const startTool = {
    name: 'deskpet_start',
    description: 'Start Jianhao, a Windows-only Q-version desktop pet, on the local desktop. If he is already running, returns his current status without starting a second instance. Requires Python 3.10+ with Pillow on the host.',
    parameters: {
      type: 'object',
      properties: {
        greeting: { type: 'boolean', description: 'Whether he should give a reserved little wave after starting. Defaults to true.', default: true },
      },
      additionalProperties: false,
    },
    output: {
      schema: { ...STATUS_SCHEMA, properties: { ...STATUS_SCHEMA.properties, started: { type: 'boolean' }, alreadyRunning: { type: 'boolean' } } },
      render: textRenderer,
    },
    async execute(args = {}) {
      const greeting = args && typeof args.greeting === 'boolean' ? args.greeting : true;
      return startPet({ greeting }, config);
    },
  };

  const stopTool = {
    name: 'deskpet_stop',
    description: 'Stop the running Jianhao desktop pet on Windows. Sends a graceful exit to his window; if this plugin started the process and it does not exit in time, terminates only that managed child process.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: {
      schema: {
        type: 'object',
        properties: {
          stopped: { type: 'boolean' },
          running: { type: 'boolean' },
          alreadyStopped: { type: 'boolean' },
          managedByPlugin: { type: 'boolean' },
          exitRequestAccepted: { type: 'boolean' },
        },
        additionalProperties: true,
      },
      render: textRenderer,
    },
    async execute() {
      return stopPet(config);
    },
  };

  const reactTool = {
    name: 'deskpet_react',
    description: 'Make the running Jianhao desktop pet react once without touching the mouse. Actions: wave (poke/tap), pat (head pat), hop (reluctant little jump), return (go back to the bottom-right corner). Repeated calls follow his mood: the third consecutive wave melts his reserved face into a big smile; a quick second pat or a pat while softened releases a string of hearts.',
    parameters: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['wave', 'pat', 'hop', 'return'], description: 'Interaction to deliver to the pet.' },
      },
      required: ['action'],
      additionalProperties: false,
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          delivered: { type: 'boolean' },
          action: { type: 'string' },
          running: { type: 'boolean' },
          note: { oneOf: [{ type: 'string' }, { type: 'null' }] },
        },
        additionalProperties: true,
      },
      render: textRenderer,
    },
    async execute(args = {}) {
      return reactPet(args && args.action, config);
    },
  };

  return [statusTool, startTool, stopTool, reactTool];
}

/**
 * Cordis Host 插件入口。
 * @param {any} ctx
 * @param {{ python?: string, autoStart?: boolean, greeting?: boolean }} [config]
 */
export function apply(ctx, config = {}) {
  const cfg = {
    python: typeof config.python === 'string' ? config.python : 'python',
    autoStart: config.autoStart !== false,
    greeting: config.greeting !== false,
  };

  for (const tool of makeTools(cfg)) {
    ctx.effect(() => ctx.tools.register(tool));
  }

  // 插件卸载或配置重载时只回收自己启动的那一个子进程，不误伤用户手动启动的桌宠。
  ctx.effect(() => () => {
    if (ownedChildRunning() && runtime.child) {
      try { runtime.child.kill(); } catch { /* ignore */ }
    }
    runtime.child = null;
    runtime.startedAt = null;
  });

  if (cfg.autoStart) {
    startPet({ greeting: cfg.greeting }, cfg).catch((error) => {
      console.error('[dsh-jianhao-deskpet] 自动启动失败：', error && error.message ? error.message : error);
    });
  }
}

export const inject = ['tools'];

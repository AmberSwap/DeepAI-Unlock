'use strict';
// DeepAI Unlock HTTP and CONNECT bridge.
const { createBridge } = require('./bridge');
const { execFile } = require('node:child_process');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const ROOT = __dirname;
const LOCAL_APP_DATA = process.env.LOCALAPPDATA || path.join(require('os').homedir(), 'AppData', 'Local');
const DATA_DIR = process.env.DEEPAI_UNLOCK_DATA_DIR || path.join(LOCAL_APP_DATA, 'DeepAI Unlock');
fs.mkdirSync(DATA_DIR, { recursive: true });
const CONFIG_PATH = path.join(DATA_DIR, 'config.json');
const LOG_PATH = path.join(DATA_DIR, 'deepai-unlock.log');
const SHIM_STATE_PATH = path.join(DATA_DIR, 'shim-state.json');

const DEFAULTS = {
  // Прокси, сохранённый из интерфейса.
  pasted: '',
  proxy: { host: '', user: '', pass: '', ports: [8080] },
  // какие домены гонять через прокси; остальное — напрямую (экономия трафика)
  proxyHosts: ['deepai.org', 'deepai.com'],
  local: { host: '127.0.0.1', port: 20809 },
  target: path.join(LOCAL_APP_DATA, 'Programs', 'deepai-code-desktop', 'DeepAI Code.exe'),
  shimPortRange: 20,
};

// ---------- утилиты ----------

function log(msg) {
  const line = new Date().toISOString() + '  ' + msg;
  process.stdout.write(msg + '\n');
  fs.appendFile(LOG_PATH, line + '\n', () => {});
}

function loadConfig() {
  let cfg = { ...DEFAULTS };
  try {
    cfg = Object.assign({}, DEFAULTS, JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8').replace(/^\uFEFF/, '')));
  } catch (e) {
    if (e.code !== 'ENOENT') throw Error('Ошибка чтения config.json');
  }
  cfg.proxy = Object.assign({}, DEFAULTS.proxy, cfg.proxy || {});
  cfg.local = Object.assign({}, DEFAULTS.local, cfg.local || {});
  if (!Array.isArray(cfg.proxyHosts) || !cfg.proxyHosts.every(h => typeof h === 'string')) {
    throw Error('Неверный список доменов');
  }
  return cfg;
}

/**
 * Разбор строки прокси вида "host:port:user:pass" (как вставили из-за Ctrl-C).
 */
function parseProxyString(str) {
  if (!str) return null;
  let raw = String(str).trim();
  if (!raw.includes('://')) {
    const cells = raw.split(/[\t;,|]/.test(raw) ? /[\t;,|]/ : /\s/.test(raw) ? /\s+/ : /:/).map(v=>v.trim());
    if (cells.length === 4 && /^\d+$/.test(cells[3]) && (!/^\d+$/.test(cells[1]) || raw.includes('\t'))) cells.unshift('http');
    if (cells.length === 5) {
      const [kind, login, password, host, port] = cells;
      if (cells.some(v=>v.includes(':')) || !/^[a-z0-9]+$/i.test(kind)) return null;
      raw = kind+'://'+host+':'+port+':'+login+':'+password;
    }
  }
  const scheme = /^([a-z0-9]+):\/\//i.exec(raw);
  const protocol = scheme ? scheme[1].toLowerCase() : 'http';
  if (!['http', 'https', 'socks4', 'socks4a', 'socks5', 'socks5h'].includes(protocol)) return null;
  const value = scheme ? raw.slice(scheme[0].length) : raw;
  const v4 = protocol.startsWith('socks4');
  let parts = value.split(':');
  if (value.includes('@') && !/^[\w.-]+:\d+:/.test(value)) {
    try {
      const url = new URL('proxy://' + value);
      if (url.search || url.hash || (url.pathname && url.pathname !== '/')) return null;
      parts = [url.hostname, url.port, decodeURIComponent(url.username), decodeURIComponent(url.password)];
    } catch { return null; }
  }
  const [host, rawPort, user = '', pass = ''] = parts;
  const port = Number(rawPort);
  if (!/^[\w.-]+$/.test(host) || !/^\d{1,5}$/.test(rawPort) || !port || port > 65535) return null;
  if (parts.length > 4 || (v4 ? pass : Boolean(user) !== Boolean(pass))) return null;
  if (/[:\s\x00-\x1f\x7f]/.test(user + pass)) return null;
  if (protocol.startsWith('socks') && [user, pass].some(v => Buffer.byteLength(v) > 255)) return null;
  return { protocol, host, port, user, pass };
}

/** Собирает "host:port:user:pass" обратно в строку. */
function formatProxyString(p) {
  const prefix = p.protocol === 'http' ? '' : p.protocol + '://';
  return prefix + [p.host, p.port, p.user, p.pass].filter(Boolean).join(':');
}

/**
 * Активный прокси: если задан pasted — парсим его, иначе берём proxy.host+порт.
 */
function activeProxy(cfg) {
  const p = parseProxyString(cfg.pasted);
  if (cfg.pasted && !p) throw Error('Неверный формат прокси.');
  if (p) return p;
  return {
    host: cfg.proxy.host,
    port: cfg.proxy.ports[0],
    user: cfg.proxy.user,
    pass: cfg.proxy.pass,
  };
}

/**
 * Состояние моста (для GUI: знать, где мост и не запустить второй).
 */
function saveShimState(obj) {
  const tmp = SHIM_STATE_PATH + '.' + process.pid + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(obj));
  fs.renameSync(tmp, SHIM_STATE_PATH);
  process.on('exit', () => {
    try {
      if (JSON.parse(fs.readFileSync(SHIM_STATE_PATH)).pid === process.pid) fs.unlinkSync(SHIM_STATE_PATH);
    } catch {}
  });
}

function argValue(name) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : undefined;
}

// ---------- локальный прокси-мост ----------

function startLocalProxy(cfg, port) {
  const clients = new Set();
  let flush;
  function recordTraffic(clientPort) {
    clients.add(clientPort);
    if (flush) return;
    flush = setTimeout(() => {
      const record = { pid: process.pid, time: Date.now(), clients: [...clients] };
      clients.clear();
      fs.writeFile(path.join(DATA_DIR, 'traffic.json'), JSON.stringify(record), () => {
        flush = null;
      });
    }, 350);
  }
  const server = createBridge(activeProxy(cfg), cfg.proxyHosts, log, 15000, recordTraffic);
  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', () => {
      server.removeListener('error', reject);
      let previous, ack='', last='';
      const control=path.join(DATA_DIR,'control.json'), state=path.join(DATA_DIR,'pool-state.json');
      function publish(){
        const data=JSON.stringify({pid:process.pid,ack,...server.snapshot()});
        if(data===last) return;
        try {fs.writeFileSync(state+'.tmp',data);fs.renameSync(state+'.tmp',state);last=data;}catch{}
      }
      function command(){
        try{
          const c=JSON.parse(fs.readFileSync(control,'utf8'));
          if(c.pid===process.pid && c.id!==ack && Math.abs(Date.now()-c.time)<5000){
            if (server.control(c.action) === true) {
              ack=c.id;
              publish();
            }
          }
        }catch{}
      }
      function apply(config) {
        const list = [activeProxy(config), ...(config.reserves || []).map(parseProxyString)];
        const key = JSON.stringify([list,config.poolRevision]);
        if (previous === key) return;
        server.setPool(list,publish);
        previous = key;
      }
      try { apply(cfg); } catch (e) { server.close(); reject(e); return; }
      function reload() {
        try { apply(loadConfig()); } catch { log('POOL settings rejected'); }
      }
      fs.watchFile(CONFIG_PATH, {interval:750, persistent:false}, reload);
      server.once('close', () => fs.unwatchFile(CONFIG_PATH, reload));
      fs.watchFile(control,{interval:180,persistent:false},command);
      const pulse=setInterval(publish,1000);
      server.once('close',()=>{clearInterval(pulse);fs.unwatchFile(control,command);});
      resolve(server);
    });
  });
}

async function startLocalProxyAuto(cfg, basePort) {
  const range = cfg.shimPortRange || 20;
  for (let i = 0; i < range; i++) {
    const p = basePort + i;
    try {
      const srv = await startLocalProxy(cfg, p);
      return { server: srv, port: p };
    } catch (e) {
      if (['EADDRINUSE', 'EACCES'].includes(e.code)) continue;
      throw e;
    }
  }
  throw new Error('не удалось найти свободный порт для моста');
}

// ---------- запуск DeepAI ----------

function launchTarget(cfg, shimPort) {
  const proxyUrl = 'http://127.0.0.1:' + shimPort;
  const env = Object.assign({}, process.env, {
    HTTPS_PROXY: proxyUrl,
    HTTP_PROXY: proxyUrl,
    https_proxy: proxyUrl,
    http_proxy: proxyUrl,
    ALL_PROXY: proxyUrl,
    NODE_USE_ENV_PROXY: '1',
  });
  log('LAUNCH  DeepAI Code');
  log('ENV     HTTPS_PROXY=' + proxyUrl);
  const child = spawn(cfg.target, [], { env, cwd: path.dirname(cfg.target), stdio: 'ignore', detached: false, windowsVerbatimArguments: false });
  child.on('error', (e) => log('LAUNCH  error: ' + e.message));
  return child;
}

// ---------- режимы ----------

async function runCheck(cfg) {
  const proxy = activeProxy(cfg);
  if (!proxy.host) throw Error('Укажите прокси.');
  const bridge = createBridge(proxy, ['api2.deepai.org']);
  await new Promise((resolve, reject) => {
    bridge.once('error', reject);
    bridge.listen(0, '127.0.0.1', resolve);
  });
  const curl = path.join(process.env.SystemRoot, 'System32', 'curl.exe');
  const args = ['-q', '-s', '--noproxy', '', '--proxy', 'http://127.0.0.1:' + bridge.address().port,
    '-m', '19', '-o', 'NUL', '-w', '%{http_connect} %{http_code}', 'https://api2.deepai.org/'];
  try {
    const { error, stdout } = await new Promise(resolve => {
      execFile(curl, args, { windowsHide: true, timeout: 21000 },
        (error, stdout) => resolve({ error, stdout }));
    });
    const [connect, status] = stdout.trim().split(' ');
    const result = connect !== '200' ? connect : status;
    if (connect === '200' && status !== '000') console.log('SITE ' + status);
    if (error?.code) console.log('CURL ' + error.code);
    console.log('HTTP ' + (result || '000'));
    return !error && connect === '200' && /^[23]/.test(status);
  } finally {
    bridge.close();
  }
}

/**
 * Вставить новые creds прокси: "host:port:user:pass".
 * Сохраняет в config.pasted.
 * Читает строку из: --paste аргумент -> stdin (pipe) -> PASTE_PROXY env.
 */
function runPaste(cfg) {
  let line = '';
  const arg = argValue('--paste');
  if (arg) {
    line = arg;
  } else if (process.env.PASTE_PROXY) {
    line = process.env.PASTE_PROXY;
  } else if (!process.stdin.isTTY) {
    try { line = require('fs').readFileSync(0, 'utf8'); } catch { line = ''; }
  }
  line = line.trim();
  const p = parseProxyString(line);
  if (!p) {
    console.log('❌ Не распознал. Формат: host:port:user:pass');
    console.log('   Пример: proxy.example:8080:user:pass');
    process.exit(1);
  }
  cfg.pasted = formatProxyString(p);
  let out = {};
  if (fs.existsSync(CONFIG_PATH)) out = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8').replace(/^\uFEFF/, ''));
  out.pasted = cfg.pasted;
  const tmp = CONFIG_PATH + '.' + process.pid + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(out, null, 2));
  fs.renameSync(tmp, CONFIG_PATH);
  console.log('Прокси сохранён.');
  console.log('   Сохранено в config.json (поле "pasted")');
}

/**
 * GUI-окно (Tkinter через python) с полем вставки прокси.
 * Если python не установлен — предупреждаем и выходим.
 */
function runGui() {
  const script = path.join(ROOT, 'deepai-unlock-gui.py');
  if (!fs.existsSync(script)) {
    console.error('Окно DeepAI Unlock не найдено.');
    process.exitCode = 1;
    return;
  }

  const { execFileSync } = require('child_process');
  for (const command of ['python', 'py']) {
    let executable;
    try {
      executable = execFileSync(command, ['-c', 'import sys; print(sys.executable)'], {
        encoding: 'utf8', windowsHide: true, stdio: ['ignore', 'pipe', 'ignore'],
      }).trim();
    } catch {
      continue;
    }
    const pythonw = path.join(path.dirname(executable), 'pythonw.exe');
    const child = spawn(fs.existsSync(pythonw) ? pythonw : executable, [script], {
      stdio: 'ignore', detached: true, windowsHide: true,
    });
    child.on('error', () => {
      console.error('Не удалось открыть окно DeepAI Unlock.');
      process.exitCode = 1;
    });
    child.unref();
    return;
  }

  console.error('Для окна DeepAI Unlock нужен Python с Tkinter.');
  process.exitCode = 1;
}

async function runShim(cfg) {
  const ap = activeProxy(cfg);
  if (!ap.host) throw Error('Укажите прокси.');
  log('SHIM   мост на ' + cfg.local.host + ':' + cfg.local.port + ' -> ' + ap.host + ':' + ap.port);
  const { server, port: sp } = await startLocalProxyAuto(cfg, cfg.local.port);
  saveShimState({ port: sp, pid: process.pid, started: new Date().toISOString() });
  log('SHIM   готов на 127.0.0.1:' + sp);
  process.on('SIGINT', () => { server.close(); process.exit(0); });
}

async function run(cfg) {
  const ap = activeProxy(cfg);
  if (!ap.host) throw new Error('Вставьте прокси в окне DeepAI Unlock.');
  log('PROXY  ' + ap.host + ':' + ap.port);

  // мост
  const { server, port: sp } = await startLocalProxyAuto(cfg, cfg.local.port);
  log('SHIM   мост на 127.0.0.1:' + sp);
  saveShimState({ port: sp, pid: process.pid, started: new Date().toISOString() });

  // запуск
  const child = launchTarget(cfg, sp);
  child.once('error', () => {
    server.close();
    process.exit(1);
  });

  child.on('exit', (code) => {
    log('EXIT   DeepAI завершился (код ' + code + ')');
    server.close();
    process.exit(code || 0);
  });

}

// ---------- точка входа ----------

const mode = process.argv.includes('--check') ? 'check'
          : process.argv.includes('--shim') ? 'shim'
          : process.argv.includes('--paste') ? 'paste'
          : process.argv.includes('--gui') ? 'gui'
          : 'run';

const cfg = loadConfig();

if (mode === 'check') {
  if (process.argv.includes('--stdin')) cfg.pasted = fs.readFileSync(0, 'utf8').trim();
  runCheck(cfg).then(ok => process.exit(ok ? 0 : 1)).catch(() => process.exit(1));
} else if (mode === 'shim') {
  runShim(cfg).catch((e) => { log('ERROR ' + e.message); process.exit(1); });
} else if (mode === 'paste') {
  runPaste(cfg);
} else if (mode === 'gui') {
  runGui();
} else {
  run(cfg).catch((e) => { log('ERROR ' + e.message); process.exit(1); });
}

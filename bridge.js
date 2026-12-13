'use strict';
const http = require('node:http');
const net = require('node:net');
const https = require('node:https');
const dns = require('node:dns/promises');
const { SocksClient } = require('socks');

async function socksTunnel(proxy, host, port, timeout) {
  const type = proxy.protocol.startsWith('socks4') ? 4 : 5;
  if (proxy.protocol === 'socks4' || proxy.protocol === 'socks5') {
    host = (await dns.lookup(host, { family: type === 4 ? 4 : 0 })).address;
  }
  if (type === 4 && net.isIPv6(host)) throw Error('SOCKS4 requires IPv4');
  const { socket } = await SocksClient.createConnection({
    proxy: { host: proxy.host, port: proxy.port, type, userId: proxy.user, password: proxy.pass },
    command: 'connect', destination: { host, port }, timeout,
  });
  return socket;
}

function hostname(host) {
  return host.replace(/^\[|\]$/g, '').replace(/\.$/, '').toLowerCase();
}

function createBridge(proxy, domains, log = () => {}, timeout = 15000, onTraffic = null) {
  const routes = domains.map(hostname);
  let pool = [proxy], active = 0, notify = () => {};
  const failed = new Set(), until = new Map(), clients = new Set();
  let paused = false;
  const stats = {sent:0, received:0, last:0, error:0};
  function cooldown(i,code) {
    stats.error=code;
    failed.add(i);
    const old=until.get(i);
    if (!old || old.time<=Date.now()) {
      const ms=Math.min(300000,(old?.ms || 7500)*2);
      until.set(i,{ms,time:Date.now()+ms});
    }
  }
  function next(i) {
    for(let n=1;n<pool.length;n++) {
      const candidate=(i+n)%pool.length;
      if (!(until.get(candidate)?.time>Date.now())) return candidate;
    }
    return (i+1)%pool.length;
  }
  function report() { notify(active, [...failed]); }
  function advance(snapshot, index) {
    if (snapshot === pool && !(until.get(index)?.time>Date.now())) cooldown(index,502);
    if (snapshot === pool && index === active && pool.length > 1) {
      active = next(active);
      report();
    }
  }
  function options(proxy) {
    const socks = proxy.protocol?.startsWith('socks');
    const transport = proxy.protocol === 'https' ? https : http;
  
    const credentials = proxy.user ? {
      'Proxy-Authorization': 'Basic ' + Buffer.from(proxy.user + ':' + proxy.pass).toString('base64'),
    } : {};
    const endpoint = { host: proxy.host, port: proxy.port, agent: false };
  
    // TLS authenticates the proxy itself. The HTTP Host header names the destination.
    if (transport === https) endpoint.servername = net.isIP(proxy.host) ? '' : proxy.host;
  
    return {socks, transport, credentials, endpoint};
  }

  function route(host, method) {
    const via = routes.some(domain => host === domain || host.endsWith('.' + domain));
    log('SHIM  ' + method + ' ' + host + (via ? '  [proxy]' : '  [direct]'));
    return via;
  }

  const server = http.createServer((req, res) => {
    let url;
    try {
      url = new URL(req.url, 'http://' + (req.headers.host || 'localhost'));
      if (url.protocol !== 'http:' || url.username || url.password) throw Error();
    } catch {
      res.writeHead(400).end();
      return;
    }
    const host = hostname(url.hostname);
    const via = route(host, req.method);
    const headers = { ...req.headers, host: url.host };
    delete headers['proxy-authorization'];
    delete headers['proxy-connection'];
    const snapshot = pool, index = active, proxy = snapshot[index];
    const {socks, transport, credentials, endpoint} = options(proxy);
    const forward = via && !socks;
    if (forward) Object.assign(headers, credentials);
    const target = { host, port: Number(url.port || 80), agent: false };
    if (via && socks) {
      delete target.agent;
      target.createConnection = (_, callback) => {
        socksTunnel(proxy, host, target.port, timeout).then(socket => {
          if (res.destroyed) socket.destroy();
          callback(null, socket);
        }, callback);
      };
    }
    const upstream = (forward ? transport : http).request({
      ...(forward ? endpoint : target),
      path: forward ? url.href : url.pathname + url.search,
      method: req.method, headers,
    }, response => {
      if (via && snapshot === pool && response.statusCode < 400 && failed.delete(index)) report();
      if (forward && [402,407,429,502,503,504].includes(response.statusCode)) advance(snapshot,index);
      res.writeHead(response.statusCode, response.headers);
      response.on('error', () => res.destroy());
      if (via && onTraffic && response.statusCode < 400) onTraffic(req.socket.remotePort);
      if (via) response.on('data', data => {
        stats.received += data.length;
        stats.last = Date.now();
      });
      response.pipe(res);
    });
    const timer = setTimeout(() => upstream.destroy(), timeout);
    upstream.once('response', () => clearTimeout(timer));
    upstream.once('close', () => clearTimeout(timer));
    upstream.on('error', () => {
      if (via && !res.destroyed && !res.headersSent) advance(snapshot,index);
      if (res.headersSent) res.destroy();
      else res.writeHead(502).end();
    });
    res.on('close', () => upstream.destroy());
    req.on('error', () => upstream.destroy());
    if (via) req.on('data', data => { stats.sent += data.length; });
    req.pipe(upstream);
  });

  server.on('connect', (req, client, clientHead) => {
    client.on('error', () => client.destroy());
    const match = /^(\[[\da-f:.]+\]|[a-z0-9._-]+):(\d{1,5})$/i.exec(req.url);
    if (!match || !hostname(match[1]) || !Number(match[2]) || Number(match[2]) > 65535 ||
        (match[1].startsWith('[') && !net.isIPv6(hostname(match[1])))) {
      client.end('HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n');
      return;
    }
    const host = hostname(match[1]);
    const via = route(host, 'CONNECT');
    const snapshot = pool;
    const attemptTimeout = via && snapshot.length > 1 ? Math.min(timeout, 5000) : timeout;
    let cancel;
    client.once('close', () => cancel?.());
    const order = Array.from({length:snapshot.length},(_,n)=>(active+n)%snapshot.length)
      .filter((i,n)=>n===0 || !(until.get(i)?.time>Date.now()));
    attempt(active, order.length);
    function attempt(index, remaining) {
      const proxy = snapshot[index];
      const {socks, transport, credentials, endpoint} = options(proxy);
      let pending;
      let settled = false;
      const timer = setTimeout(() => fail(504), attemptTimeout);
      function fail(code = 502) {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        pending?.destroy();
        if (client.destroyed) return;
        if (via && remaining === 1 && snapshot === pool) {
          cooldown(index,code);
          report();
        }
        if (via && remaining > 1) {
          if(snapshot===pool) cooldown(index,code);
          advance(snapshot,index);
          attempt(order[order.length-remaining+1], remaining - 1);
          return;
        }
        const reason = http.STATUS_CODES[code] || 'Proxy Error';
        client.end('HTTP/1.1 ' + code + ' ' + reason + '\r\nConnection: close\r\nContent-Length: 0\r\n\r\n');
      }
      function establish(socket, serverHead) {
        if (settled || client.destroyed) return socket.destroy();
        settled = true;
        clearTimeout(timer);
        if (via && snapshot === pool && failed.delete(index)) report();
        if (via && snapshot === pool && active !== index && remaining < snapshot.length) {
          active = index;
          report();
        }
        socket.on('error' , () => client.destroy());
        socket.once('close', () => client.end());
        client.once('close', () => socket.destroy());
        client.write('HTTP/1.1 200 Connection established\r\n\r\n');
        // Both parsers can already have consumed bytes from the tunnel.
        if (serverHead?.length) client.write(serverHead);
        if (clientHead.length) socket.write(clientHead);
        if (via) {
          stats.sent+=clientHead.length;
          client.on('data',data=>{stats.sent+=data.length;});
          socket.on('data',data=>{stats.received+=data.length;stats.last=Date.now();});
          const clientPort = client.remotePort;
          let sent = clientHead.length > 0;
          client.once('data', () => { sent = true; });
          socket.on('data', () => { if (sent && onTraffic) onTraffic(clientPort); });
        }
        socket.pipe(client);
        client.pipe(socket);
      }
      if (via && socks) {
        socksTunnel(proxy, host, Number(match[2]), attemptTimeout)
          .then(socket => establish(socket), error => fail(/auth/i.test(error.message) ? 407 : 502));
      } else if (via) {
        pending = transport.request({
          ...endpoint, method: 'CONNECT', path: req.url,
          headers: { Host: req.url, ...credentials },
        });
        pending.on('connect', (response, socket, head) => {
          if (response.statusCode !== 200) {
            socket.destroy();
            fail(response.statusCode >= 400 ? response.statusCode : 502);
            return;
          }
          establish(socket, head);
        });
        pending.end();
      } else {
        pending = net.connect({ host, port: Number(match[2]) }, () => establish(pending));
      }
      pending?.on('error', () => fail());
      cancel = () => { if (!settled) fail(); };
    }
  });
  server.on('connection', socket=>{
    if(paused) return socket.destroy();
    clients.add(socket);
    socket.once('close',()=>clients.delete(socket));
  });
  server.control = cmd=>{
    if(cmd==='next' && pool.length>1) active=next(active);
    else if(cmd==='pause') paused=true;
    else if(cmd==='resume') paused=false;
    else return false;
    if(cmd!=='resume') for(const socket of clients) socket.destroy();
    report();
    return true;
  };
  server.snapshot=()=>({paused,index:active,count:pool.length,failed:[...failed],...stats});
  server.setPool = (list, onChange = () => {}) => {
    if (!list.length || list.length > 8 || list.some(p => !p?.host || !p.port)) throw Error('Invalid pool');
    pool = list.slice();
    active = 0;
    failed.clear(); until.clear();
    notify = onChange;
    report();
  };
  return server;
}

module.exports = { createBridge };

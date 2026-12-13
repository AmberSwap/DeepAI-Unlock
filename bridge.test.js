'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const net = require('node:net');
const { once } = require('node:events');
const { createBridge } = require('./bridge');

const host = '127.0.0.1';
async function listen(t, server) {
  server.listen(0, host);
  await once(server, 'listening');
  t.after(() => server.close());
  return server.address().port;
}

async function exchange(port, request) {
  const socket = net.connect(port, host);
  socket.setTimeout(3000, () => socket.destroy(Error('timeout')));
  socket.write(request);
  let data = '';
  for await (const chunk of socket) data += chunk;
  return data;
}

test('direct CONNECT preserves early data and respects domain boundaries', async t => {
  const target = await listen(t, net.createServer(s => s.once('data', data => s.end(data))));
  const port = await listen(t, createBridge({}, ['27.0.0.1']));
  const reply = await exchange(port, 'CONNECT 127.0.0.1:' + target + ' HTTP/1.1\r\nHost: test\r\n\r\nping');
  assert.match(reply, /^HTTP\/1.1 200 .*\r\n\r\nping$/);
});

test('split CONNECT reply, auth, early bytes in both directions', async t => {
  const upstream = net.createServer(s => s.once('data', request => {
    assert.match(request.toString(), /Host: api.example.test:443/i);
    assert.match(request.toString(), /Proxy-Authorization: Basic dTpw/i);
    s.write('HTTP/1.1 200 OK\r\n');
    setTimeout(() => s.write('\r\nfirst-'), 10);
    s.once('data', data => s.end(data));
  }));
  const proxy = { host, port: await listen(t, upstream), user: 'u', pass: 'p' };
  const port = await listen(t, createBridge(proxy, ['example.test']));
  const reply = await exchange(port, 'CONNECT api.example.test:443 HTTP/1.1\r\nHost: test\r\n\r\nsecond');
  assert.match(reply, /\r\n\r\nfirst-second$/);
});

for (const status of [407, 504]) {
  test('anonymous proxy, status ' + status, async t => {
    const upstream = net.createServer(s => s.once('data', request => {
      assert.doesNotMatch(request.toString(), /proxy-authorization/i);
      if (status === 407) s.end('HTTP/1.1 407 Proxy Authentication Required\r\n\r\n');
    }));
    const proxy = { host, port: await listen(t, upstream) };
    const port = await listen(t, createBridge(proxy, ['example.test'], () => {}, 350));
    const reply = await exchange(port, 'CONNECT example.test:443 HTTP/1.1\r\nHost: test\r\n\r\n');
    assert.equal(reply.split(' ')[1], String(status));
  });
}

test('direct HTTP respects port and strips proxy credentials', async t => {
  const target = await listen(t, http.createServer((req, res) => {
    assert.equal(req.headers['proxy-authorization'], undefined);
    res.end(req.url);
  }));
  const port = await listen(t, createBridge({}, []));
  const reply = await exchange(port, 'GET http://127.0.0.1:' + target +
    '/path?q=1 HTTP/1.1\r\nHost: test\r\nProxy-Authorization: Basic xxx\r\nConnection: close\r\n\r\n');
  assert.ok(reply.endsWith('/path?q=1'));
});

test('invalid CONNECT leaves server available', async t => {
  const port = await listen(t, createBridge({}, []));
  for (const address of ['example.test:99999', 'example.test:0']) {
    assert.match(await exchange(port, 'CONNECT ' + address + ' HTTP/1.1\r\nHost: x\r\n\r\n'), /^HTTP\/1.1 400/);
  }
});

for (const failure of [407, 429, 502, 'timeout']) {
  test('pool retries before CONNECT only, keeps reserve after '+failure, async t => {
    let calls = 0;
    const bad = await listen(t, net.createServer(s => s.once('data', () => {
      calls++;
      if (failure !== 'timeout') s.end('HTTP/1.1 '+failure+' Failed\r\n\r\n');
    })));
    const good = await listen(t, net.createServer(s => s.once('data', request => {
      assert.match(request.toString(),/Basic dTpw/);
      s.write('HTTP/1.1 200 OK\r\n\r\n');
      s.once('data',data=>s.end(data));
    })));
    const bridge = createBridge({}, ['example.test'], undefined, 350);
    const events = [];
    bridge.setPool([{host,port:bad},{host,port:good,user:'u',pass:'p'}], i=>events.push(i));
    const port = await listen(t, bridge);
    for(let i=0;i<2;i++){
      const reply = await exchange(port,'CONNECT example.test:443 HTTP/1.1\r\nHost: example.test\r\n\r\nping');
      assert.match(reply,/200 .*?\r\n\r\nping$/);
    }
    assert.equal(calls,1);
    assert.deepEqual(events,[0,1]);
  });
}

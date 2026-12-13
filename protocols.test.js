'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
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

for (const protocol of ['socks4', 'socks4a', 'socks5', 'socks5h']) {
  for (const tunnel of [true, false]) {
    test(protocol + (tunnel ? ' CONNECT' : ' HTTP'), async t => {
      const remote = protocol.endsWith('a') || protocol.endsWith('h');
      const v4 = protocol.startsWith('socks4');
      const name = remote ? 'service.example' : 'localhost';
      const upstream = net.createServer(socket => {
        function accept(data) {
          if (v4) {
            assert.equal(data[0], 4);
            assert.equal(data[1], 1);
            assert.equal(data.readUInt16BE(2), 8080);
            assert.equal(data.toString('ascii', 8), remote ? 'u\0service.example\0' : 'u\0');
            socket.write(Buffer.from([0, 90, 0, 0, 0, 0, 0, 0]));
          } else {
            assert.equal(data[1], 1);
            if (remote) {
              assert.equal(data[3], 3);
              assert.equal(data.toString('ascii', 5, -2 + data.length), name);
            } else assert.ok([1, 4].includes(data[3]));
            assert.equal(data.readUInt16BE(data.length - 2), 8080);
            socket.write(Buffer.from([5, 0, 0, 1, 127, 0, 0, 1, 1, 1]));
          }
          socket.once('data', payload => {
            if (tunnel) assert.equal(payload.toString(), 'hello');
            else assert.match(payload.toString(), /^GET \/test HTTP/);
            socket.end('HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\ndone');
          });
        }
        if (v4) socket.once('data', accept);
        else socket.once('data', greeting => {
          assert.equal(greeting[0], 5);
          socket.write(Buffer.from([5, 2]));
          socket.once('data', login => {
            assert.deepEqual([...login], [1, 1, 117, 1, 112]);
            socket.write(Buffer.from([1, 0]));
            socket.once('data', accept);
          });
        });
      });
      const proxy = { host, protocol, user: 'u', pass: v4 ? '' : 'p', port: await listen(t, upstream) };
      const port = await listen(t, createBridge(proxy, [name]));
      const client = net.connect(port, host);
      client.setTimeout(3000, () => client.destroy(Error('timeout')));
      const request = tunnel ? 'CONNECT ' + name + ':8080' : 'GET http://' + name + ':8080/test';
      client.write(request + ' HTTP/1.1\r\nHost: ' + name + '\r\nConnection: close\r\n\r\n' + (tunnel ? 'hello' : ''));
      let reply = '';
      for await (const chunk of client) reply += chunk;
      assert.match(reply, /done$/);
    });
  }
}

const test = require('node:test');
const assert = require('node:assert/strict');
const net = require('node:net');
const {once} = require('node:events');
const {createBridge} = require('./bridge');

test('pause closes CONNECT, resume reopens it, next changes upstream', {timeout:5000}, async t => {
  const host = '127.0.0.1';
  const sockets = new Set();
  t.after(() => { for (const socket of sockets) socket.destroy(); });
  const track = socket => {
    sockets.add(socket);
    socket.on('error', () => {});
    socket.once('close', () => sockets.delete(socket));
    return socket;
  };
  async function listen(server) {
    server.listen(0, host);
    await once(server, 'listening');
    t.after(() => server.close());
    return server.address().port;
  }
  async function proxy(marker) {
    return {host, port:await listen(net.createServer(socket => {
      track(socket);
      socket.once('data', () => socket.write('HTTP/1.1 200 OK\r\n\r\n'+marker));
    }))};
  }
  const bridge = createBridge({}, ['example.test']);
  bridge.setPool([await proxy('first'),await proxy('second')]);
  const port = await listen(bridge);
  function open() {
    return track(net.connect(port,host, function () {
      this.write('CONNECT example.test:443 HTTP/1.1\r\nHost: example.test:443\r\n\r\n');
    }));
  }
  async function handshake(socket, marker) {
    let output = '';
    while (!output.includes(marker)) output += (await once(socket,'data'))[0];
    assert.match(output,/^HTTP\/1\.1 200/);
  }
  const first = open();
  await handshake(first,'first');
  const closed = once(first,'close');
  bridge.control('pause');
  await closed;
  assert.equal(bridge.snapshot().paused,true);
  const blocked = open();
  let bytes = 0;
  blocked.on('data', data => { bytes += data.length; });
  await new Promise(resolve => blocked.once('close', resolve));
  assert.equal(bytes,0);
  bridge.control('resume');
  const resumed = open();
  await handshake(resumed,'first');
  bridge.control('next');
  assert.equal(bridge.snapshot().index,1);
  await handshake(open(),'second');
});
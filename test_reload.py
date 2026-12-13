import json, os, socket, socketserver, subprocess, tempfile, threading, time, unittest
from pathlib import Path


class Fake(socketserver.StreamRequestHandler):
    def handle(self):
        while self.rfile.readline() not in (b'',b'\r\n'):
            pass
        self.wfile.write(b'HTTP/1.1 '+self.server.response+b'\r\n\r\n')


class Reload(unittest.TestCase):
    def test_hot_reload(self):
        root=Path(__file__).parent.resolve()
        profile=Path(tempfile.mkdtemp())
        def server(reply):
            proxy=socketserver.ThreadingTCPServer(('127.0.0.1',0),Fake)
            proxy.response=reply
            threading.Thread(target=proxy.serve_forever,daemon=True).start()
            self.addCleanup(proxy.server_close)
            self.addCleanup(proxy.shutdown)
            return "127.0.0.1:"+str(proxy.server_address[1])
        bad, first, second=server(b'407 Auth'),server(b'200 OK\r\n\r\nfirst'),server(b'200 OK\r\n\r\nsecond')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        def save(main,reserves):
            cfg=dict(pasted=main,reserves=reserves,local={'port':port},proxyHosts=['example.test'],shimPortRange=1)
            (profile/'config.json').write_text(json.dumps(cfg),'utf8')
        save(bad,[first])
        proc=subprocess.Popen([os.environ.get('TEST_NODE','node.exe'),str(root/'deepai-unlock.js'),'--shim'],
                              creationflags=subprocess.CREATE_NO_WINDOW,env=dict(os.environ,DEEPAI_UNLOCK_DATA_DIR=str(profile)))
        try:
            def check(marker):
                with socket.create_connection(('127.0.0.1',port),timeout=3) as c:
                    c.sendall(b'CONNECT example.test:443 HTTP/1.1\r\nHost: example.test\r\n\r\n')
                    self.assertIn(marker,c.makefile('rb').read())
            for _ in range(60):
                if (profile/'shim-state.json').exists():break
                time.sleep(.05)
            self.assertEqual(json.loads((profile/'shim-state.json').read_text())['pid'],proc.pid)
            check(b'first')
            save(second,[])
            time.sleep(1.6)
            check(b'second')
        finally:
            proc.terminate()
            proc.wait(timeout=5)

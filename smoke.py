"""End-to-end test for a disposable Linux machine with the system service installed."""
import hashlib
import json
import secrets
import socket
import ssl
import subprocess
import time


def admin(*args):
    return subprocess.check_output(['sudo', 'crazychess', *args], text=True).strip()


pin = admin('address').split('#')[1]
context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
context.check_hostname = False
context.verify_mode = ssl.CERT_NONE


def call(op, key, **fields):
    request = dict(protocol=1, op=op, token=key, **fields)
    with socket.create_connection(('127.0.0.1', 7348), 3) as tcp, context.wrap_socket(tcp) as conn:
        assert hashlib.sha256(conn.getpeercert(True)).hexdigest() == pin
        conn.sendall(json.dumps(request).encode() + b'\n')
        with conn.makefile('rb') as stream:
            result = json.loads(stream.readline())
    assert result['ok'], result
    return result


if __name__ == '__main__':
    keys = [secrets.token_hex(32) for _ in range(3)]
    one = call('create', keys[0], color='b', crazy=False, minutes=5)['code']
    two = call('create', keys[2], color='w', crazy=True, minutes=15)['code']
    guest = call('join', keys[1], code=one)
    call('move', keys[1], code=one, version=guest['version'], start=[6,4], end=[4,4])
    admin('pause', one)
    assert call('sync', keys[0], code=one)['phase'] == 'paused'
    assert call('sync', keys[2], code=two)['phase'] == 'waiting'
    admin('restart')
    for attempt in range(20):
        try:
            restored = call('sync', keys[0], code=one)
            break
        except OSError:
            time.sleep(.25)
    assert restored['state']['board'][4][4] == 'wP'
    admin('resume', one)
    assert call('sync', keys[1], code=one)['phase'] == 'active'
    admin('close', one)
    assert call('sync', keys[0], code=one)['phase'] == 'finished'
    admin('close', two)
    print('TLS, two rooms, moves, pause/resume/close and restart passed.')

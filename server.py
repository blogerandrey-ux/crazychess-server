import argparse
import asyncio
import json
import logging
import ssl
import sys
import time

from rooms import GameError, Rooms


async def serve(args):
    rooms = Rooms(args.db)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(args.cert, args.key)
    limits = {}
    active = 0

    async def client(reader, writer):
        nonlocal active
        active += 1
        try:
            if active > 256:
                return
            line = await asyncio.wait_for(reader.readline(), 6)
            if not line.endswith(b'\n'):
                return
            req = json.loads(line)
            peer = writer.get_extra_info('peername')[0]
            # Limit invitation attempts/creation separately from regular play.
            if isinstance(req, dict) and req.get('op') in ('create', 'join'):
                now = time.monotonic()
                stamp, count = limits.get(peer, (now, 0))
                if now-stamp >= 60:
                    stamp, count = now, 0
                if count >= 24:
                    raise GameError('Слишком много попыток. Попробуйте через минуту')
                limits[peer] = (stamp, count+1)
            response = {'ok': True, **rooms.request(req)}
        except (GameError, ValueError, UnicodeError, RecursionError) as exc:
            response = {'ok': False, 'error': str(exc) if isinstance(exc, GameError) else 'Некорректный запрос'}
        except (TimeoutError, ConnectionError, asyncio.TimeoutError):
            return
        except Exception:
            logging.exception('Room request failed')
            response = {'ok': False, 'error': 'Ошибка сервера'}
        finally:
            try:
                if 'response' in locals():
                    writer.write(json.dumps(response, ensure_ascii=False).encode() + b'\n')
                    await asyncio.wait_for(writer.drain(), 5)
            except (OSError, asyncio.TimeoutError):
                pass
            finally:
                active -= 1
                writer.close()

    listener = await asyncio.start_server(client, args.bind, args.port, ssl=context,
                                          ssl_handshake_timeout=5, limit=8192)
    logging.warning('CrazyChess listening on %s:%s', args.bind, args.port)
    async with listener:
        while True:
            with rooms.transaction():
                rooms.maintain(time.time())
            for peer, (stamp, _) in list(limits.items()):
                if time.monotonic()-stamp >= 60:
                    del limits[peer]
            await asyncio.sleep(30)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('command', choices=['serve','list','pause','resume','close'])
    p.add_argument('code', nargs='?')
    p.add_argument('--db', default='/var/lib/crazychess/rooms.sqlite')
    p.add_argument('--bind', default='0.0.0.0')
    p.add_argument('--port', type=int, default=7348)
    p.add_argument('--cert', default='/etc/crazychess/server.crt')
    p.add_argument('--key', default='/etc/crazychess/server.key')
    args = p.parse_args()
    if args.command == 'serve':
        asyncio.run(serve(args))
    else:
        try:
            result = Rooms(args.db).admin(args.command, (args.code or '').upper())
        except GameError as exc:
            sys.exit(str(exc))
        if args.command == 'list':
            print('КОД        СОСТОЯНИЕ     ПРАВИЛА   МИН   ПОЛУХОДЫ')
            labels = {'waiting':'ожидание', 'active':'игра', 'paused':'пауза'}
            for code, phase, mode, minutes, moves in result:
                print(f'{code:10} {labels[phase]:12} {mode:8} {minutes:3}   {moves}')
            if not result:
                print('Сейчас нет открытых комнат.')
        else:
            print('Готово.')


if __name__ == '__main__':
    main()

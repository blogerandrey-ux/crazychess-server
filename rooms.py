"""Authoritative rooms and local operator commands. Uses Python's standard library."""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager

from rules import Position, other

TIMES = (3, 5, 10, 15)
LIMIT = 128
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'


class GameError(ValueError):
    pass


def pack(pos):
    return dict(board=pos.board, turn=pos.turn, ep=pos.ep,
                rights=sorted(pos.castle_rights),
                buffs=[[r, c, flags] for (r, c), flags in pos.turn_buffs.items() if any(flags.values())])


def unpack(state):
    pos = object.__new__(Position)
    pos.crazy_mode = state['crazy']
    pos.board = state['board']
    pos.turn = state['turn']
    pos.ep = tuple(state['ep']) if state['ep'] else None
    pos.castle_rights = set(map(tuple, state['rights']))
    pos.turn_buffs = {(r, c): flags for r, c, flags in state['buffs']}
    return pos


def coordinates(value):
    if type(value) is not list or len(value) != 2 or any(type(i) is not int or not 0 <= i < 8 for i in value):
        raise GameError('Некорректная клетка')
    return tuple(value)


def balances(state, now):
    result = dict(state['remaining'])
    if state['phase'] == 'active':
        side = state['turn']
        result[side] = max(0, result[side] - max(0, now - state['since']))
    return result


def finish(state, reason, winner=None):
    state.update(phase='finished', reason=reason, winner=winner)


class Rooms:
    def __init__(self, database):
        self.db = sqlite3.connect(database, timeout=5, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS rooms (code TEXT PRIMARY KEY, host TEXT UNIQUE NOT NULL, '
                        'guest TEXT, state TEXT NOT NULL, touched REAL NOT NULL)')

    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def row(self, code):
        if not isinstance(code, str) or not re.fullmatch('[A-Z2-9]{7}', code):
            raise GameError('Проверьте код комнаты')
        row = self.db.execute('SELECT * FROM rooms WHERE code=?', (code,)).fetchone()
        if row is None:
            raise GameError('Комната не найдена')
        return row

    def save(self, code, state, now):
        state['version'] += 1
        self.db.execute('UPDATE rooms SET state=?, touched=? WHERE code=?',
                        (json.dumps(state, ensure_ascii=False), now, code))

    def current(self, row, now):
        state = json.loads(row['state'])
        if state['phase'] == 'active' and balances(state, now)[state['turn']] <= 0:
            state['remaining'] = balances(state, now)
            finish(state, 'Время истекло', other(state['turn']))
            self.save(row['code'], state, now)
        return state

    def maintain(self, now):
        for row in self.db.execute('SELECT * FROM rooms').fetchall():
            state = self.current(row, now)
            age = now - row['touched']
            if ((state['phase'] == 'waiting' and age > 86400)
                    or (state['phase'] == 'finished' and age > 7*86400
                        and state['version'] == json.loads(row['state'])['version'])):
                self.db.execute('DELETE FROM rooms WHERE code=?', (row['code'],))

    def create(self, req, key, now):
        old = self.db.execute('SELECT * FROM rooms WHERE host=?', (key,)).fetchone()
        if old:
            return old
        color, crazy, minutes = (req.get(k) for k in ('color', 'crazy', 'minutes'))
        if color not in ('w', 'b') or type(crazy) is not bool or type(minutes) is not int or minutes not in TIMES:
            raise GameError('Неверные настройки партии')
        count = self.db.execute("SELECT count(*) FROM rooms WHERE json_extract(state,'$.phase') != 'finished'").fetchone()[0]
        if count >= LIMIT:
            raise GameError('Все комнаты заняты')
        state = dict(pack(Position(crazy)), phase='waiting', version=1, crazy=crazy, minutes=minutes,
                     owner=color, history=[], last=None, reason='', winner=None, since=now,
                     remaining={'w': minutes*60, 'b': minutes*60})
        while True:
            code = ''.join(secrets.choice(ALPHABET) for _ in range(7))
            if not self.db.execute('SELECT 1 FROM rooms WHERE code=?', (code,)).fetchone():
                break
        self.db.execute('INSERT INTO rooms VALUES(?,?,NULL,?,?)', (code, key, json.dumps(state), now))
        return self.row(code)

    def request(self, req):
        if not isinstance(req, dict) or req.get('protocol') != 1:
            raise GameError('Несовместимая версия клиента')
        token = req.get('token')
        if not isinstance(token, str) or not re.fullmatch('[0-9a-f]{64}', token):
            raise GameError('Некорректный ключ игрока')
        key = hashlib.sha256(token.encode()).hexdigest()
        op = req.get('op')
        if op not in ('create', 'join', 'sync', 'move'):
            raise GameError('Неизвестная команда')
        now = time.time()
        with self.transaction():
            row = self.create(req, key, now) if op == 'create' else self.row(req.get('code'))
            state = self.current(row, now)
            code = row['code']
            if key == row['host']:
                side = state['owner']
            elif key == row['guest']:
                side = other(state['owner'])
            elif op == 'join' and row['guest'] is None and state['phase'] == 'waiting':
                side = other(state['owner'])
                self.db.execute('UPDATE rooms SET guest=? WHERE code=?', (key, code))
                state.update(phase='active', since=now)
                self.save(code, state, now)
            else:
                raise GameError('Нет места или доступа к этой комнате')
            # An outdated move returns the authoritative snapshot. Replaying it cannot move twice.
            if op == 'move' and req.get('version') == state['version']:
                self.move(state, side, req, now)
                self.save(code, state, now)
            out = dict(code=code, color=side, version=state['version'], phase=state['phase'],
                       remaining=balances(state, now))
            if op != 'sync' or req.get('version') != state['version']:
                out['state'] = state
            return out

    def move(self, state, side, req, now):
        if state['phase'] != 'active' or side != state['turn']:
            raise GameError('Сейчас нельзя ходить')
        start, end = coordinates(req.get('start')), coordinates(req.get('end'))
        pos = unpack(state)
        piece = pos.board[start[0]][start[1]]
        if not piece or piece[0] != side or end not in pos.get_moves(*start):
            raise GameError('Недопустимый ход')
        promo = req.get('promo')
        if (pos.is_promotion(start, end) and promo not in ('Q','R','B','N')
                or not pos.is_promotion(start, end) and promo is not None):
            raise GameError('Недопустимое превращение')
        state['remaining'] = balances(state, now)
        note, winner = pos.apply(start, end, promo)
        state['history'].append(note)
        state.update(last=[start, end], since=now)
        if winner:
            finish(state, 'Король взят', winner)
        else:
            pos.roll_turn_rng()
            if next(pos.actions(), None) is None:
                finish(state, 'Нет ходов', other(pos.turn))
        state.update(pack(pos))

    def admin(self, command, code=None):
        with self.transaction():
            now = time.time()
            if command == 'list':
                self.maintain(now)
                result = []
                for row in self.db.execute('SELECT * FROM rooms ORDER BY touched DESC'):
                    state = json.loads(row['state'])
                    if state['phase'] != 'finished':
                        result.append((row['code'], state['phase'], 'Crazy' if state['crazy'] else 'Classic',
                                       state['minutes'], len(state['history'])))
                return result
            row = self.row(code)
            state = self.current(row, now)
            if command == 'pause' and state['phase'] == 'active':
                state.update(remaining=balances(state, now), phase='paused')
            elif command == 'resume' and state['phase'] == 'paused':
                state.update(phase='active', since=now)
            elif command == 'close' and state['phase'] != 'finished':
                state['remaining'] = balances(state, now)
                finish(state, 'Комната закрыта администратором')
            else:
                raise GameError('Команда недоступна для этой комнаты')
            self.save(code, state, now)

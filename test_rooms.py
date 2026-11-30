import os
import tempfile
import unittest
from unittest.mock import patch

from rooms import GameError, Rooms


class RoomsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp.name, 'rooms.db')
        self.store = Rooms(self.path)
        self.a, self.b, self.c = ['%064x' % i for i in (1, 2, 3)]
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(lambda: self.store.db.close())

    def call(self, op, key, code=None, **values):
        return self.store.request(dict(protocol=1, op=op, token=key, code=code, **values))

    def create(self, key, **changes):
        settings = dict(color='b', minutes=3, crazy=False)
        settings.update(changes)
        return self.call('create', key, **settings)

    def test_isolation_roles_retry_persistence(self):
        one = self.create(self.a)
        two = self.create(self.c, minutes=15, crazy=True)
        self.assertNotEqual(one['code'], two['code'])
        self.assertEqual(self.create(self.a)['code'], one['code'])
        code = one['code']
        b = self.call('join', self.b, code)
        self.assertEqual(b['color'], 'w')
        self.assertEqual(self.call('join', self.b, code)['version'], b['version'])
        with self.assertRaises(GameError):
            self.call('join', self.c, code)
        with self.assertRaises(GameError):
            self.call('sync', self.b, two['code'])
        with self.assertRaises(GameError):
            self.call('move', self.a, code, version=b['version'], start=[1,0], end=[2,0])
        with self.assertRaises(GameError):
            self.call('move', self.b, code, version=b['version'], start=[6,0], end=[2,0])
        m = dict(version=b['version'], start=[6,4], end=[4,4])
        self.call('move', self.b, code, **m)
        self.assertEqual(len(self.call('move', self.b, code, **m)['state']['history']), 1)
        self.store.db.close()
        self.store = Rooms(self.path)
        self.assertEqual(self.call('sync', self.a, code)['state']['board'][4][4], 'wP')
        self.assertEqual(self.call('sync', self.c, two['code'])['phase'], 'waiting')

    def test_admin_and_clocks(self):
        with patch('rooms.time.time', return_value=100):
            code = self.create(self.a)['code']
        with patch('rooms.time.time', return_value=160):
            joined = self.call('join', self.b, code)
            self.assertEqual(joined['remaining']['w'], 180)
        with patch('rooms.time.time', return_value=180):
            self.store.admin('pause', code)
        with patch('rooms.time.time', return_value=250):
            self.assertEqual(self.call('sync', self.b, code)['remaining']['w'], 160)
            self.store.admin('resume', code)
        with patch('rooms.time.time', return_value=411):
            done = self.call('sync', self.a, code)
            self.assertEqual(done['state']['winner'], 'b')
            self.assertEqual(done['phase'], 'finished')
        second = self.create(self.c)['code']
        self.store.admin('close', second)
        self.assertFalse(self.store.admin('list'))

    def test_two_live_boards_and_independent_pause(self):
        one = self.create(self.a, color='w')['code']
        two = self.create(self.c, color='w', crazy=True, minutes=15)['code']
        first = self.call('join', self.b, one)
        second = self.call('join', 'f'*64, two)
        self.call('move', self.a, one, version=first['version'], start=[6,4], end=[4,4])
        self.store.admin('pause', one)
        moved = self.call('move', self.c, two, version=second['version'], start=[6,3], end=[4,3])
        self.assertEqual(moved['state']['board'][4][3], 'wP')
        self.assertEqual(moved['state']['board'][6][4], 'wP')
        self.assertEqual(moved['phase'], 'active')
        paused = self.call('sync', self.b, one)
        self.assertEqual(paused['phase'], 'paused')
        self.assertIsNone(paused['state']['board'][4][3])


if __name__ == '__main__':
    unittest.main()

import random


class Position:
    def __init__(self, crazy_mode=True):
        self.board = [[None for _ in range(8)] for _ in range(8)]
        self.turn = 'w'
        self.crazy_mode = crazy_mode
        self.castle_rights = {(r, c) for r in (0, 7) for c in (0, 7)}
        self.ep = None
        self.turn_buffs = {}

        self.setup_standard_board()
        if self.crazy_mode:
            self.roll_turn_rng()

    def setup_standard_board(self):
        back_rank = ['R', 'N', 'B', 'Q', 'K', 'B', 'N', 'R']
        for c in range(8):
            self.board[0][c] = 'b' + back_rank[c]
            self.board[1][c] = 'bP'
            self.board[6][c] = 'wP'
            self.board[7][c] = 'w' + back_rank[c]

    def roll_turn_rng(self):
        """Скрытый бросок кубиков для безумного режима"""
        self.turn_buffs.clear()
        if not self.crazy_mode:
            return

        for r in range(8):
            for c in range(8):
                piece = self.board[r][c]
                if not piece:
                    continue

                ptype = piece[1]
                buffs = {}

                if ptype == 'P':
                    buffs['rook_attack'] = random.random() < 0.50
                    buffs['back_attack'] = random.random() < 0.10
                elif ptype == 'Q':
                    buffs['invulnerable'] = random.random() < 0.20
                elif ptype == 'R':
                    buffs['invulnerable'] = random.random() < 0.05

                self.turn_buffs[(r, c)] = buffs

    def can_land_on(self, r, c, mover_color):
        target = self.board[r][c]
        if target is None:
            return True
        if target[0] != mover_color:
            return True
        # В безумном режиме можно срубить своего короля
        if self.crazy_mode and target[0] == mover_color and target[1] == 'K':
            return True
        return False

    def get_moves(self, r, c, with_castling=True):
        piece = self.board[r][c]
        if not piece:
            return []

        color, ptype = piece[0], piece[1]
        buffs = self.turn_buffs.get((r, c), {}) if self.crazy_mode else {}
        moves = []

        # Телепортация неуязвимого ферзя (только в Crazy режиме)
        if self.crazy_mode and ptype == 'Q' and buffs.get('invulnerable', False):
            for row in range(8):
                for col in range(8):
                    if self.board[row][col] is None:
                        moves.append((row, col))

        # Движение по прямым
        if ptype in ['R', 'Q'] or (self.crazy_mode and ptype == 'P' and buffs.get('rook_attack', False)):
            directions = [(-1, 0), (1, 0), (0, -1), (0, 1)]
            for dr, dc in directions:
                nr, nc = r + dr, c + dc
                while 0 <= nr < 8 and 0 <= nc < 8:
                    target = self.board[nr][nc]
                    if target is None:
                        if ptype != 'P':
                            moves.append((nr, nc))
                    else:
                        if self.can_land_on(nr, nc, color):
                            moves.append((nr, nc))
                        break
                    nr += dr
                    nc += dc

        # Движение по диагоналям
        if ptype in ['B', 'Q']:
            directions = [(-1, -1), (-1, 1), (1, -1), (1, 1)]
            for dr, dc in directions:
                nr, nc = r + dr, c + dc
                while 0 <= nr < 8 and 0 <= nc < 8:
                    target = self.board[nr][nc]
                    if target is None:
                        moves.append((nr, nc))
                    else:
                        if self.can_land_on(nr, nc, color):
                            moves.append((nr, nc))
                        break
                    nr += dr
                    nc += dc

        # Конь
        if ptype == 'N':
            jumps = [(-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1)]
            for dr, dc in jumps:
                nr, nc = r + dr, c + dc
                if 0 <= nr < 8 and 0 <= nc < 8 and self.can_land_on(nr, nc, color):
                    moves.append((nr, nc))

        # Король
        if ptype == 'K':
            if with_castling:
                moves.extend(self.castles(r, c, color))
            for dr in [-1, 0, 1]:
                for dc in [-1, 0, 1]:
                    if dr == 0 and dc == 0:
                        continue
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < 8 and 0 <= nc < 8 and self.can_land_on(nr, nc, color):
                        moves.append((nr, nc))

        # Пешка
        if ptype == 'P':
            direction = -1 if color == 'w' else 1
            start_row = 6 if color == 'w' else 1

            if 0 <= r + direction < 8 and self.board[r + direction][c] is None:
                moves.append((r + direction, c))
                if r == start_row and self.board[r + 2 * direction][c] is None:
                    moves.append((r + 2 * direction, c))

            for dc in [-1, 1]:
                nr, nc = r + direction, c + dc
                if 0 <= nr < 8 and 0 <= nc < 8:
                    if (self.ep == (nr, nc) and self.board[r][nc] == other(color) + 'P'
                            or self.board[nr][nc] and self.can_land_on(nr, nc, color)):
                        moves.append((nr, nc))

            # Взятие назад по диагонали (только в Crazy режиме)
            if self.crazy_mode and buffs.get('back_attack', False):
                for dc in [-1, 1]:
                    nr, nc = r - direction, c + dc
                    if 0 <= nr < 8 and 0 <= nc < 8 and self.board[nr][nc] is not None:
                        if self.can_land_on(nr, nc, color):
                            moves.append((nr, nc))

        return list(set(moves))

    def castles(self, r, c, color):
        home = 7 if color == 'w' else 0
        if (r, c) != (home, 4):
            return
        for corner, step in ((7, 1), (0, -1)):
            if (r, corner) not in self.castle_rights or self.board[r][corner] != color + 'R':
                continue
            if any(self.board[r][file] for file in range(c + step, corner, step)):
                continue
            # Поставить короля на каждое поле пути, чтобы учесть вскрытые линии
            # и особые взятия пешек. Телепортация ферзя взятием не является.
            test = self.copy()
            test.board[r][c] = None
            for file in (c, c + step, c + 2 * step):
                test.board[r][file] = color + 'K'
                attacked = next(test.attackers((r, file), other(color)), None) is not None
                test.board[r][file] = None
                if attacked:
                    break
            else:
                yield r, c + 2 * step

    def attackers(self, target, color):
        """Фигуры цвета color, способные взять фигуру на занятой клетке target."""
        for r, row in enumerate(self.board):
            for c, man in enumerate(row):
                if man and man[0] == color and target in self.get_moves(r, c, False):
                    yield r, c

    def copy(self):
        result = object.__new__(Position)
        result.board = [row[:] for row in self.board]
        result.turn = self.turn
        result.crazy_mode = self.crazy_mode
        result.turn_buffs = self.turn_buffs.copy()
        result.castle_rights = self.castle_rights.copy()
        result.ep = self.ep
        return result

    def actions(self, all_promotions=False):
        for r, row in enumerate(self.board):
            for c, man in enumerate(row):
                if not man or man[0] != self.turn:
                    continue
                for end in self.get_moves(r, c):
                    if self.is_promotion((r, c), end):
                        for kind in ('QRBN' if all_promotions else 'Q'):
                            yield (r, c), end, kind
                    else:
                        yield (r, c), end, None

    def is_promotion(self, start, end):
        r, c = start
        y, x = end
        return (self.board[r][c] == self.turn + 'P'
                and y == (0 if self.turn == 'w' else 7)
                and not (self.board[y][x] or '').endswith('K')
                and not self.turn_buffs.get(end, {}).get('invulnerable'))

    def apply(self, start, end, promotion=None):
        """Применяет уже проверенный ход. Возвращает запись и цвет победителя."""
        r, c = start
        y, x = end
        man, target = self.board[r][c], self.board[y][x]
        color = self.turn
        ep_capture = man[1] == 'P' and end == self.ep and abs(x - c) == 1 and target is None
        self.ep = None
        self.turn = other(color)
        if target and self.turn_buffs.get(end, {}).get('invulnerable'):
            return square(start) + '×' + square(end) + ' (защита)', None

        self.castle_rights.discard(start)
        self.castle_rights.discard(end)
        if man[1] == 'K':
            self.castle_rights.difference_update({(r, 0), (r, 7)})
        self.board[r][c] = None
        self.board[y][x] = man
        capture = bool(target or ep_capture)
        note = ('' if man[1] == 'P' else man[1]) + square(start) + ('×' if capture else '–') + square(end)
        if man[1] == 'K' and abs(x - c) == 2:
            corner, dest = (7, 5) if x > c else (0, 3)
            self.board[r][corner] = None
            self.board[r][dest] = color + 'R'
            note = 'O-O' if x > c else 'O-O-O'
        elif ep_capture:
            self.board[r][x] = None
            note += ' e.p.'
        elif (man[1] == 'P' and c == x and r == (6 if color == 'w' else 1)
              and y == (4 if color == 'w' else 3) and not target):
            self.ep = ((r + y) // 2, c)
        if target and target[1] == 'K':
            return note, other(target[0])
        if promotion:
            self.board[y][x] = color + promotion
            note += '=' + promotion
        return note, None


def other(color):
    return 'b' if color == 'w' else 'w'


def square(pos):
    return 'abcdefgh'[pos[1]] + str(8 - pos[0])

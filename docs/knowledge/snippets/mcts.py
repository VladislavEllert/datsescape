import math, random, time

class Node:
    __slots__ = ("parent", "move", "children", "untried", "n", "w", "player")
    def __init__(self, parent, move, untried, player):
        self.parent, self.move, self.untried, self.player = parent, move, untried, player
        self.children, self.n, self.w = [], 0, 0.0

def mcts(root_state, game, time_budget_s=0.1, c=1.4, rng=random.Random(0)):
    """game: moves(s), play(s,m)->s2, to_move(s), terminal(s), reward(s, player)->[0..1], rollout(s,rng)->s_end.
    Возвращает лучший ход корня по числу посещений."""
    root = Node(None, None, list(game.moves(root_state)), game.to_move(root_state))
    end = time.perf_counter() + time_budget_s
    while time.perf_counter() < end:
        node, s = root, root_state
        while not node.untried and node.children:                       # selection (UCT)
            node = max(node.children, key=lambda ch: ch.w / ch.n + c * math.sqrt(math.log(node.n) / ch.n))
            s = game.play(s, node.move)
        if node.untried:                                                 # expansion
            m = node.untried.pop(rng.randrange(len(node.untried)))
            s2 = game.play(s, m)
            ch = Node(node, m, [] if game.terminal(s2) else list(game.moves(s2)), game.to_move(s2))
            node.children.append(ch); node, s = ch, s2
        s_end = game.rollout(s, rng)                                     # simulation (лучше эвристическая, не случайная)
        while node:                                                      # backprop: награда с точки зрения того, кто СДЕЛАЛ ход в node
            node.n += 1
            if node.parent: node.w += game.reward(s_end, node.parent.player)
            node = node.parent
    return max(root.children, key=lambda ch: ch.n).move

class Nim:  # тест: 1 куча, берём 1..3, взявший последний выигрывает
    moves = staticmethod(lambda s: [k for k in (1, 2, 3) if k <= s[0]])
    play = staticmethod(lambda s, m: (s[0] - m, 1 - s[1]))
    to_move = staticmethod(lambda s: s[1])
    terminal = staticmethod(lambda s: s[0] == 0)
    reward = staticmethod(lambda s, p: 1.0 if (1 - s[1]) == p else 0.0)  # выиграл тот, кто ходил последним
    @staticmethod
    def rollout(s, rng):
        while s[0] > 0: s = Nim.play(s, rng.choice(Nim.moves(s)))
        return s

if __name__ == "__main__":
    for n in (5, 6, 7, 9, 10):
        print(n, mcts((n, 0), Nim, 0.2), "expected", n % 4)

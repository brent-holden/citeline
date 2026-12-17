import re

def norm_words(text):
    return [w for w in (re.sub(r"[^a-z0-9]", "", t.lower()) for t in text.split()) if w]

def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]

def fuzzy(s, t):
    if s == t: return True
    if len(s) <= 2 or len(t) <= 2: return False
    if s.startswith(t) or t.startswith(s): return True
    common = 0
    for a, b in zip(s, t):
        if a != b: break
        common += 1
    if common >= 0.6 * max(len(s), len(t)): return True
    n = max(len(s), len(t))
    limit = 1 if n <= 4 else 2 if n <= 8 else n // 3
    return lev(s, t) <= limit

class Matcher:
    SKIP = 5
    def __init__(self, script):
        self.words = norm_words(script)
        self.committed = 0          # script words confirmed spoken
        self.anchor = 0             # script index where the current utterance began
        self.spoken_from = 0        # transcript words before this were consumed by a jump

    def new_utterance(self):
        self.anchor = self.committed
        self.spoken_from = 0

    REACQUIRE_RUN, REACQUIRE_AHEAD = 3, 60

    def _reacquire(self, spoken, matched_upto):
        """Speaker skipped ahead: find the last few spoken words as a run further on."""
        run = self.REACQUIRE_RUN
        tail = spoken[-run:]
        if len(spoken) - matched_upto < run or sum(len(w) for w in tail) < 8:
            return
        script = self.words
        for start in range(self.committed, min(len(script) - run, self.committed + self.REACQUIRE_AHEAD) + 1):
            if all(fuzzy(tail[k], script[start + k]) for k in range(run)):
                self.committed = self.anchor = start + run
                self.spoken_from += len(spoken)
                return

    def feed(self, transcript):
        spoken, script = norm_words(transcript)[self.spoken_from:], self.words
        si, sp, last, last_sp = self.anchor, 0, self.anchor, 0
        def ok(a, b):  # pair confirmation for skips
            return a >= len(spoken) or b >= len(script) or fuzzy(spoken[a], script[b])
        while sp < len(spoken) and si < len(script):
            if fuzzy(spoken[sp], script[si]):
                sp += 1; si += 1; last = si; last_sp = sp; continue
            for k in range(1, self.SKIP + 1):
                if sp + k < len(spoken) and fuzzy(spoken[sp + k], script[si]) and ok(sp + k + 1, si + 1):
                    sp += k; break
                if si + k < len(script) and fuzzy(spoken[sp], script[si + k]) and ok(sp + 1, si + k + 1):
                    si += k; break
            else:
                sp += 1
        if last > self.committed:   # forward only
            self.committed = last
        self._reacquire(spoken, last_sp)
        return self.committed

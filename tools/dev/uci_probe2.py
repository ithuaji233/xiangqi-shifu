import subprocess, sys, time, threading, queue, os, re

EXE = r"d:\pj\xq\xiangqi-shifu\bin\pikafish.exe"
NNUE = r"d:\pj\xq\xiangqi-shifu\bin\pikafish.nnue"


class Eng:
    def __init__(self):
        self.p = subprocess.Popen([EXE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace", bufsize=1, cwd=os.path.dirname(EXE),
                                  creationflags=0x08000000)
        self.q = queue.Queue()
        self.raw = []
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        for l in self.p.stdout:
            l = l.rstrip("\r\n")
            self.raw.append(l)
            self.q.put(l)

    def send(self, cmd):
        self.p.stdin.write(cmd + "\n")
        self.p.stdin.flush()

    def wait(self, prefix, timeout=20.0):
        lines = []
        t = time.time()
        while time.time() - t < timeout:
            try:
                l = self.q.get(timeout=0.05)
            except queue.Empty:
                if self.p.poll() is not None:
                    lines.append("<<PROCESS EXITED code=%s>>" % self.p.returncode)
                    break
                continue
            lines.append(l)
            if l.startswith(prefix):
                break
        return lines

    def drain(self, sec=0.3):
        lines = []
        t = time.time()
        while time.time() - t < sec:
            try:
                lines.append(self.q.get(timeout=0.03))
            except queue.Empty:
                if self.p.poll() is not None:
                    break
        return lines

    def handshake(self, threads=1, hash_mb=256, multipv=1):
        self.send("uci")
        l = self.wait("uciok")
        self.opts = [x for x in l if x.startswith("option name")]
        self.id = [x for x in l if x.startswith("id name")]
        for c in [f"setoption name EvalFile value {NNUE}", f"setoption name Threads value {threads}",
                  f"setoption name Hash value {hash_mb}", f"setoption name MultiPV value {multipv}",
                  "setoption name UCI_ShowWDL value true"]:
            self.send(c)
        self.send("isready")
        self.wait("readyok")


print("=========== 1. eval / d / in-check ===========")
e = Eng()
e.handshake()
e.send("position fen rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C2C4/9/RNBAKABNR b - - 0 1")
e.send("eval")
ev = e.drain(0.5)
print("EVAL black-to-move tail:")
print("\n".join([x for x in ev if "evaluation" in x or "bucket" in x][-8:]))
e.send("d")
dl = e.drain(0.4)
print("D keys:", [x for x in dl if re.search(r"(Fen|Key|Checkers):", x)])

# in-check position: black king e9 in check by red cannon on e-file? construct: red rook e0? Let's use red cannon at e7 with screen? simpler: black to move in check
# position: black king e9, red rook e8? rook at e8 attacks e9 directly -> black to move in check.
fen_check = "4k4/9/9/9/9/9/9/9/4R4/3K5 b - - 0 1"
e.send(f"position fen {fen_check}")
e.send("eval")
ev = e.drain(0.5)
print("EVAL in-check lines:", [x for x in ev if "evaluation" in x or "check" in x.lower()][:6])

print("=========== 2. MultiPV movetime reuse lines ===========")
e.send("setoption name MultiPV value 3")
e.send("position fen r1bakabnr/9/1cn4c1/p1p1p1p1p/9/9/P1P1P1P1P/2C1C4/9/RNBAKABNR b - - 0 1")
e.send("go movetime 1500")
lines = e.wait("bestmove", timeout=10)
mins = [x for x in lines if x.startswith("info depth") and " multipv " in x]
print("total info lines", len(mins))
for x in mins[:12]:
    print("  ", x[:150])
print("  ...")
for x in mins[-4:]:
    print("  ", x[:150])
cm = [x for x in lines if "currmove" in x]
print("currmove lines:", len(cm), cm[:3])

print("=========== 3. WDL black perspective ===========")
# same position, other side to move (red to move) compare wdl/cp sign
e.send("position fen rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C2C4/9/RNBAKABNR w - - 0 1")
e.send("go depth 6")
print("\n".join(e.wait("bestmove", timeout=20)[-2:]))
e.send("position fen rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C2C4/9/RNBAKABNR b - - 0 1")
e.send("go depth 6")
print("\n".join(e.wait("bestmove", timeout=20)[-2:]))

print("=========== 4. go mate timeout ===========")
e.send("position fen rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C2C4/9/RNBAKABNR b - - 0 1")
t = time.time()
e.send("go mate 5 movetime 1200")
ml = e.wait("bestmove", timeout=6)
print("go mate elapsed", round(time.time() - t, 2), "s ->", ml[-1][:120] if ml else None)

print("=========== 5. illegal FEN behavior ===========")
e2 = Eng()
e2.handshake()
e2.send("position fen 4k4/9/9/9/9/9/9/9/9/4K4 w - - 0 1")  # kings facing
l = e2.drain(0.6)
print("facing kings:", [x for x in l if "CRITICAL" in x or "Reason" in x or "exited" in x], "alive:", e2.p.poll())
if e2.p.poll() is None:
    e2.send("position fen startpos")
    e2.send("d")
    print("still alive:", [x for x in e2.drain(0.4) if "Fen" in x or "Checkers" in x])
print("=========== 6. eval in-check (extra) ===========")
e3 = Eng()
e3.handshake()
# black to move, black king e9 attacked by red cannon e8? cannon needs screen. Use red rook e1 attacking e9 through empty file
e3.send("position fen 4k4/9/9/9/9/9/9/9/4R4/4K4 b - - 0 1")
e3.send("eval")
ev = e3.drain(0.5)
print("in-check eval lines:", [x for x in ev if "valuation" in x or "in check" in x or "check" in x.lower()][:8])
e3.send("d")
print("in-check d:", [x for x in e3.drain(0.4) if "Checkers" in x or "Fen" in x])

import subprocess, sys, time, threading, queue, os
EXE = r"d:\pj\xq\xiangqi-shifu\bin\pikafish.exe"
NNUE = r"d:\pj\xq\xiangqi-shifu\bin\pikafish.nnue"
p = subprocess.Popen([EXE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, cwd=os.path.dirname(EXE))
q = queue.Queue()
threading.Thread(target=lambda: [q.put(l.rstrip()) for l in p.stdout], daemon=True).start()
def send(cmd, wait_for=None, timeout=15):
    p.stdin.write(cmd+"\n"); p.stdin.flush()
    lines=[]
    t=time.time()
    if wait_for:
        while time.time()-t < timeout:
            try: l=q.get(timeout=0.1)
            except queue.Empty: continue
            lines.append(l)
            if l.startswith(wait_for): break
    return lines
def drain(sec=0.3):
    lines=[]; t=time.time()
    while time.time()-t < sec:
        try: lines.append(q.get(timeout=0.05))
        except queue.Empty: pass
    return lines
print("\n".join(send("uci","uciok")))
print("isready:", send("isready","readyok"))
print("\n".join(send("setoption name Threads value 1")))
print("\n".join(send("setoption name Hash value 256")))
print("\n".join(send("setoption name MultiPV value 3")))
print("\n".join(send("setoption name UCI_ShowWDL value true")))
print("isready:", send("isready","readyok"))
send("position startpos")
send("eval")
eval_lines = drain(0.4)
print("=== EVAL startpos ==="); print("\n".join(eval_lines[:25])); print("... tail:", "\n".join(eval_lines[-6:]))
send("d"); d_lines = drain(0.3)
print("=== D ==="); print("\n".join(d_lines[:10]))
send("go depth 12")
res = send("go depth 12", "bestmove", timeout=30)
print("=== GO depth 12 lines:", len(res)); print("\n".join(res[:6])); print("..."); print("\n".join(res[-4:]))

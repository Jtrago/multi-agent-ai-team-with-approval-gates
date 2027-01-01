"""Record a real approval-gates CLI session into an asciicast v2 file.

Runs the actual CLI in a pseudo-terminal, types the commands and the y/n
answers with human-ish pauses, and timestamps the real output.
"""
import json, os, pty, select, sys, time, tempfile, shutil

OUT = sys.argv[1]
COLS, ROWS = 104, 32
events = []
t0 = time.monotonic()

def emit(data):
    events.append([round(time.monotonic() - t0, 3), "o", data])

def pause(s):
    time.sleep(s)

def type_text(text, delay=0.045):
    for ch in text:
        emit(ch); time.sleep(delay)

def run(cmd, answers=(), linger=2.5):
    emit("\x1b[1;32m$\x1b[0m ")
    pause(0.6)
    type_text(cmd)
    pause(0.4)
    emit("\r\n")
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["COLUMNS"] = str(COLS)
        os.execvp("bash", ["bash", "-c", cmd])
    answers = list(answers)
    buf = b""
    while True:
        r, _, _ = select.select([fd], [], [], 0.1)
        if fd in r:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            buf += data
            # release output line by line so it is readable
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                emit(line.decode() + "\n"); time.sleep(0.12)
            if buf.endswith(b"[y/N] "):
                emit(buf.decode()); buf = b""
                pause(3.2)
                ans = answers.pop(0)
                os.write(fd, (ans + "\n").encode())
                # swallow the pty echo, show our own typing
                time.sleep(0.2)
                try:
                    os.read(fd, len(ans) + 2)
                except OSError:
                    pass
                type_text(ans, 0.2); emit("\r\n"); pause(0.8)
    if buf:
        emit(buf.decode())
    os.waitpid(pid, 0)
    pause(linger)

work = tempfile.mkdtemp(prefix="ag-")
os.chdir(work)
pause(0.5)
run("approval-gates tools", linger=5.0)
run('approval-gates run "Publish release notes for v0.1" --project notes --interactive',
    answers=["y", "n"], linger=5.0)
run("approval-gates queue --project notes", linger=6.0)
shutil.rmtree(work)
with open(OUT, "w") as f:
    f.write(json.dumps({"version": 2, "width": COLS, "height": ROWS, "timestamp": int(time.time()),
                        "env": {"TERM": "xterm-256color", "SHELL": "/bin/bash"}}) + "\n")
    for e in events:
        f.write(json.dumps(e) + "\n")
print("duration", events[-1][0], "events", len(events))

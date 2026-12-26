"""Stop the SearXNG started by start.py, and nothing else."""
import os
import signal

HERE = os.path.dirname(os.path.realpath(__file__))
try:
    with open(os.path.join(HERE, "run", "pid"), encoding="ascii") as handle:
        pid = int(handle.read())
    with open(f"/proc/{pid}/cmdline", "rb") as handle:
        command = handle.read().split(b"\0")
    folder = os.readlink(f"/proc/{pid}/cwd")
except FileNotFoundError:
    raise SystemExit("not running")
# start.py moves to src/; its path in the command may be relative to the folder it was started from
if folder != os.path.join(HERE, "src") or not any(os.path.basename(part) == b"start.py" for part in command):
    raise SystemExit("the recorded process is not this SearXNG; nothing stopped")
os.kill(pid, signal.SIGINT)
print("stopped")

"""Opt-in, isolated functional check for a single-file Python health API on Linux."""
import argparse
import os
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path


# Only the trusted supervisor reports a test result to the host. Child I/O is discarded.
PROBE = r"""
import http.client
import json
import math
import os
import resource
import runpy
import socket
import subprocess
import sys
import time

if (os.getuid() == 0 or os.path.exists('/home') or os.path.exists('/proc')
        or [name for _, name in socket.if_nameindex()] != ['lo']):
    sys.exit(30)
if len(sys.argv) > 1:
    for key, limit in [
        (resource.RLIMIT_AS, 192 * 1024**2), (resource.RLIMIT_CPU, 2),
        (resource.RLIMIT_NPROC, 1), (resource.RLIMIT_NOFILE, 32),
        (resource.RLIMIT_FSIZE, 1024**2), (resource.RLIMIT_CORE, 0)
    ]:
        resource.setrlimit(key, (limit, limit))
    sys.argv = ['/app/backend.py']
    runpy.run_path(sys.argv[0], run_name='__main__')
    sys.exit(0)

child = subprocess.Popen([sys.executable, '-I', '-B', '-S', __file__, 'serve'],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for attempt in range(35):
        if child.poll() is not None:
            sys.exit(31)
        conn = http.client.HTTPConnection('127.0.0.1', 5055, timeout=0.4)
        try:
            conn.request('GET', '/api/health')
            res = conn.getresponse()
            if res.status != 200 or res.headers.get_content_type() != 'application/json':
                sys.exit(32)
            item = json.loads(res.read(16385))
            if not isinstance(item, dict) or str(item.get('status', '')).lower() not in ('ok','healthy','up'):
                sys.exit(33)
            n = item.get('free_ram_gb')
            if type(n) not in (int,float) or not math.isfinite(n) or n < 0:
                sys.exit(33)
            sys.exit(0)
        except ConnectionRefusedError:
            time.sleep(0.06)
        except (ValueError, OSError, http.client.HTTPException, OverflowError):
            sys.exit(33)
        finally:
            conn.close()
    sys.exit(34)
finally:
    if child.poll() is None:
        child.kill()
    child.wait()
"""


def check(path):
    if (sys.platform != "linux" or os.getuid() == 0
            or not Path("/usr/bin/bwrap").is_file()):
        return "isolation_unavailable"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
        return "invalid_artifact"
    exe = Path("/usr/bin/python3").resolve()
    stdlib = Path("/usr/lib") / exe.name
    multiarch = sysconfig.get_config_var("MULTIARCH")
    if not multiarch or not stdlib.is_dir():
        return "isolation_unavailable"
    libraries = Path("/usr/lib") / multiarch
    args = ["/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--disable-userns",
            "--new-session", "--die-with-parent", "--clearenv", "--cap-drop", "ALL",
            "--ro-bind", exe, exe, "--ro-bind", stdlib, stdlib,
            "--ro-bind", libraries, libraries, "--symlink", "usr/lib", "/lib",
            "--dev", "/dev", "--size", "8388608", "--tmpfs", "/tmp", "--chdir", "/tmp"]
    if Path("/usr/lib64").is_dir():
        args += ["--ro-bind", "/usr/lib64", "/usr/lib64", "--symlink", "usr/lib64", "/lib64"]
    with tempfile.TemporaryFile() as program, tempfile.TemporaryFile() as supervisor:
        for fd, name, content in ((program, "backend.py", path.read_bytes()),
                                  (supervisor, "probe.py", PROBE.encode())):
            fd.write(content)
            fd.seek(0)
            args += ["--ro-bind-data", str(fd.fileno()), "/app/" + name]
        args += ["--remount-ro", "/", exe, "-I", "-B", "-S", "/app/probe.py"]
        try:
            proc = subprocess.run(args, timeout=6, env={}, pass_fds=(program.fileno(), supervisor.fileno()),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return "timeout"
        except OSError:
            return "isolation_unavailable"
    return {0: "passed", 31: "server_exited", 32: "http_error",
            33: "invalid_response", 34: "timeout"}.get(proc.returncode, "isolation_unavailable")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", type=Path)
    result = check(parser.parse_args().backend)
    print("Isolated HTTP check:", result)
    raise SystemExit(0 if result == "passed" else 2)

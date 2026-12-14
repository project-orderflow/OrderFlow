"""One persistent MLcore process per loaded classifier."""

import atexit
import os
import subprocess
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Timer


def executable():
    root = Path(__file__).resolve().parents[2]
    name = "OrderFlow.exe" if os.name == "nt" else "OrderFlow"
    default = root / "cmake-build-release" / name
    return Path(os.environ.get("ORDERFLOW_ML_EXE", default)).resolve()


class NativeSession:
    def __init__(self, weights):
        self.weights = weights
        self.lock = Lock()
        self.process = None
        self.directory = None

    @property
    def ready(self):
        return self.process is not None and self.process.poll() is None

    def _stop(self):
        atexit.unregister(self.close)
        proc, self.process = self.process, None
        if proc is not None:
            with suppress(OSError):
                proc.stdin.close()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdout.close()
        if self.directory is not None:
            self.directory.cleanup()
            self.directory = None

    def close(self):
        with self.lock:
            self._stop()

    def _start(self):
        self._stop()
        exe = executable()
        if not exe.is_file():
            raise FileNotFoundError(f"Build OrderFlow or set ORDERFLOW_ML_EXE: {exe}")
        self.directory = TemporaryDirectory(prefix="orderflow-")
        # Run before TemporaryDirectory finalizers: Windows locks a live process cwd.
        atexit.register(self.close)
        path = Path(self.directory.name)
        (path / "mlcore.txt").write_bytes(self.weights)
        self.process = subprocess.Popen(
            [str(exe), "serve"], cwd=path, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    def exchange(self, payload, rows):
        # The stream has no request IDs. Keep each write and its replies together.
        with self.lock:
            try:
                if not self.ready:
                    self._start()
                proc = self.process
                timer = Timer(10, proc.kill)
                timer.daemon = True
                timer.start()
                try:
                    proc.stdin.write(payload)
                    proc.stdin.flush()
                    result = []
                    for _ in range(rows):
                        line = proc.stdout.readline()
                        if not line:
                            raise RuntimeError("MLcore stopped before completing the batch")
                        result.append(line.split())
                    return result
                finally:
                    timer.cancel()
            except Exception:
                self._stop()
                raise

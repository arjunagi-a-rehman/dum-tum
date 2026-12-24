import math
import os
import signal
import subprocess
import sys
import time

from .text import safe_terminal_text

_PIPE_GRACE = 0.5


def _signal_process(process: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        pass
    except PermissionError:
        try:
            process.send_signal(sig)
        except ProcessLookupError:
            pass


def _process_table() -> dict:
    try:
        listing = subprocess.run(
            ["ps", "-A", "-o", "pid=,ppid=,lstart="],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=2, check=False,
        ).stdout.decode(errors="replace")
    except (OSError, subprocess.SubprocessError):
        return {}
    table = {}
    for line in listing.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[0].isdigit() and fields[1].isdigit():
            table[int(fields[0])] = (int(fields[1]), fields[2])
    return table


def _descendants(table: dict, roots: set) -> dict:
    children = {}
    for pid, (parent, _) in table.items():
        children.setdefault(parent, []).append(pid)
    found = {}
    pending = list(roots)
    while pending:
        for pid in children.get(pending.pop(), ()):
            if pid not in found and pid not in roots:
                found[pid] = table[pid][1]
                pending.append(pid)
    return found


def _signal_pids(pids, sig: int) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass


def _kill_tree(process: subprocess.Popen, tracked: dict) -> None:
    _signal_process(process, signal.SIGKILL)
    if not tracked:
        return
    table = _process_table()
    alive = {pid for pid, started in tracked.items()
             if pid in table and table[pid][1] == started}
    _signal_pids(alive | set(_descendants(table, alive)), signal.SIGKILL)


def _collect_output(process: subprocess.Popen, timeout: float) -> tuple:
    try:
        return process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        return exc.stdout or b"", exc.stderr or b""


def _stop_process(process: subprocess.Popen, sig: int = signal.SIGTERM) -> tuple:
    tracked = _descendants(_process_table(), {process.pid})
    _signal_process(process, sig)
    _signal_pids(tracked, sig)
    try:
        output = process.communicate(timeout=0.5)
        _kill_tree(process, tracked)
        return output
    except subprocess.TimeoutExpired:
        _kill_tree(process, tracked)
        return _collect_output(process, 2)


def _group_alive(process: subprocess.Popen) -> bool:
    try:
        os.killpg(process.pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _stop_leftover_group(process: subprocess.Popen) -> None:
    if not _group_alive(process):
        return
    _signal_process(process, signal.SIGTERM)
    deadline = time.monotonic() + 0.5
    while _group_alive(process):
        if time.monotonic() >= deadline:
            _signal_process(process, signal.SIGKILL)
            return
        time.sleep(0.02)


def _wait_for_provider(process: subprocess.Popen, seconds: float) -> tuple:
    deadline = time.monotonic() + seconds
    exited = None
    while True:
        now = time.monotonic()
        limit = deadline if exited is None else exited + _PIPE_GRACE
        try:
            output = process.communicate(timeout=max(0, min(0.1, limit - now)))
            _stop_leftover_group(process)
            return output
        except subprocess.TimeoutExpired:
            if exited is None and process.poll() is not None:
                exited = time.monotonic()
            elif time.monotonic() >= limit:
                if exited is None:
                    raise
                _stop_leftover_group(process)
                return _collect_output(process, _PIPE_GRACE)


def _cleanup_process(process: subprocess.Popen, *sig: int) -> None:
    try:
        _stop_process(process, *sig)
        return
    except BaseException:
        pass
    try:
        _signal_process(process, signal.SIGKILL)
    except BaseException:
        pass
    try:
        process.kill()
    except (ProcessLookupError, PermissionError):
        pass
    try:
        process.communicate(timeout=2)
    except BaseException:
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def _write_process_output(stdout: bytes, stderr: bytes) -> None:
    if stdout:
        sys.stdout.buffer.write(stdout)
        sys.stdout.buffer.flush()
    if stderr:
        sys.stderr.buffer.write(safe_terminal_text(stderr.decode(errors="replace")).encode())
        sys.stderr.buffer.flush()


class _SupervisorSignal(Exception):
    def __init__(self, signum: int):
        self.signum = signum


def run_with_timeout(seconds: float, command: list) -> int:
    child_stdin = subprocess.DEVNULL if sys.stdin.isatty() else sys.stdin.buffer
    try:
        process = subprocess.Popen(
            command,
            stdin=child_stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except FileNotFoundError:
        sys.stderr.write(f"{command[0]}: command not found\n")
        return 127
    except PermissionError:
        sys.stderr.write(f"{command[0]}: permission denied\n")
        return 126

    handled_signals = tuple(
        sig for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGHUP", None), getattr(signal, "SIGINT", None))
        if sig is not None
    )
    previous_handlers = {sig: signal.getsignal(sig) for sig in handled_signals}

    def forward_signal(signum, _frame):
        for sig in handled_signals:
            signal.signal(sig, signal.SIG_IGN)
        raise _SupervisorSignal(signum)

    try:
        for sig in handled_signals:
            signal.signal(sig, forward_signal)
        try:
            stdout, stderr = _wait_for_provider(process, seconds)
        except subprocess.TimeoutExpired:
            stdout, stderr = _stop_process(process)
            _write_process_output(stdout, stderr)
            return 124
    except _SupervisorSignal as exc:
        _cleanup_process(process, exc.signum)
        return 128 + exc.signum
    except BaseException:
        _cleanup_process(process)
        raise
    finally:
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)

    _write_process_output(stdout, stderr)
    return process.returncode if process.returncode >= 0 else 128 - process.returncode


def cmd_timeout(args: list) -> int:
    if len(args) < 2:
        sys.stderr.write("usage: fixit-ai.py timeout SECS CMD [ARG ...]\n")
        return 2
    try:
        seconds = float(args[0])
    except ValueError:
        sys.stderr.write(f"invalid timeout: {args[0]}\n")
        return 2
    if not math.isfinite(seconds) or seconds < 0:
        sys.stderr.write(f"invalid timeout: {args[0]}\n")
        return 2
    return run_with_timeout(seconds, args[1:])

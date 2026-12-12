import math
import os
import signal
import subprocess
import sys

from .text import safe_terminal_text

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


def _stop_process(process: subprocess.Popen) -> tuple:
    _signal_process(process, signal.SIGTERM)
    try:
        output = process.communicate(timeout=0.5)
        _signal_process(process, signal.SIGKILL)
        return output
    except subprocess.TimeoutExpired:
        _signal_process(process, signal.SIGKILL)
        try:
            return process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            return process.communicate(timeout=2)


def _cleanup_process(process: subprocess.Popen) -> None:
    try:
        _stop_process(process)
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
        _signal_process(process, signum)
        raise _SupervisorSignal(signum)

    try:
        for sig in handled_signals:
            signal.signal(sig, forward_signal)
        try:
            stdout, stderr = process.communicate(timeout=seconds)
        except subprocess.TimeoutExpired:
            stdout, stderr = _stop_process(process)
            _write_process_output(stdout, stderr)
            return 124
    except _SupervisorSignal as exc:
        _cleanup_process(process)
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

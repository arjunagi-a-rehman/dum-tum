import math
import os
import signal
import subprocess
import sys
import time
from typing import Optional

from .payloads import fallback_notice, model_unavailable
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


def option_value(command: list, option: str) -> Optional[str]:
    index = command.index(option) + 1 if option in command else len(command)
    return command[index] if index < len(command) else None


def without_option(command: list, option: str) -> list:
    if option not in command:
        return command
    index = command.index(option)
    return command[:index] + command[index + 2:]


def _run_captured(seconds: float, command: list, data: Optional[bytes] = None) -> tuple:
    if data is not None:
        child_stdin = subprocess.PIPE
    else:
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
        return 127, b"", f"{command[0]}: command not found\n".encode()
    except PermissionError:
        return 126, b"", f"{command[0]}: permission denied\n".encode()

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
            stdout, stderr = process.communicate(data, timeout=seconds)
        except subprocess.TimeoutExpired:
            stdout, stderr = _stop_process(process)
            return 124, stdout, stderr
    except _SupervisorSignal as exc:
        _cleanup_process(process)
        return 128 + exc.signum, b"", b""
    except BaseException:
        _cleanup_process(process)
        raise
    finally:
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)

    return process.returncode if process.returncode >= 0 else 128 - process.returncode, stdout, stderr


def run_with_timeout(seconds: float, command: list) -> int:
    status, stdout, stderr = _run_captured(seconds, command)
    _write_process_output(stdout, stderr)
    return status


def run_with_model_fallback(provider: str, seconds: float, command: list) -> int:
    deadline = time.monotonic() + seconds
    data = b"" if sys.stdin.isatty() else sys.stdin.buffer.read()
    status, stdout, stderr = _run_captured(seconds, command, data)
    model = option_value(command, "--model")
    if (model is not None and status < 124
            and model_unavailable(stdout.decode(errors="replace"), provider)):
        remaining = max(0, deadline - time.monotonic())
        status, stdout, stderr = _run_captured(remaining, without_option(command, "--model"), data)
        if status < 128 and not model_unavailable(stdout.decode(errors="replace"), provider):
            stderr = fallback_notice(provider, model).encode() + stderr
    _write_process_output(stdout, stderr)
    return status


def cmd_timeout(args: list, provider: str = "") -> int:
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
    if provider:
        return run_with_model_fallback(provider, seconds, args[1:])
    return run_with_timeout(seconds, args[1:])

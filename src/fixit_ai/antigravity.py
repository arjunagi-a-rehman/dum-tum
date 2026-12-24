import json
import math
import os
import selectors
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
from typing import Optional

from .payloads import PayloadError, _json, _object, antigravity_rejection, effort_notice, fallback_notice, provider_error
from .supervisor import _SupervisorSignal, _cleanup_process, _stop_process, option_value, without_option
from .text import safe_terminal_text

_ENTRY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixit-ai.py")


def _session_seconds(value) -> float:
    try:
        seconds = float(value)
    except (TypeError, ValueError) as exc:
        raise PayloadError(f"invalid timeout: {value}") from exc
    if not math.isfinite(seconds) or seconds < 0:
        raise PayloadError(f"invalid timeout: {value}")
    return seconds


def _session_directory(path: str) -> str:
    path = os.path.abspath(path)
    info = os.lstat(path)
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o077
            or not os.path.basename(path).startswith("fixit-agy.")):
        raise PayloadError("invalid Antigravity session directory")
    return path


def _socket_message(connection: socket.socket) -> dict:
    data = bytearray()
    while not data.endswith(b"\n"):
        chunk = connection.recv(65536)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > 16 * 1024 * 1024:
            raise PayloadError("Antigravity session message is too large")
    if not data:
        raise PayloadError("empty Antigravity session message")
    return _object(_json(data.decode("utf-8")), "Antigravity session message")


def _send_socket_message(connection: socket.socket, message: dict) -> None:
    connection.sendall(json.dumps(message).encode("utf-8") + b"\n")


def _session_response(status: int, stdout: str = "", stderr: str = "") -> dict:
    return {"status": status, "stdout": stdout, "stderr": stderr}


def _owner_alive(owner: int) -> bool:
    try:
        os.kill(owner, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _launch_session_worker(session_dir: str, owner: int) -> None:
    subprocess.Popen(
        [
            sys.executable,
            _ENTRY,
            "antigravity-worker",
            session_dir,
            str(owner),
            os.environ.get("FX_AGY_IDLE_TIMEOUT", "300"),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def _connect_session(session_dir: str, owner: int, deadline: float) -> socket.socket:
    socket_path = os.path.join(session_dir, "session.sock")
    launched = False
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Antigravity request timed out")
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(remaining)
        try:
            connection.connect(socket_path)
            return connection
        except (FileNotFoundError, ConnectionRefusedError):
            connection.close()
            if not launched:
                try:
                    os.unlink(socket_path)
                except FileNotFoundError:
                    pass
                _launch_session_worker(session_dir, owner)
                launched = True
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))


def cmd_antigravity_request(args: list) -> int:
    if len(args) < 4:
        sys.stderr.write("usage: fixit-ai.py antigravity-request DIR OWNER SECS CMD [ARG ...]\n")
        return 2
    try:
        session_dir = _session_directory(args[0])
        owner = int(args[1])
        if owner <= 0:
            raise PayloadError("invalid Antigravity session owner")
        seconds = _session_seconds(args[2])
        body = sys.stdin.read()
        deadline = time.monotonic() + seconds
        connection = _connect_session(session_dir, owner, deadline)
        with connection:
            remaining = max(0, deadline - time.monotonic())
            connection.settimeout(remaining)
            _send_socket_message(connection, {
                "body": body,
                "command": args[3:],
                "timeout": remaining,
            })
            connection.settimeout(remaining + 3)
            response = _socket_message(connection)
        status = response.get("status")
        stdout = response.get("stdout")
        stderr = response.get("stderr")
        if not isinstance(status, int) or not isinstance(stdout, str) or not isinstance(stderr, str):
            raise PayloadError("malformed Antigravity session response")
        sys.stdout.write(stdout)
        sys.stdout.flush()
        sys.stderr.write(safe_terminal_text(stderr))
        sys.stderr.flush()
        return status
    except TimeoutError:
        sys.stderr.write("Antigravity request timed out\n")
        return 124
    except KeyboardInterrupt:
        return 130
    except (OSError, PayloadError, ValueError) as exc:
        sys.stderr.write(f"Antigravity session error: {exc}\n")
        return 1


def cmd_antigravity_stop(args: list) -> int:
    if len(args) != 1:
        sys.stderr.write("usage: fixit-ai.py antigravity-stop DIR\n")
        return 2
    try:
        session_dir = _session_directory(args[0])
    except FileNotFoundError:
        return 0
    except (OSError, PayloadError) as exc:
        sys.stderr.write(f"Antigravity session error: {exc}\n")
        return 1
    socket_path = os.path.join(session_dir, "session.sock")
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.settimeout(1)
    try:
        connection.connect(socket_path)
    except (FileNotFoundError, ConnectionRefusedError):
        connection.close()
        shutil.rmtree(session_dir, ignore_errors=True)
        return 0
    except OSError as exc:
        connection.close()
        sys.stderr.write(f"Antigravity session error: {exc}\n")
        return 1
    try:
        with connection:
            _send_socket_message(connection, {"stop": True})
            response = _socket_message(connection)
        if response.get("status") != 0:
            return 1
        deadline = time.monotonic() + 5
        while os.path.exists(session_dir) and time.monotonic() < deadline:
            time.sleep(0.05)
        return 0 if not os.path.exists(session_dir) else 1
    except (OSError, PayloadError) as exc:
        sys.stderr.write(f"Antigravity session error: {exc}\n")
        return 1


def _provider_diagnostics(provider: dict) -> str:
    return bytes(provider["stderr"]).decode("utf-8", errors="replace")


def _stop_provider(provider: dict) -> None:
    process = provider["process"]
    if process is not None:
        _cleanup_process(process)
    provider["process"] = None


def _start_provider(provider: dict, command: list, workdir: str) -> None:
    _stop_provider(provider)
    provider["stdout"] = b""
    provider["stderr"] = bytearray()
    provider["process"] = subprocess.Popen(
        command,
        cwd=workdir,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )


def _provider_failure(provider: dict, status: int, stdout: str = "") -> dict:
    process = provider["process"]
    if process is not None:
        _, stderr = _stop_process(process)
        provider["stderr"].extend(stderr)
    provider["process"] = None
    return _session_response(status, stdout, _provider_diagnostics(provider))


def _antigravity_turn(provider: dict, body: str, timeout: float, workdir: str, owner: int,
                      client: Optional[socket.socket] = None) -> dict:
    command = provider["command"]
    if provider["process"] is None or provider["process"].poll() is not None:
        try:
            _start_provider(provider, command, workdir)
        except FileNotFoundError:
            return _session_response(127, "", f"{command[0]}: command not found\n")
        except PermissionError:
            return _session_response(126, "", f"{command[0]}: permission denied\n")
        except OSError as exc:
            return _session_response(1, "", f"{command[0]}: {exc}\n")
    provider["stderr"] = bytearray()
    process = provider["process"]
    body = body.strip()
    try:
        request = _object(_json(body), "Antigravity request")
        if request.get("event") != "user":
            raise PayloadError("Antigravity request is not a user event")
    except PayloadError as exc:
        return _session_response(2, "", f"Antigravity request error: {exc}\n")

    payload = memoryview(body.encode("utf-8") + b"\n")
    deadline = time.monotonic() + timeout
    events = []
    stdin_failed = False
    selector = selectors.DefaultSelector()
    os.set_blocking(process.stdin.fileno(), False)
    selector.register(process.stdin, selectors.EVENT_WRITE, "stdin")
    selector.register(process.stdout, selectors.EVENT_READ, "stdout")
    selector.register(process.stderr, selectors.EVENT_READ, "stderr")
    if client is not None:
        selector.register(client, selectors.EVENT_READ, "client")
    try:
        while True:
            if (not any(key.data in ("stdout", "stderr") for key in selector.get_map().values())
                    and process.poll() is not None):
                break
            if not _owner_alive(owner):
                raise _SupervisorSignal(signal.SIGTERM)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return _provider_failure(provider, (process.poll() or 1) if stdin_failed else 124)
            for key, _ in selector.select(min(1, remaining)):
                if key.data == "client":
                    try:
                        disconnected = not client.recv(1, socket.MSG_PEEK)
                    except (BlockingIOError, socket.timeout):
                        disconnected = False
                    except OSError:
                        disconnected = True
                    if disconnected:
                        return _provider_failure(provider, 130)
                    continue
                if key.data == "stdin":
                    try:
                        written = os.write(key.fileobj.fileno(), payload)
                    except BlockingIOError:
                        continue
                    except OSError:
                        stdin_failed = True
                        deadline = min(deadline, time.monotonic() + 2)
                        selector.unregister(key.fileobj)
                        continue
                    payload = payload[written:]
                    if not payload:
                        selector.unregister(key.fileobj)
                    continue
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                if key.data == "stderr":
                    provider["stderr"].extend(chunk)
                    if len(provider["stderr"]) > 65536:
                        del provider["stderr"][:-65536]
                    continue
                provider["stdout"] += chunk
                while b"\n" in provider["stdout"]:
                    line, provider["stdout"] = provider["stdout"].split(b"\n", 1)
                    events.append(line.decode("utf-8", errors="replace"))
                    try:
                        event = _object(_json(line.decode("utf-8")), "Antigravity event")
                    except (PayloadError, UnicodeDecodeError):
                        return _provider_failure(provider, 1, "")
                    if event.get("event") == "result":
                        if stdin_failed and provider_error(events[-1], "antigravity") is None:
                            return _provider_failure(provider, process.poll() or 1)
                        return _session_response(
                            0,
                            "\n".join(events) + "\n",
                            _provider_diagnostics(provider),
                        )
        status = process.wait() or (1 if stdin_failed else 0)
        output = "\n".join(events)
        if provider["stdout"]:
            output += provider["stdout"].decode("utf-8", errors="replace")
        if output:
            output += "\n"
        return _provider_failure(provider, status, output if status == 0 else "")
    finally:
        selector.close()


def _usable_command(provider: dict, command: list) -> list:
    model = option_value(command, "--model")
    if model is not None and model in provider["rejected"]:
        command = without_option(command, "--model")
        model = None
    if model in provider["effortless"]:
        command = without_option(command, "--effort")
    return command


def _recovery_notices(provider: dict, command: list, response: dict) -> list:
    if antigravity_rejection(response["stdout"]) == "model":
        return []
    notices = []
    model = option_value(command, "--model")
    if model is not None and model in provider["rejected"]:
        notices.append(fallback_notice("antigravity", model))
    effort = option_value(command, "--effort")
    if effort is not None and "--effort" not in provider["command"]:
        usable_model = option_value(provider["command"], "--model")
        notices.append(effort_notice("antigravity", usable_model, effort))
    return notices


def _antigravity_response(provider: dict, command: list, body: str, timeout: float, workdir: str,
                          owner: int, client: Optional[socket.socket] = None) -> dict:
    deadline = time.monotonic() + timeout
    remaining = timeout
    response = None
    for _ in range(3):
        usable = _usable_command(provider, command)
        if provider["command"] is not None and usable != provider["command"]:
            _stop_provider(provider)
            remaining = deadline - time.monotonic()
        provider["command"] = usable
        if response is not None and remaining <= 0:
            return _session_response(124)
        response = _antigravity_turn(provider, body, max(0, remaining), workdir, owner, client)
        rejection = antigravity_rejection(response["stdout"])
        model = option_value(usable, "--model")
        if rejection is not None:
            response["stderr"] = ""
        if rejection == "model" and model is not None:
            provider["rejected"].add(model)
        elif rejection == "effort" and "--effort" in usable:
            provider["effortless"].add(model)
        else:
            break
    return response


def _antigravity_worker(session_dir: str, owner: int, idle_timeout: float) -> int:
    session_dir = _session_directory(session_dir)
    socket_path = os.path.join(session_dir, "session.sock")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(socket_path)
        os.chmod(socket_path, 0o600)
        server.listen(8)
    except OSError:
        server.close()
        return 1
    workdir = os.path.join(session_dir, "work")
    os.makedirs(workdir, mode=0o700, exist_ok=True)
    provider = {
        "process": None, "command": None, "stdout": b"", "stderr": bytearray(),
        "rejected": set(), "effortless": set(),
    }
    shown = set()
    handled_signals = tuple(
        sig for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
        if sig is not None
    )
    previous_handlers = {sig: signal.getsignal(sig) for sig in handled_signals}

    def stop_worker(signum, _frame):
        raise _SupervisorSignal(signum)

    status = 0
    last_request = time.monotonic()
    try:
        for sig in handled_signals:
            signal.signal(sig, stop_worker)
        while True:
            idle_remaining = idle_timeout - (time.monotonic() - last_request)
            if idle_remaining <= 0 or not _owner_alive(owner):
                break
            server.settimeout(min(1, idle_remaining))
            try:
                connection, _ = server.accept()
            except socket.timeout:
                continue
            notices = []
            with connection:
                connection.settimeout(5)
                try:
                    request = _socket_message(connection)
                    if request.get("stop") is True:
                        try:
                            _send_socket_message(connection, _session_response(0))
                        except OSError:
                            pass
                        break
                    body = request.get("body")
                    command = request.get("command")
                    timeout = _session_seconds(request.get("timeout"))
                    if not isinstance(body, str) or not isinstance(command, list) or not command:
                        raise PayloadError("malformed Antigravity worker request")
                    if not all(isinstance(part, str) for part in command):
                        raise PayloadError("malformed Antigravity worker command")
                    response = _antigravity_response(
                        provider, command, body, timeout, workdir, owner, connection)
                    notices = [notice for notice in _recovery_notices(provider, command, response)
                               if notice not in shown]
                    response["stderr"] = "".join(notices) + response["stderr"]
                except _SupervisorSignal:
                    raise
                except (OSError, PayloadError, ValueError) as exc:
                    response = _session_response(2, "", f"Antigravity worker error: {exc}\n")
                try:
                    _send_socket_message(connection, response)
                    if response["status"] != 130:
                        shown.update(notices)
                except OSError:
                    pass
            last_request = time.monotonic()
    except _SupervisorSignal as exc:
        status = 128 + exc.signum
    finally:
        server.close()
        _stop_provider(provider)
        try:
            os.unlink(socket_path)
        except FileNotFoundError:
            pass
        shutil.rmtree(session_dir, ignore_errors=True)
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
    return status


def cmd_antigravity_worker(args: list) -> int:
    if len(args) != 3:
        return 2
    try:
        return _antigravity_worker(args[0], int(args[1]), _session_seconds(args[2]))
    except (OSError, PayloadError, ValueError):
        return 1

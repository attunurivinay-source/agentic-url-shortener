import importlib.util
import sys
from pathlib import Path


SERVER_PATH = Path(__file__).resolve().parent.parent / "mcp-server" / "server.py"
SERVER_SPEC = importlib.util.spec_from_file_location("shortener_mcp_server", SERVER_PATH)
SERVER_MODULE = importlib.util.module_from_spec(SERVER_SPEC)
sys.modules[SERVER_SPEC.name] = SERVER_MODULE
SERVER_SPEC.loader.exec_module(SERVER_MODULE)


def test_windows_maven_batch_file_runs_through_shell():
    command, use_shell = SERVER_MODULE._maven_test_invocation(
        r"C:\Program Files\Maven\bin\mvn.cmd", windows=True)

    assert command == '"C:\\Program Files\\Maven\\bin\\mvn.cmd" -q test'
    assert use_shell


def test_native_maven_executable_runs_without_shell():
    command, use_shell = SERVER_MODULE._maven_test_invocation(
        "/usr/bin/mvn", windows=False)

    assert command == ["/usr/bin/mvn", "-q", "test"]
    assert not use_shell

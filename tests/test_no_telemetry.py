"""ADR-20261026-release-telemetry: no telemetry SDK or exporters shipped."""

import importlib.metadata
import importlib.util
import os
import subprocess
import sys


def test_otel_sdk_not_installed() -> None:
    assert importlib.util.find_spec("opentelemetry.sdk") is None


def test_no_otel_exporter_entry_points() -> None:
    bad = [
        ep
        for ep in importlib.metadata.entry_points()
        if ep.group.startswith("opentelemetry_") and "exporter" in ep.group
    ]
    assert bad == []


def test_no_otel_distributions_beyond_api() -> None:
    names = {(d.metadata["Name"] or "").lower() for d in importlib.metadata.distributions()}
    otel = {n for n in names if n.startswith("opentelemetry")}
    assert otel <= {"opentelemetry-api"}


def test_otel_env_does_not_enable_anything() -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HOOT_")}
    env.update(
        {
            "OTEL_TRACES_EXPORTER": "otlp",
            "OTEL_METRICS_EXPORTER": "otlp",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:9",
            "OTEL_SDK_DISABLED": "false",
        }
    )
    code = (
        "import socket\n"
        "def _deny(*a, **k):\n"
        "    raise OSError('network disabled in test')\n"
        "socket.socket.connect = _deny\n"
        "socket.socket.connect_ex = _deny\n"
        "socket.create_connection = _deny\n"
        "import anyio\n"
        "import hoot.server\n"
        "from hoot.config import load_config\n"
        "from hoot.tools.deps import make_deps\n"
        "c = load_config()\n"
        "s = hoot.server.build_server(c, frozenset(), make_deps(c))\n"
        "assert anyio.run(s.list_tools)\n"
        "from opentelemetry import trace\n"
        "p = trace.get_tracer_provider()\n"
        "assert type(p).__name__ in ('ProxyTracerProvider', 'NoOpTracerProvider'), p\n"
        "assert not trace.get_tracer('x').start_span('s').is_recording()\n"
    )
    proc = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

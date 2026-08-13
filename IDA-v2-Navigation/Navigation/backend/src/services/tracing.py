"""OpenTelemetry + Azure Monitor tracing helpers.

Configures the Azure Monitor exporter (configure_azure_monitor) and provides
a safe_attr() helper that truncates oversized span attributes. Running behind
FastAPI (rather than a CLI) is what gives azure-monitor-opentelemetry's
auto-instrumentation an HTTP layer to attach to for EVENT/RES/DURATION
tracing — see README.md §4.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from src.constants import APPINSIGHTS_ATTR_MAX

log = logging.getLogger(__name__)

try:
    from opentelemetry import trace as _otel_trace
    _tracer = _otel_trace.get_tracer("ida.navigation")
except ImportError:
    import contextlib

    class _NoOpSpan:
        def set_attribute(self, *_: Any) -> None:
            pass

        def add_event(self, *_: Any, **__: Any) -> None:
            pass

        def record_exception(self, *_: Any) -> None:
            pass

        def set_status(self, *_: Any) -> None:
            pass

    class _NoOpTracer:
        @contextlib.contextmanager  # type: ignore[misc]
        def start_as_current_span(self, name: str, **__: Any):  # noqa: ANN201
            yield _NoOpSpan()

    _tracer = _NoOpTracer()  # type: ignore[assignment]


def get_tracer() -> Any:
    return _tracer


def setup_tracing() -> tuple[bool, str]:
    """Configure Azure Monitor exporter from APPLICATIONINSIGHTS_CONNECTION_STRING.

    Called from FastAPI's lifespan (not module import time) so auto-instrumentation
    picks up FastAPI/httpx before the app starts serving requests.
    """
    conn_str = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if not conn_str:
        return False, ""
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
        configure_azure_monitor(connection_string=conn_str)
        ikey = conn_str.split(";")[0].replace("InstrumentationKey=", "")[:8]
        return True, f"{ikey}..."
    except ImportError as exc:
        log.warning("azure-monitor-opentelemetry not installed: %s", exc)
        return False, ""
    except Exception as exc:
        log.warning("App Insights setup failed: %s", exc)
        return False, ""


def flush_tracing() -> None:
    try:
        from opentelemetry import trace as _t
        provider = _t.get_tracer_provider()
        if hasattr(provider, "force_flush"):
            provider.force_flush(timeout_millis=8000)
        if hasattr(provider, "shutdown"):
            provider.shutdown()
    except Exception as exc:
        log.debug("Tracing flush warning: %s", exc)


def safe_attr(span: Any, key: str, value: str) -> None:
    """Set a span attribute safely, splitting large values into diagnostic.* fallback."""
    if not value:
        return
    if len(value) <= APPINSIGHTS_ATTR_MAX:
        span.set_attribute(key, value)
    else:
        span.set_attribute(f"diagnostic.{key}.size",   len(value))
        span.set_attribute(f"diagnostic.{key}.head",   value[:APPINSIGHTS_ATTR_MAX])
        span.set_attribute(f"diagnostic.{key}.tail",   value[-512:])
        span.set_attribute(f"diagnostic.{key}.chunked", "true")

"""Keep aggregate metrics and a bounded trace buffer. Never record prompts or keys."""

from collections import deque
from time import perf_counter

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest


class Monitor:
    def __init__(self):
        self.registry = CollectorRegistry()
        self.recent = deque(maxlen=30)
        self.tracer = TracerProvider()
        self.buffer = InMemorySpanExporter()
        self.tracer.add_span_processor(SimpleSpanProcessor(self.buffer))
        self.tracer = self.tracer.get_tracer("btech.gateway")

        def metric(kind, name, desc):
            return kind(
                "lab_" + name, desc, ["provider", "status"], registry=self.registry
            )

        self.requests = metric(Counter, "requests", "Completed gateway requests")
        self.cost = metric(Counter, "cost_usd", "Configured estimated spend in USD")
        self.tokens = metric(Counter, "tokens", "Estimated billed tokens")
        self.times = metric(Histogram, "latency_seconds", "End to end request latency")
        self.fallback = Counter(
            "lab_failovers", "Successful fallback attempts", registry=self.registry
        )

    def begin(self):
        return perf_counter(), self.tracer.start_span("chat.completions")

    def end(self, start, team, provider, status, n=0, price=0, fallback=False):
        t, span = start
        elapsed = perf_counter() - t
        self.requests.labels(provider, status).inc()
        self.times.labels(provider, status).observe(elapsed)
        self.tokens.labels(provider, status).inc(n)
        self.cost.labels(provider, status).inc(n * price / 1e6)
        if fallback:
            self.fallback.inc()
        item = dict(
            trace=f"{span.get_span_context().trace_id:032x}",
            provider=provider,
            team=team,
            status=status,
            ms=round(elapsed * 1000, 2),
            tokens=n,
            fallback=fallback,
        )
        span.set_attributes(item)
        span.end()
        if len(self.buffer.get_finished_spans()) >= 100:
            self.buffer.clear()
        self.recent.appendleft(item)

    def payload(self):
        return generate_latest(self.registry)

"""Metrics of what canopy does, through OpenTelemetry, off until the operator turns them on (D132).

Every metric canopy records goes through this module, as every span goes through `tracing`:

    metrics.count("canopy.runs", role=Role.WORKER, status=RunStatus.DONE)
    metrics.record("canopy.run.duration", 312.5, unit="s", role=Role.WORKER, status=RunStatus.DONE)
    metrics.gauge("canopy.runs.active", 2, role=Role.WORKER)

A label is one of canopy's closed vocabularies, a `StrEnum` member or a flag, so a label never holds a ticket key, a
path, or text, and a metric's series stay as few as the vocabularies' words (D132). The one other label is `model`,
which only the operator's config names. Each metric is named in `INSTRUMENTS`, with its description and, for a
histogram, its buckets' bounds, so the type checker refuses a name it does not hold; the counts of telemetry's own
exports alone are kept by `exports`, so they outlive an export the endpoint did not take.

Counts and histograms are exported as deltas, what changed since the last export: canopy's processes are many and
short, a detached run's among them, so a collector adds up what each sends. A process sends what is left as it exits.
Until `configure` turns metrics on, a call does nothing and OpenTelemetry is never imported.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from canopy.infra import exports

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from opentelemetry.metrics import Counter, Histogram, Meter, _Gauge
    from opentelemetry.sdk.metrics import MeterProvider

#: Where a process's metrics go: nowhere, appended to `METRICS_FILE_NAME` in the state directory, or sent to the
#: OTLP/HTTP endpoint the operator names.
type Metrics = Literal["off", "file", "otlp"]
#: A metric's label: a word of one of canopy's closed vocabularies, or a flag (D132).
type Label = StrEnum | bool
#: Each counter canopy records, which `count` alone takes.
type CounterName = Literal[
    "canopy.ticks",
    "canopy.runs",
    "canopy.cost",
    "canopy.tokens",
    "canopy.decisions",
    "canopy.notifications",
    "canopy.connector.runs",
]
#: Each histogram canopy records, which `record` alone takes.
type HistogramName = Literal["canopy.tick.duration", "canopy.tick.step.duration", "canopy.run.duration"]
#: Each gauge canopy sets, which `gauge` alone takes.
type GaugeName = Literal[
    "canopy.runs.active",
    "canopy.tick.last",
    "canopy.tickets",
    "canopy.capacity.used",
    "canopy.capacity.limit",
    "canopy.attention.open",
    "canopy.disk.free",
]
#: Each metric canopy records, as `INSTRUMENTS` describes it. A name is one kind of instrument only: the type checker
#: refuses a histogram's name to `count`, so no name is exported as two kinds.
type MetricName = CounterName | HistogramName | GaugeName

#: The file metrics are appended to, as OTLP JSON, a line per export, in the state directory.
METRICS_FILE_NAME: Final = "metrics.jsonl"
#: Where an OTLP/HTTP endpoint takes metrics, under its base URL.
METRICS_PATH: Final = "/v1/metrics"
#: How often a process sends what it has recorded; it sends what is left as it exits, whatever the time.
EXPORT_EVERY_MILLIS: Final = 30_000


@dataclass(frozen=True)
class Instrument:
    """What a collector is told of one metric beyond its name and unit."""

    #: What it measures, sent with every export.
    description: str
    #: A histogram's buckets' upper bounds, in its unit; empty for a counter or a gauge. The SDK's own default is made
    #: for milliseconds, and canopy's times are seconds.
    bounds: Sequence[float] = ()


#: How long a tick takes, in seconds: a quiet one well under a second, one whose overseer works some minutes.
_TICK_SECONDS: Final = (0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600)
#: How long a step of a tick takes, in seconds: most some milliseconds, its overseer's some minutes.
_STEP_SECONDS: Final = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600)
#: How long an agent run takes, in seconds: a short chore some seconds, a worker's longest some hours.
_RUN_SECONDS: Final = (10, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200, 14400, 28800)

#: Every metric canopy records, by name.
INSTRUMENTS: Final[Mapping[MetricName, Instrument]] = {
    "canopy.ticks": Instrument("Ticks that closed, by status, and whether each was a dry run."),
    "canopy.tick.duration": Instrument("How long a tick took, from its start to its close, by status.", _TICK_SECONDS),
    "canopy.tick.step.duration": Instrument("How long each step of a tick took, by step.", _STEP_SECONDS),
    "canopy.decisions": Instrument(
        "Decisions ticks recorded, by kind, outcome (made or refused), decider, and whether the tick was a dry run.",
    ),
    "canopy.notifications": Instrument("Deliveries to notification sinks, by status: delivered or failed."),
    "canopy.connector.runs": Instrument("Runs of the connectors, by the source's kind and how each ended."),
    "canopy.runs": Instrument("Agent runs that ended, by role and status, and a worker's by kind."),
    "canopy.run.duration": Instrument("How long an agent run ran, by role and status.", _RUN_SECONDS),
    "canopy.cost": Instrument("What agent runs cost, as the runtime reported, by role and model."),
    "canopy.tokens": Instrument("The tokens agent runs spent, by role, model, and type."),
    "canopy.runs.active": Instrument("The agent runs at work as a tick closes, by role."),
    "canopy.tick.last": Instrument("When the last tick of each status closed, in Unix seconds."),
    "canopy.tickets": Instrument("The open tickets the loop works, neither done nor stopped, by phase."),
    "canopy.capacity.used": Instrument(
        "The runs at work that fill each role's capacity: a worker's holds every run in a slot.",
    ),
    "canopy.capacity.limit": Instrument("Each role's capacity, the runs at once its config allows."),
    "canopy.attention.open": Instrument("The items on the attention list, waiting on the operator."),
    "canopy.disk.free": Instrument("Bytes free on the state directory's disk, beside loop.min_free_disk_mib."),
}


def count(name: CounterName, value: float = 1, *, unit: str = "1", model: str | None = None, **labels: Label) -> None:
    """Add `value` to the counter `name`, under `labels`, and the model that did the work, if any."""
    meter = _metrics.meter
    if meter is not None:
        _metrics.counter(meter, name, unit).add(value, _labelled(labels, model))


def record(name: HistogramName, value: float, *, unit: str, model: str | None = None, **labels: Label) -> None:
    """Record `value`, in `unit`, in the histogram `name`, under `labels`, and the model that did the work, if any."""
    meter = _metrics.meter
    if meter is not None:
        _metrics.histogram(meter, name, unit).record(value, _labelled(labels, model))


def gauge(name: GaugeName, value: float, *, unit: str = "1", **labels: Label) -> None:
    """Set the gauge `name`, under `labels`, to `value`, what it is now."""
    meter = _metrics.meter
    if meter is not None:
        _metrics.gauge(meter, name, unit).set(value, _labelled(labels, None))


def enabled() -> bool:
    """Whether metrics are on in this process, for a caller to skip reading what it would record.

    Returns:
        True once `configure` turned them on.
    """
    return _metrics.meter is not None


def configure(
    state_dir: Path,
    metrics: Metrics,
    endpoint: str | None = None,
    *,
    url: str | None = None,
    resource: Mapping[str, str] | None = None,
    headers_file: Path | None = None,
) -> None:
    """Turn this process's metrics on or off, as `metrics` says, as every command does when it opens its workspace.

    `otlp` sends them to `url`, if given, or under `endpoint`, an OTLP/HTTP endpoint's base URL, each post
    carrying the headers in `headers_file`, if there is one (`otlp_headers`). Their resource
    names this workspace (`otlp.resource`), with the operator's own `resource` attributes. A second call with the same
    settings changes nothing.

    Raises:
        ValueError: `metrics` is `otlp` and neither `url` nor `endpoint` names one.
    """
    target = destination(state_dir, metrics, endpoint, url=url)
    # The resource is a setting only while metrics go somewhere: off is off, whatever workspace it is in.
    # The headers file is read only while posting: a file the operator keeps for `otlp` changes nothing else.
    headers = headers_file if metrics == "otlp" else None
    settings = _Settings(metrics, target, state_dir, dict(resource or {}), headers) if target is not None else None
    # Held across the check and the change: the web server's threads may each open a workspace at once.
    with _CONFIGURING:
        if settings == _metrics.settings:
            return
        _metrics.stop()
        if settings is not None:
            _metrics.start(settings)


def destination(state_dir: Path, metrics: Metrics, endpoint: str | None, *, url: str | None = None) -> str | None:
    """Where `metrics` sends a workspace's metrics: a file's path, an endpoint's URL, or nowhere.

    `otlp` sends them to `url`, the signal's own URL, as written, or else to the signal's path under `endpoint`.

    Returns:
        The path or the URL, or None while metrics are off.

    Raises:
        ValueError: `metrics` is `otlp` and neither `url` nor `endpoint` names one.
    """
    match metrics:
        case "off":
            return None
        case "file":
            return str(state_dir / METRICS_FILE_NAME)
        case "otlp":
            if url:
                return url
            if not endpoint:
                msg = "telemetry.metrics = 'otlp' needs telemetry.endpoint or telemetry.metrics_endpoint"
                raise ValueError(msg)
            return endpoint.rstrip("/") + METRICS_PATH


@dataclass(frozen=True)
class _Settings:
    """Where a process's metrics go, and what their resource is made from: what a second `configure` compares."""

    metrics: Metrics
    #: The file's path, or the endpoint's URL for metrics.
    target: str
    #: The state directory, which keeps the workspace's `service.instance.id`.
    state_dir: Path
    #: The operator's own resource attributes.
    resource: Mapping[str, str]
    #: The file of headers each post carries (`otlp_headers`), or None while nothing is posted.
    headers_file: Path | None = None


@dataclass
class _Metrics:
    """This process's metrics: none, or a provider writing to one file or sending to one endpoint, and its instruments.

    Process-wide, as tracing's provider is: a metric is recorded deep in code that has no `Context` to pass it through.
    """

    #: Where metrics go, or None while they are off.
    settings: _Settings | None = None
    provider: MeterProvider | None = None
    meter: Meter | None = None
    #: Each instrument made so far, by kind and name: made once, on first use.
    counters: dict[str, Counter] = field(default_factory=dict)
    histograms: dict[str, Histogram] = field(default_factory=dict)
    gauges: dict[str, _Gauge] = field(default_factory=dict)

    def start(self, settings: _Settings) -> None:
        """Send this process's metrics where `settings` says, every `EXPORT_EVERY_MILLIS` and as it exits."""
        # Imported here, never at import time: a process that records no metric never loads OpenTelemetry.
        from opentelemetry.sdk.metrics import MeterProvider  # noqa: PLC0415
        from opentelemetry.sdk.metrics.export import MetricExporter, PeriodicExportingMetricReader  # noqa: PLC0415

        from canopy.infra import otlp, otlp_metrics  # noqa: PLC0415

        ledger = exports.Ledger(settings.state_dir, exports.Signal.METRICS, settings.target)
        exporter: MetricExporter = (
            otlp_metrics.MetricHttpExporter(settings.target, ledger, settings.headers_file)
            if settings.metrics == "otlp"
            else otlp_metrics.MetricFileExporter(Path(settings.target), ledger)
        )
        reader = PeriodicExportingMetricReader(exporter, export_interval_millis=EXPORT_EVERY_MILLIS)
        provider = MeterProvider(
            resource=otlp.resource(settings.state_dir, settings.resource),
            metric_readers=[reader],
        )
        # Counts made before metrics were on had nothing to carry them: they start from here.
        exports.forget()
        self.settings = settings
        self.provider, self.meter = provider, provider.get_meter(otlp_metrics.SCOPE)

    def stop(self) -> None:
        """Send what is left, close the provider, if any, and record nothing more."""
        if self.provider is not None:
            # Its last export carries what is left of the counts of exports; what it could not carry is dropped.
            self.provider.shutdown()
            exports.forget()
        self.settings, self.provider, self.meter = None, None, None
        self.counters.clear()
        self.histograms.clear()
        self.gauges.clear()

    def counter(self, meter: Meter, name: CounterName, unit: str) -> Counter:
        """The counter `name`, made on first use.

        Returns:
            The counter.
        """
        if name not in self.counters:
            self.counters[name] = meter.create_counter(name, unit=unit, description=INSTRUMENTS[name].description)
        return self.counters[name]

    def histogram(self, meter: Meter, name: HistogramName, unit: str) -> Histogram:
        """The histogram `name`, made on first use.

        Returns:
            The histogram.
        """
        if name not in self.histograms:
            instrument = INSTRUMENTS[name]
            self.histograms[name] = meter.create_histogram(
                name,
                unit=unit,
                description=instrument.description,
                explicit_bucket_boundaries_advisory=instrument.bounds,
            )
        return self.histograms[name]

    def gauge(self, meter: Meter, name: GaugeName, unit: str) -> _Gauge:
        """The gauge `name`, made on first use.

        Returns:
            The gauge.
        """
        if name not in self.gauges:
            self.gauges[name] = meter.create_gauge(name, unit=unit, description=INSTRUMENTS[name].description)
        return self.gauges[name]


_metrics = _Metrics()
_CONFIGURING = threading.Lock()


def _labelled(labels: Mapping[str, Label], model: str | None) -> dict[str, str | bool]:
    """`labels` as OpenTelemetry takes them, each word as its value, with `model` when there is one.

    Returns:
        The labels.
    """
    out: dict[str, str | bool] = {
        key: value if isinstance(value, bool) else str(value) for key, value in labels.items()
    }
    if model is not None:
        out["model"] = model
    return out

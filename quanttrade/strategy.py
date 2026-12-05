"""Pure daily close strategy. The caller must execute any target next session."""
from dataclasses import dataclass, field
import math


@dataclass(frozen=True)
class Config:
    thresholds: tuple[float, ...] = (30, 45, 60)
    targets: tuple[float, ...] = (0.25, 0.5, 0.75)
    exit_level: float = 20
    exit_days: int = 5
    baseline: float = 0.0
    trigger: str = "level"
    sizing: str = "target"
    jump: str = "highest"
    reset: str = "exit"
    reduction: float = 1.0
    cooldown_days: int = 0

    def __post_init__(self):
        if not self.thresholds or len(self.thresholds) != len(self.targets):
            raise ValueError("thresholds and targets must be nonempty and equal length")
        if any(not math.isfinite(x) for x in (*self.thresholds, *self.targets, self.exit_level, self.baseline)):
            raise ValueError("parameters must be finite")
        if any(a >= b for a, b in zip(self.thresholds, self.thresholds[1:])) or self.exit_level >= self.thresholds[0]:
            raise ValueError("thresholds must increase and exceed exit level")
        if not 0 <= self.baseline <= 1 or any(not self.baseline <= x <= 1 for x in self.targets) or any(a > b for a, b in zip(self.targets, self.targets[1:])):
            raise ValueError("targets must increase within baseline and 1")
        if not isinstance(self.exit_days, int) or isinstance(self.exit_days, bool) or self.exit_days < 1:
            raise ValueError("exit_days must be a positive integer")
        if self.trigger not in ("level", "crossing") or self.sizing not in ("target", "incremental") or self.jump not in ("highest", "one") or self.reset not in ("exit", "below_stage"):
            raise ValueError("unsupported trigger/sizing/jump/reset")
        if not 0 < self.reduction <= 1 or not isinstance(self.cooldown_days, int) or self.cooldown_days < 0:
            raise ValueError("invalid reduction or cooldown")


@dataclass
class State:
    triggered: set[int] = field(default_factory=set)
    low_days: int = 0
    target: float = 0.0
    previous: float | None = None
    cooldown: int = 0


def observe(level: float, config: Config, state: State) -> tuple[float | None, str]:
    """One close observation, at most one target adjustment.

    Level mode can trigger an initially exceeded stage; crossing mode requires a
    previous level below it. Missing observations fail. In jump=highest mode every
    newly reached stage is consumed; jump=one consumes the lowest eligible stage.
    Partial reductions repeat after another complete low-day block.
    """
    if not math.isfinite(level) or level <= 0:
        raise ValueError("missing or invalid signal; refuse the run")
    previous, state.previous = state.previous, level
    cooling = state.cooldown > 0
    state.cooldown = max(0, state.cooldown - 1)
    if config.reset == "below_stage":
        state.triggered = {i for i in state.triggered if level >= config.thresholds[i]}
    state.low_days = state.low_days + 1 if level < config.exit_level else 0
    if state.low_days >= config.exit_days:
        state.low_days = 0
        state.triggered.clear()
        if state.target > config.baseline:
            state.target = config.baseline + (state.target - config.baseline) * (1 - config.reduction)
            if abs(state.target - config.baseline) < 1e-12:
                state.target = config.baseline
            state.cooldown = config.cooldown_days
            return state.target, "consecutive low-volatility exit"
        return None, "cycle reset at baseline"
    if cooling:
        return None, "cooldown"
    new = [i for i, threshold in enumerate(config.thresholds) if level >= threshold and i not in state.triggered
           and (config.trigger == "level" or previous is not None and previous < threshold)]
    if new:
        if config.jump == "one":
            new = [min(new)]
        state.triggered.update(new)
        state.target = (min(1.0, state.target + sum(config.targets[i] for i in new)) if config.sizing == "incremental"
                        else max(state.target, config.targets[max(new)]))
        return state.target, f"triggered stages {new}"
    return None, "no adjustment"


class DailyStrategy:
    """Strategy state is explicit; no data access, orders, prices or broker calls."""
    def __init__(self, config):
        p = config["parameters"]
        self.parameters = Config(**{**p, "thresholds": tuple(p["thresholds"]), "targets": tuple(p["targets"])})
        self.state = State(target=config["initial_exposure"])

    def warmup(self, levels):
        # Indicators only: stages are not consumed and no hypothetical trades occur.
        for level in levels:
            if not math.isfinite(level) or level <= 0:
                raise ValueError("invalid warm-up signal")
            self.state.previous = level
            self.state.low_days = self.state.low_days + 1 if level < self.parameters.exit_level else 0

    def decide(self, level):
        return observe(level, self.parameters, self.state)

    def snapshot(self):
        return {"triggered": sorted(self.state.triggered), "low_days": self.state.low_days,
                "target": self.state.target, "previous": self.state.previous, "cooldown": self.state.cooldown}

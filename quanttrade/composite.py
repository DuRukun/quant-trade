"""Pure close-of-session signals for a long-only equity basket."""
from collections import deque
from statistics import mean, pstdev
import math


TREND_WINDOWS = (50, 100, 200)
RETURN_WINDOW = 20
DEFAULT_COMPOSITE = {
    "base_exposure": 0.20, "minimum_exposure": 0.0, "trend_weight": 0.55, "mean_reversion_weight": 0.30,
    "overheat_reduction_weight": None,
    "vix_weight": 0.15, "vix_mode": "brake", "trend_floor": 0.50,
    "mean_reversion_window": 50, "z_cap": 2.0, "extreme_z": 3.0,
    "target_volatility": 0.15, "min_vol_scale": 0.25,
    "smoothing_sessions": 5, "deadband": 0.05,
    "vix_brake_start": 20, "vix_brake_full": 40, "inversion_ratio": 1.05,
    "vix_peak_sessions": 10, "vix_peak_drop": 0.10,
    "vix_hold_sessions": 3, "vix_cooldown_sessions": 10,
    "extreme_vix_buy": False, "extreme_vix_threshold": 60, "extreme_vix_cooldown": 10,
}


def warmup_required(p):
    peak = p["vix_peak_sessions"] if p["vix_weight"] and p["vix_mode"] == "term_structure" else 0
    return max(*TREND_WINDOWS, p["mean_reversion_window"], RETURN_WINDOW + 1, peak)


def clip(value, low, high):
    return max(low, min(high, value))


class CompositeStrategy:
    def __init__(self, p, annualization_sessions):
        self.p = p
        self.annualization = math.sqrt(annualization_sessions)
        self.prices = deque(maxlen=max(*TREND_WINDOWS, p["mean_reversion_window"]))
        self.returns = deque(maxlen=RETURN_WINDOW)
        self.vix_history = deque(maxlen=p["vix_peak_sessions"])
        self.hold = self.cooldown = 0
        self.extreme_armed = True
        self.extreme_cooldown = 0
        self.smoothed = None

    def update_prices(self, gross_return):
        if self.prices:
            self.returns.append(gross_return - 1)
            self.prices.append(self.prices[-1] * gross_return)
        else:
            self.prices.append(1.0)

    def warmup(self, gross_return, vix):
        self.update_prices(gross_return)
        if vix is not None:
            self.vix_history.append(vix)

    def vix_signal(self, vix, vix3m):
        if not self.p["vix_weight"]:
            return 0.0, "disabled", None, None
        p = self.p
        peak = max(self.vix_history, default=vix)
        drop = 1 - vix / peak
        ratio = vix / vix3m if vix3m is not None else None
        brake = -clip((vix - p["vix_brake_start"]) / (p["vix_brake_full"] - p["vix_brake_start"]), 0, 1)
        score, regime = brake, "brake" if brake else "neutral"
        if p["vix_mode"] == "term_structure":
            if self.hold:
                self.hold -= 1
                score, regime = 1.0, "holding_boost"
            elif self.cooldown:
                self.cooldown -= 1
                regime = "cooldown"
            elif (ratio >= p["inversion_ratio"] and len(self.vix_history) == p["vix_peak_sessions"]
                  and drop >= p["vix_peak_drop"] and vix < self.vix_history[-1]):
                self.hold = p["vix_hold_sessions"] - 1
                self.cooldown = p["vix_cooldown_sessions"]
                score, regime = 1.0, "confirmed_boost"
        self.vix_history.append(vix)
        return score, regime, ratio, drop

    def extreme_vix_signal(self, vix):
        """One cash deployment per high-VIX spell, with a minimum spacing between signals."""
        self.extreme_cooldown = max(0, self.extreme_cooldown - 1)
        if vix <= self.p["extreme_vix_threshold"]:
            self.extreme_armed = True
            return False
        if self.extreme_armed and not self.extreme_cooldown:
            self.extreme_armed = False
            self.extreme_cooldown = self.p["extreme_vix_cooldown"]
            return True
        return False

    def decide(self, gross_return, vix, vix3m, exposure):
        self.update_prices(gross_return)
        if len(self.prices) < max(*TREND_WINDOWS, self.p["mean_reversion_window"]) or len(self.returns) < RETURN_WINDOW:
            raise ValueError("insufficient composite signal history")
        p = self.p
        prices = list(self.prices)
        price = prices[-1]
        fast, medium, slow = (mean(prices[-window:]) for window in TREND_WINDOWS)
        trend = (int(price > slow) + int(fast > medium) + int(medium > slow)) / 3
        reversion_prices = prices[-p["mean_reversion_window"]:]
        price_sigma = pstdev(reversion_prices)
        z = (price - mean(reversion_prices)) / price_sigma if price_sigma else 0.0
        reversion = clip(-z / p["z_cap"], -1, 1)
        gated = reversion > 0 and trend < p["trend_floor"] and z > -p["extreme_z"]
        vix_score, vix_regime, ratio, drop = self.vix_signal(vix, vix3m)
        realized = pstdev(self.returns) * self.annualization
        scale = clip(p["target_volatility"] / realized, p["min_vol_scale"], 1) if p["target_volatility"] and realized else 1.0
        sell_weight = p["overheat_reduction_weight"]
        reversion_weight = sell_weight if reversion < 0 and sell_weight is not None else p["mean_reversion_weight"]
        reversion_contribution = reversion_weight * (0.0 if gated else reversion)
        raw = p["base_exposure"] + p["trend_weight"] * trend + reversion_contribution + p["vix_weight"] * vix_score
        desired = clip(raw * scale, p["minimum_exposure"], 1)
        alpha = 2 / (1 + p["smoothing_sessions"])
        self.smoothed = desired if self.smoothed is None else self.smoothed + alpha * (desired - self.smoothed)
        if abs(self.smoothed - exposure) <= p["deadband"] + 1e-12:
            target, reason = None, "within exposure deadband"
        else:
            target, reason = self.smoothed, "composite exposure outside deadband"
        components = {
            "trend": trend, "reversion_z": z, "reversion_score": reversion, "reversion_gated": gated,
            "vix_score": vix_score, "vix_regime": vix_regime, "vix3m": vix3m, "vix_to_vix3m": ratio,
            "vix_peak_drop": drop, "vix_hold_remaining": self.hold, "vix_cooldown_remaining": self.cooldown,
            "realized_volatility": realized, "volatility_scale": scale, "raw_exposure": raw,
            "scaled_target": desired, "smoothed_target": self.smoothed, "actual_exposure": exposure,
        }
        if sell_weight is not None:
            components["reversion_contribution"] = reversion_contribution
        if p["extreme_vix_buy"]:
            components["extreme_vix_buy_signal"] = self.extreme_vix_signal(vix)
            components["extreme_vix_cooldown_remaining"] = self.extreme_cooldown
        return target, reason, components

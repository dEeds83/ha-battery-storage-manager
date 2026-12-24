"""Pure, dependency-free helpers for Battery Storage Manager.

Kept import-light (no Home Assistant, no relative imports) so the logic can be
unit-tested in isolation.
"""

from __future__ import annotations


DIMMER_BAND_LOW_W = -40.0   # darunter: Export -> hochregeln
DIMMER_BAND_HIGH_W = 15.0   # darueber: Bezug -> runterregeln
DIMMER_SETPOINT_W = -10.0   # leichter Export ist billiger als Bezug
DIMMER_SETTLE_S = 10.0      # Zaehler-Delay: nach Write so lange nicht hochregeln


def dimmer_step(
    current_w: float,
    grid_w: float,
    since_write_s: float | None,
    settle_s: float = DIMMER_SETTLE_S,
) -> float | None:
    """Next dimmer setpoint with hysteresis and asymmetric settle.

    Hochregeln (Export) wartet die volle Settle-Zeit ab, damit der
    Stromzaehler den letzten Schritt schon zeigt — sonst wird mehrfach auf
    denselben Export hochgeregelt und danach hart abgebremst. Runterregeln
    (Bezug kostet Geld) nach einem Drittel der Settle-Zeit, mit mehr Gain.

    Returns None wenn keine Aenderung (Hysterese-Band oder Settle laeuft).
    """
    if DIMMER_BAND_LOW_W <= grid_w <= DIMMER_BAND_HIGH_W:
        return None
    raising = grid_w < DIMMER_BAND_LOW_W
    wait = settle_s if raising else settle_s / 3
    if since_write_s is not None and since_write_s < wait:
        return None
    error = DIMMER_SETPOINT_W - grid_w
    if raising:
        delta = min(error * 0.5, 150.0)
    else:
        delta = max(error * 0.8, -400.0)
    return max(0.0, current_w + delta)


def combine_grid_power(
    net_w: float | None,
    consumption_w: float | None,
    production_w: float | None,
) -> float | None:
    """Net grid power (positive = import) from the available readings.

    The netted sensor wins when it has a value; otherwise fall back to
    consumption - production (either side alone is accepted).
    """
    if net_w is not None:
        return net_w
    if consumption_w is not None and production_w is not None:
        return consumption_w - production_w
    if consumption_w is not None:
        return consumption_w
    if production_w is not None:
        return -production_w
    return None


def should_self_correct_target(
    target_w: float,
    actual_w: float | None,
    actual_age_s: float | None,
    *,
    deadband_w: float = 150.0,
    max_age_s: float = 120.0,
) -> bool:
    """Decide whether the inverter target should be clamped to the measured actual.

    Self-correct (v2.50.2) clamps the internal target down when the inverter
    has clearly not adopted the setpoint (actual sits well below target). v2.52.0
    adds a staleness guard: a frozen or stale actual reading must not be trusted,
    otherwise an old/low value could spuriously clamp the target and throttle a
    needed discharge.

    Args:
        target_w: Current internal inverter target (W).
        actual_w: Measured inverter output (W), or ``None`` if unavailable.
        actual_age_s: Seconds since the actual sensor last changed, or ``None``
            if unknown (then the reading is trusted, preserving pre-watchdog
            behaviour).
        deadband_w: Minimum target-minus-actual gap (W) before correcting.
        max_age_s: Maximum age (s) for the reading to be considered fresh.

    Returns:
        True if the target should be clamped down to ``actual_w`` (+reserve).
    """
    if actual_w is None:
        return False
    if actual_age_s is not None and actual_age_s > max_age_s:
        return False
    return (target_w - actual_w) > deadband_w


EFFICIENCY_MIN_PLAUSIBLE = 0.5  # darunter: Messfehler oder defekter Lader


def weighted_efficiency(samples: list[tuple[float, float]]) -> float | None:
    """Energy-weighted mean of ``(efficiency, kwh)`` samples.

    Unplausible Werte (< 50 % oder > 100 %) werden verworfen: ein einzelner
    Tag mit defektem Lader (z.B. 2,7 %) wuerde sonst den Optimizer ueber
    Wochen blockieren. Returns None ohne brauchbare Messung, dann gilt der
    konfigurierte Wirkungsgrad.
    """
    valid = [
        (eff, kwh) for eff, kwh in samples
        if EFFICIENCY_MIN_PLAUSIBLE <= eff <= 1.0 and kwh > 0
    ]
    total = sum(kwh for _, kwh in valid)
    if total <= 0:
        return None
    return sum(eff * kwh for eff, kwh in valid) / total


CHARGE_FAULT_MIN_W = 20.0     # darunter gilt der Akku als "laedt nicht"
CHARGE_FAULT_DELAY_S = 300.0  # Anlaufzeit fuer Netzteil und Sensoren
CHARGE_FAULT_MAX_SOC = 98.0   # darueber drosselt das BMS regulaer


class ChargeFaultMonitor:
    """Detects grid charging that is active without any battery power."""

    def __init__(self) -> None:
        self.active = False
        self._since_s: float | None = None

    def update(
        self,
        charging: bool,
        battery_power_w: float | None,
        soc: float | None,
        now_s: float,
    ) -> str | None:
        """Feed one tick; returns "fault", "recovered" or None.

        Eine Stoerung bleibt ueber Lade-Pausen aktiv, bis beim Laden wieder
        Leistung im Akku ankommt.
        """
        if (
            not charging
            or battery_power_w is None
            or (soc is not None and soc >= CHARGE_FAULT_MAX_SOC)
        ):
            self._since_s = None
            return None
        if battery_power_w >= CHARGE_FAULT_MIN_W:
            self._since_s = None
            if self.active:
                self.active = False
                return "recovered"
            return None
        if self._since_s is None:
            self._since_s = now_s
        if not self.active and now_s - self._since_s >= CHARGE_FAULT_DELAY_S:
            self.active = True
            return "fault"
        return None


def empty_plan_reason(prices: list[float], efficiency: float) -> str:
    """Explain why a plan has neither charge nor discharge slots.

    Args:
        prices: Slot prices in EUR/kWh.
        efficiency: Round-trip efficiency used by the optimizer (0-1).
    """
    if not prices:
        return "Keine Preisdaten verfügbar"
    low = f"{min(prices) * 100:.1f}".replace(".", ",")
    high = f"{max(prices) * 100:.1f}".replace(".", ",")
    return (
        f"Kein lohnender Slot (Preise {low}–{high} ct, "
        f"Wirkungsgrad {efficiency * 100:.0f} %)"
    )

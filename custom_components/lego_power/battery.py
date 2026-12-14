"""Estimating what is left in a hub's batteries.

The hub's own battery percentage is the terminal voltage on a straight line
(measured on a City Hub: 5.4 V = 0 %, 7.5 V = 100 %). That is of little use:
the voltage sags as soon as the motor draws current, and rechargeable cells
hold almost the same voltage for most of their discharge. Six NiMH AAA cells
read 100 % at rest and 18 % a minute later under load, while nearly empty.

So the estimate here is built from the hub's voltage *and* current sensors:

1. The internal resistance of the battery pack is learnt from the voltage
   step whenever the current jumps (motor starting or stopping).
2. With it the terminal voltage is corrected back to what the cells would
   show without load.
3. That open circuit voltage is looked up on a discharge curve for the
   cell chemistry.
4. Between those readings the charge leaving the batteries is counted
   from the measured current.

Step 3 is only trusted where the curve is steep. In the flat middle of a
NiMH discharge the voltage says little, and the count from step 4 carries
the estimate. Near empty the voltage falls off quickly and takes over.

The curves are coarse on purpose; the data behind them is, too:

- NiMH: about 1.4-1.5 V freshly charged, 1.22-1.25 V at 50 % and
  1.10-1.15 V at 10 % open circuit (general figures), 1.34 V "almost full"
  measured on an 800 mAh AAA cell (TI application note SLVA194), and 1.0 V
  as the customary end of discharge.
- Alkaline: a sloping curve from about 1.6 V fresh (open circuit) down to
  0.9 V per cell (Energizer alkaline handbook, TI SLVA194). Taken as a
  straight line here, which errs on the low side in the middle.
"""

from __future__ import annotations

CHEMISTRY_NIMH = "nimh"
CHEMISTRY_ALKALINE = "alkaline"
CHEMISTRIES = [CHEMISTRY_NIMH, CHEMISTRY_ALKALINE]

# Hubs with replaceable batteries (City, Technic, Boost Move) take six cells.
CELLS = 6

# Voltage a speed setting refers to when the speed is held: six cells at the
# 1.2 V they give for most of their life. "50 %" then means half of 7.2 V at
# the motor, whatever the batteries happen to deliver at that moment.
REFERENCE_VOLTAGE_MV = CELLS * 1200.0

# Open circuit voltage per cell (V) -> state of charge (0..1), ascending.
_CURVES: dict[str, tuple[tuple[float, float], ...]] = {
    CHEMISTRY_NIMH: (
        (1.00, 0.0),
        (1.125, 0.10),
        (1.235, 0.50),
        (1.34, 0.95),
        (1.40, 1.0),
    ),
    CHEMISTRY_ALKALINE: ((0.90, 0.0), (1.60, 1.0)),
}

# Below this state of charge the curve is steep enough to trust the voltage
# over the counted charge.
KNEE = 0.25
# An estimate this much above what was left means new batteries went in.
REPLACED_STEP = 0.35

# Resistance of the whole pack, in ohm: starting value and accepted range.
DEFAULT_RESISTANCE = 1.0
MIN_RESISTANCE = 0.2
MAX_RESISTANCE = 6.0
# A current jump of at least this many mA within this many seconds is used
# to measure the resistance.
RESISTANCE_STEP_MA = 80.0
RESISTANCE_STEP_SECONDS = 3.0


def state_of_charge(chemistry: str, cell_voltage: float) -> float:
    """Return the state of charge (0..1) for an open circuit cell voltage."""
    curve = _CURVES.get(chemistry, _CURVES[CHEMISTRY_NIMH])
    if cell_voltage <= curve[0][0]:
        return 0.0
    for (v_low, soc_low), (v_high, soc_high) in zip(curve, curve[1:]):
        if cell_voltage <= v_high:
            return soc_low + (soc_high - soc_low) * (cell_voltage - v_low) / (
                v_high - v_low
            )
    return 1.0


def open_circuit_cell_voltage(
    voltage_mv: float, current_ma: float, resistance: float
) -> float:
    """Return the per-cell voltage the pack would show without load."""
    return (voltage_mv + current_ma * resistance) / 1000 / CELLS


def resistance_from_step(
    before: tuple[float, float], after: tuple[float, float]
) -> float | None:
    """Return the pack resistance from two ``(mV, mA)`` readings, if usable."""
    delta_ma = after[1] - before[1]
    if abs(delta_ma) < RESISTANCE_STEP_MA:
        return None
    resistance = -(after[0] - before[0]) / delta_ma
    if not MIN_RESISTANCE <= resistance <= MAX_RESISTANCE:
        return None
    return resistance

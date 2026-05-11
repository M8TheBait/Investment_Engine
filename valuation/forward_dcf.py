"""
forward_dcf.py — Forward Discounted Cash Flow model (two-stage growth).

WHAT A FORWARD DCF DOES:
You provide growth assumptions, the model projects Free Cash Flow forward,
discounts everything back to today, and tells you what the stock is worth.

HOW IT DIFFERS FROM THE REVERSE DCF:
  - Reverse DCF: price is known, solve for growth → "What is the market expecting?"
  - Forward DCF: growth is assumed, solve for price → "What do I think it's worth?"

TWO-STAGE GROWTH MODEL:
Rather than assuming one constant growth rate forever, we split the projection
into two phases:
  1. HIGH GROWTH PHASE (e.g. years 1-5): FCF grows at a higher rate.
     This reflects the company's near-term momentum.
  2. FADE PHASE (e.g. years 6-10): Growth linearly declines from the high rate
     down to the terminal growth rate. Competition catches up, markets saturate,
     big companies can't maintain 20%+ growth indefinitely.
  3. TERMINAL VALUE: After the projection period, FCF grows at the terminal
     rate forever (Gordon Growth Model).

If you set fade_years to 0, growth drops straight from the high rate to terminal.
"""

import logging
import numpy as np
import pandas as pd
from typing import Optional

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import REVERSE_DCF_DEFAULTS

logger = logging.getLogger("valuation.forward_dcf")


# ============================================================================
# CORE: Two-stage DCF valuation
# ============================================================================

def run_forward_dcf(
    current_fcf: float,
    shares_outstanding: float,
    net_debt: float,
    wacc: float,
    terminal_growth_rate: float,
    high_growth_rate: float,
    high_growth_years: int,
    fade_years: int,
) -> dict:
    """
    Run a two-stage Forward DCF and return the fair value per share.

    Parameters
    ----------
    current_fcf : float
        Most recent annual Free Cash Flow (the starting point).
    shares_outstanding : float
        Total shares outstanding.
    net_debt : float
        Net debt (Total Debt - Cash). Subtracted from EV to get equity value.
    wacc : float
        Discount rate, e.g. 0.10 for 10%.
    terminal_growth_rate : float
        Perpetual growth rate after all projection years, e.g. 0.025 for 2.5%.
    high_growth_rate : float
        FCF growth rate during the high-growth phase, e.g. 0.15 for 15%.
    high_growth_years : int
        Number of years at the high growth rate (Phase 1).
    fade_years : int
        Number of years where growth fades from high_growth_rate down to
        terminal_growth_rate (Phase 2). Set to 0 for an abrupt transition.

    Returns
    -------
    dict with:
        - "fair_value_per_share": float or None
        - "enterprise_value": float or None
        - "equity_value": float or None
        - "pv_high_growth": float — PV of Phase 1 cash flows
        - "pv_fade": float — PV of Phase 2 cash flows
        - "pv_terminal": float — PV of terminal value
        - "terminal_value": float — undiscounted terminal value
        - "terminal_pct_of_ev": float — what % of EV comes from terminal value
        - "year_by_year": pd.DataFrame — full projection table
        - "total_projection_years": int
        - "error": str or None
    """
    # --- Validation ---
    if wacc <= terminal_growth_rate:
        return _error_result(
            f"WACC ({wacc:.2%}) must be greater than terminal growth "
            f"({terminal_growth_rate:.2%})."
        )

    if current_fcf == 0:
        return _error_result("FCF is zero — cannot project forward from nothing.")

    total_years = high_growth_years + fade_years

    # --- Build the growth rate schedule ---
    growth_rates = []
    phases = []

    # Phase 1: High growth
    for y in range(high_growth_years):
        growth_rates.append(high_growth_rate)
        phases.append("High Growth")

    # Phase 2: Fade — linear interpolation from high rate to terminal rate
    if fade_years > 0:
        for y in range(fade_years):
            fraction = (y + 1) / (fade_years + 1)
            faded_rate = high_growth_rate + fraction * (terminal_growth_rate - high_growth_rate)
            growth_rates.append(faded_rate)
            phases.append("Fade")

    # --- Project FCF and discount ---
    projected_fcfs = []
    discount_factors = []
    present_values = []

    fcf = current_fcf
    for year_idx in range(total_years):
        g = growth_rates[year_idx]
        t = year_idx + 1

        fcf = fcf * (1 + g)
        df = 1 / (1 + wacc) ** t
        pv = fcf * df

        projected_fcfs.append(fcf)
        discount_factors.append(df)
        present_values.append(pv)

    # --- Terminal value (Gordon Growth Model) ---
    final_fcf = projected_fcfs[-1] if projected_fcfs else current_fcf
    terminal_value = final_fcf * (1 + terminal_growth_rate) / (wacc - terminal_growth_rate)

    final_discount_factor = 1 / (1 + wacc) ** total_years
    pv_terminal = terminal_value * final_discount_factor

    # --- Sum up the pieces ---
    pv_high_growth = sum(
        pv for pv, phase in zip(present_values, phases) if phase == "High Growth"
    )
    pv_fade = sum(
        pv for pv, phase in zip(present_values, phases) if phase == "Fade"
    )

    enterprise_value = sum(present_values) + pv_terminal
    equity_value = enterprise_value - net_debt
    fair_value_per_share = equity_value / shares_outstanding if shares_outstanding > 0 else None

    terminal_pct = pv_terminal / enterprise_value if enterprise_value > 0 else 0

    # --- Build the year-by-year table ---
    year_by_year = pd.DataFrame({
        "Year": [f"Year {i+1}" for i in range(total_years)],
        "Phase": phases,
        "Growth Rate": growth_rates,
        "Projected FCF": projected_fcfs,
        "Discount Factor": discount_factors,
        "Present Value": present_values,
    })

    logger.info(
        f"Forward DCF: fair value = {fair_value_per_share:,.2f}, "
        f"EV = {enterprise_value:,.0f}, terminal % = {terminal_pct:.1%}"
    )

    return {
        "fair_value_per_share": fair_value_per_share,
        "enterprise_value": enterprise_value,
        "equity_value": equity_value,
        "pv_high_growth": pv_high_growth,
        "pv_fade": pv_fade,
        "pv_terminal": pv_terminal,
        "terminal_value": terminal_value,
        "terminal_pct_of_ev": terminal_pct,
        "year_by_year": year_by_year,
        "total_projection_years": total_years,
        "error": None,
    }


def _error_result(message: str) -> dict:
    """Return a result dict with an error message and safe defaults."""
    return {
        "fair_value_per_share": None,
        "enterprise_value": None,
        "equity_value": None,
        "pv_high_growth": 0,
        "pv_fade": 0,
        "pv_terminal": 0,
        "terminal_value": 0,
        "terminal_pct_of_ev": 0,
        "year_by_year": pd.DataFrame(),
        "total_projection_years": 0,
        "error": message,
    }


# ============================================================================
# SENSITIVITY TABLE
# ============================================================================

def build_forward_sensitivity(
    current_fcf: float,
    shares_outstanding: float,
    net_debt: float,
    base_wacc: float,
    terminal_growth_rate: float,
    high_growth_rate: float,
    high_growth_years: int,
    fade_years: int,
) -> pd.DataFrame:
    """
    Sensitivity matrix: fair value per share across WACC × growth rate.

    Rows = WACC values (centered on base_wacc)
    Columns = high growth rate values (centered on high_growth_rate)
    Cells = fair value per share
    """
    # WACC axis: ±1.5% in 0.5% steps
    wacc_values = [base_wacc + (i - 3) * 0.005 for i in range(7)]
    wacc_values = [w for w in wacc_values if w > terminal_growth_rate]

    # Growth axis: ±6% in 2% steps
    growth_values = [high_growth_rate + (i - 3) * 0.02 for i in range(7)]
    growth_values = [max(g, -0.10) for g in growth_values]

    table_data = {}
    for g in growth_values:
        col = []
        for w in wacc_values:
            result = run_forward_dcf(
                current_fcf=current_fcf,
                shares_outstanding=shares_outstanding,
                net_debt=net_debt,
                wacc=w,
                terminal_growth_rate=terminal_growth_rate,
                high_growth_rate=g,
                high_growth_years=high_growth_years,
                fade_years=fade_years,
            )
            col.append(result.get("fair_value_per_share"))
        table_data[f"{g:.1%}"] = col

    df = pd.DataFrame(table_data, index=[f"{w:.1%}" for w in wacc_values])
    df.index.name = "WACC \\ Growth"
    return df

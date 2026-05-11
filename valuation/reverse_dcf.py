"""
reverse_dcf.py — Reverse Discounted Cash Flow model.

WHAT A REVERSE DCF DOES:
A normal (forward) DCF says: "Assume FCF grows at X%, discount at WACC → fair price."
A reverse DCF flips this: "The stock trades at $Y. What FCF growth rate makes the
math work out to $Y?" This tells you what growth the market is ALREADY pricing in.

WHY THIS IS USEFUL:
If the implied growth rate is 25% but you think the company can only grow at 10%,
the stock is overpriced (the market is too optimistic). If the implied rate is 5%
but you think 15% is achievable, it's underpriced. You're not predicting a price —
you're checking whether the market's expectations are realistic.

HOW THE MATH WORKS:
1. Start with the company's current Free Cash Flow (FCF).
2. Assume FCF grows at rate 'g' for N years (the projection period).
3. After year N, FCF grows at a slower terminal rate forever.
4. Discount all future cash flows back to today at the WACC.
5. Sum them up → Enterprise Value.
6. Subtract net debt → Equity Value.
7. Divide by shares outstanding → Price per share.
8. If this calculated price matches the actual stock price, we've found 'g'.

The "reverse" part: we don't know 'g'. We use binary search to find the value
of 'g' that makes the calculated price equal the actual market price.
"""

import logging
import numpy as np
import pandas as pd
from typing import Optional

# Import defaults so the model knows what to use when the caller doesn't
# specify every parameter.
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import REVERSE_DCF_DEFAULTS, SENSITIVITY_DEFAULTS

logger = logging.getLogger("valuation.reverse_dcf")


# ============================================================================
# CORE: Calculate enterprise value for a given growth rate
# ============================================================================

def calculate_enterprise_value(
    current_fcf: float,
    growth_rate: float,
    wacc: float,
    terminal_growth_rate: float,
    projection_years: int,
) -> dict:
    """
    Project FCF forward and discount back to get Enterprise Value.

    This is the FORWARD DCF calculation — the building block that the
    reverse DCF calls repeatedly with different growth rates.

    Parameters
    ----------
    current_fcf : float
        The company's most recent annual Free Cash Flow (in absolute terms,
        e.g. 50,000,000,000 for $50B).
    growth_rate : float
        Annual FCF growth rate to assume, e.g. 0.12 for 12%.
    wacc : float
        Weighted Average Cost of Capital (discount rate), e.g. 0.10 for 10%.
    terminal_growth_rate : float
        Perpetual growth rate after the projection period, e.g. 0.025 for 2.5%.
    projection_years : int
        Number of years to project before applying terminal value.

    Returns
    -------
    dict with:
        - "enterprise_value": float — total present value of all cash flows
        - "pv_projection": float — PV of cash flows during the projection period
        - "pv_terminal": float — PV of the terminal value
        - "terminal_value": float — undiscounted terminal value at year N
        - "projected_fcfs": list of float — each year's projected FCF
        - "discount_factors": list of float — discount factor for each year

    IMPORTANT: If WACC <= terminal growth rate, the Gordon Growth Model
    (terminal value formula) breaks — it gives a negative or infinite value.
    This function returns None for enterprise_value in that case.
    """
    # --- Safety check: WACC must be greater than terminal growth ---
    # The Gordon Growth Model formula is: TV = FCF / (WACC - g_terminal)
    # If WACC <= g_terminal, the denominator is zero or negative → nonsense.
    if wacc <= terminal_growth_rate:
        logger.warning(
            f"WACC ({wacc:.2%}) must be greater than terminal growth "
            f"({terminal_growth_rate:.2%}). Cannot compute terminal value."
        )
        return {
            "enterprise_value": None,
            "pv_projection": 0,
            "pv_terminal": None,
            "terminal_value": None,
            "projected_fcfs": [],
            "discount_factors": [],
        }

    # --- Step 1: Project FCF for each year ---
    # Year 1 FCF = current FCF × (1 + growth_rate)
    # Year 2 FCF = Year 1 FCF × (1 + growth_rate)
    # ...and so on.
    projected_fcfs = []
    fcf = current_fcf
    for year in range(1, projection_years + 1):
        fcf = fcf * (1 + growth_rate)
        projected_fcfs.append(fcf)

    # --- Step 2: Compute discount factors ---
    # Discount factor for year t = 1 / (1 + WACC)^t
    # This converts a future dollar into today's dollars.
    # A dollar in year 5 at 10% WACC is worth 1/(1.10^5) = $0.62 today.
    discount_factors = [1 / (1 + wacc) ** t for t in range(1, projection_years + 1)]

    # --- Step 3: Present value of projected cash flows ---
    # Multiply each year's FCF by its discount factor and sum.
    pv_projection = sum(
        fcf_t * df_t
        for fcf_t, df_t in zip(projected_fcfs, discount_factors)
    )

    # --- Step 4: Terminal value (Gordon Growth Model) ---
    # At the end of year N, we assume FCF grows at the terminal rate forever.
    # Terminal Value = FCF_N × (1 + g_terminal) / (WACC - g_terminal)
    # This is the present value AT year N of all cash flows from year N+1 to infinity.
    final_year_fcf = projected_fcfs[-1]
    terminal_value = (
        final_year_fcf * (1 + terminal_growth_rate)
        / (wacc - terminal_growth_rate)
    )

    # --- Step 5: Discount terminal value back to today ---
    # The terminal value sits at year N, so we discount it by the year-N factor.
    pv_terminal = terminal_value * discount_factors[-1]

    # --- Step 6: Enterprise Value = PV of projection + PV of terminal ---
    enterprise_value = pv_projection + pv_terminal

    return {
        "enterprise_value": enterprise_value,
        "pv_projection": pv_projection,
        "pv_terminal": pv_terminal,
        "terminal_value": terminal_value,
        "projected_fcfs": projected_fcfs,
        "discount_factors": discount_factors,
    }


# ============================================================================
# REVERSE DCF: Solve for implied growth rate
# ============================================================================

def solve_implied_growth(
    current_fcf: float,
    current_price: float,
    shares_outstanding: float,
    net_debt: float,
    wacc: float = None,
    terminal_growth_rate: float = None,
    projection_years: int = None,
    tolerance: float = None,
    max_iterations: int = None,
) -> dict:
    """
    Find the FCF growth rate that makes the DCF-derived price equal
    the actual market price. This is the core of the Reverse DCF.

    Parameters
    ----------
    current_fcf : float
        Most recent annual Free Cash Flow.
    current_price : float
        Current stock price.
    shares_outstanding : float
        Total shares outstanding.
    net_debt : float
        Net debt (Total Debt - Cash). Can be negative if cash > debt.
    wacc, terminal_growth_rate, projection_years, tolerance, max_iterations :
        Override defaults from config.py. Pass None to use defaults.

    Returns
    -------
    dict with:
        - "implied_growth_rate": float or None — the solved growth rate
        - "converged": bool — whether the solver found a solution
        - "iterations": int — how many iterations the solver ran
        - "calculated_price": float — the price at the solved growth rate
        - "price_error_pct": float — how far off the calculated price is (%)
        - "ev_breakdown": dict — full EV breakdown at the solved growth rate
        - "error": str or None — error message if something went wrong

    HOW THE BINARY SEARCH WORKS:
    We know the implied growth rate is somewhere between -50% and +60%.
    1. Try the midpoint (5%).
    2. Calculate: at 5% FCF growth, what would the stock price be?
    3. If calculated price > actual price → growth rate is too high → search lower half
       If calculated price < actual price → growth rate is too low → search upper half
    4. Repeat until the calculated price is within tolerance of the actual price.

    This is called "bisection method" — it's guaranteed to converge as long as
    the function is monotonic (higher growth → higher price), which it is for DCF.
    """
    # --- Fill in defaults for any parameter not provided ---
    d = REVERSE_DCF_DEFAULTS
    wacc = wacc if wacc is not None else d["wacc"]
    terminal_growth_rate = terminal_growth_rate if terminal_growth_rate is not None else d["terminal_growth_rate"]
    projection_years = projection_years if projection_years is not None else d["projection_years"]
    tolerance = tolerance if tolerance is not None else d["solver_tolerance"]
    max_iterations = max_iterations if max_iterations is not None else d["max_iterations"]

    # --- Input validation ---
    if current_fcf == 0:
        return {
            "implied_growth_rate": None,
            "converged": False,
            "iterations": 0,
            "calculated_price": None,
            "price_error_pct": None,
            "ev_breakdown": None,
            "error": "FCF is exactly zero — cannot run a DCF with no cash flow.",
        }

    if current_fcf < 0:
        # Not a hard block — the user saw the FCF history and chose this value.
        # Log it and proceed. The math still works, but the interpretation flips:
        # a "growth rate" on negative FCF means the losses are growing.
        # The results may not be meaningful, but that's the user's call.
        logger.warning(
            f"Running Reverse DCF with negative FCF ({current_fcf:,.0f}). "
            f"Results may be difficult to interpret."
        )

    if current_price <= 0:
        return {
            "implied_growth_rate": None,
            "converged": False,
            "iterations": 0,
            "calculated_price": None,
            "price_error_pct": None,
            "ev_breakdown": None,
            "error": "Current price must be positive.",
        }

    # --- Helper: given a growth rate, what price does the DCF produce? ---
    def growth_to_price(g: float) -> Optional[float]:
        """Calculate the implied stock price for a given growth rate."""
        ev_result = calculate_enterprise_value(
            current_fcf=current_fcf,
            growth_rate=g,
            wacc=wacc,
            terminal_growth_rate=terminal_growth_rate,
            projection_years=projection_years,
        )
        ev = ev_result["enterprise_value"]
        if ev is None:
            return None

        # Enterprise Value → Equity Value → Price per Share
        # EV = Market Cap + Net Debt
        # Therefore: Equity Value = EV - Net Debt
        equity_value = ev - net_debt
        price_per_share = equity_value / shares_outstanding
        return price_per_share

    # --- Binary search ---
    low = d["growth_rate_lower_bound"]
    high = d["growth_rate_upper_bound"]
    iterations = 0

    # Before starting, check that the solution exists within our bounds.
    # If even the maximum growth rate produces a price below the actual price,
    # the market is pricing in growth beyond our search range.
    price_at_high = growth_to_price(high)
    price_at_low = growth_to_price(low)

    if price_at_high is not None and price_at_high < current_price:
        return {
            "implied_growth_rate": None,
            "converged": False,
            "iterations": 0,
            "calculated_price": price_at_high,
            "price_error_pct": None,
            "ev_breakdown": None,
            "error": (
                f"Even at {high:.0%} annual FCF growth, the implied price "
                f"({price_at_high:,.2f}) is below the current price ({current_price:,.2f}). "
                f"The market may be pricing in extreme growth or non-FCF factors."
            ),
        }

    if price_at_low is not None and price_at_low > current_price:
        return {
            "implied_growth_rate": None,
            "converged": False,
            "iterations": 0,
            "calculated_price": price_at_low,
            "price_error_pct": None,
            "ev_breakdown": None,
            "error": (
                f"Even at {low:.0%} annual FCF decline, the implied price "
                f"({price_at_low:,.2f}) is above the current price ({current_price:,.2f}). "
                f"The stock may be trading below liquidation value."
            ),
        }

    # --- Main loop ---
    mid = (low + high) / 2
    calculated_price = None

    while iterations < max_iterations:
        iterations += 1
        mid = (low + high) / 2
        calculated_price = growth_to_price(mid)

        if calculated_price is None:
            # This happens if WACC ≤ terminal growth at this midpoint.
            # Shouldn't occur in practice since terminal growth is fixed,
            # but handle it by searching the other half.
            high = mid
            continue

        # How far off are we? (as a fraction of the actual price)
        error_pct = abs(calculated_price - current_price) / current_price

        if error_pct < tolerance:
            # Close enough — we've found the implied growth rate.
            break

        # Binary search decision:
        # Higher growth → higher price. So:
        if calculated_price > current_price:
            high = mid  # Price too high → growth rate too high → search lower
        else:
            low = mid   # Price too low → growth rate too low → search higher

    # --- Build the final result ---
    converged = iterations < max_iterations
    error_pct = (
        abs(calculated_price - current_price) / current_price
        if calculated_price is not None
        else None
    )

    # Get the full EV breakdown at the solved growth rate
    ev_breakdown = calculate_enterprise_value(
        current_fcf=current_fcf,
        growth_rate=mid,
        wacc=wacc,
        terminal_growth_rate=terminal_growth_rate,
        projection_years=projection_years,
    )

    logger.info(
        f"Reverse DCF solved: implied growth = {mid:.2%}, "
        f"calculated price = {calculated_price:,.2f}, "
        f"actual price = {current_price:,.2f}, "
        f"iterations = {iterations}"
    )

    return {
        "implied_growth_rate": mid,
        "converged": converged,
        "iterations": iterations,
        "calculated_price": calculated_price,
        "price_error_pct": error_pct,
        "ev_breakdown": ev_breakdown,
        "error": None if converged else "Solver did not converge within max iterations.",
    }


# ============================================================================
# SENSITIVITY TABLE
# ============================================================================

def build_sensitivity_table(
    current_fcf: float,
    shares_outstanding: float,
    net_debt: float,
    base_wacc: float,
    base_price: float,
    terminal_growth_rate: float = None,
    projection_years: int = None,
) -> pd.DataFrame:
    """
    Build a sensitivity matrix: implied growth rate across different
    combinations of WACC and stock price.

    This is a standard Wall Street output — it shows how sensitive the
    implied growth rate is to your WACC assumption and the stock price.

    Parameters
    ----------
    current_fcf, shares_outstanding, net_debt :
        Company fundamentals (same as solve_implied_growth).
    base_wacc : float
        The center WACC for the grid.
    base_price : float
        The center price for the grid (usually the current price).
    terminal_growth_rate, projection_years :
        Override defaults from config. Pass None for defaults.

    Returns
    -------
    pd.DataFrame where:
        - Index = WACC values (e.g. 8.5%, 9.0%, 9.5%, 10.0%, 10.5%, 11.0%, 11.5%)
        - Columns = price values (e.g. $140, $147, $155, $163, $171, $179, $187)
        - Cell values = implied growth rate (e.g. 0.12 means 12%)
        - None in a cell means the solver couldn't find a solution for that combo
    """
    s = SENSITIVITY_DEFAULTS
    d = REVERSE_DCF_DEFAULTS
    terminal_growth_rate = terminal_growth_rate if terminal_growth_rate is not None else d["terminal_growth_rate"]
    projection_years = projection_years if projection_years is not None else d["projection_years"]

    # --- Build the WACC axis ---
    # e.g. 3 steps at 0.5% around a base of 10% → [8.5%, 9.0%, 9.5%, 10.0%, 10.5%, 11.0%, 11.5%]
    wacc_values = [
        base_wacc + (i - s["wacc_steps"]) * s["wacc_step_size"]
        for i in range(2 * s["wacc_steps"] + 1)
    ]
    # Filter out any WACC that's at or below the terminal growth rate
    wacc_values = [w for w in wacc_values if w > terminal_growth_rate]

    # --- Build the price axis ---
    # e.g. 3 steps at 5% around $163 → [$138, $147, $155, $163, $171, $179, $187]
    price_values = [
        base_price * (1 + (i - s["price_steps"]) * s["price_step_pct"])
        for i in range(2 * s["price_steps"] + 1)
    ]

    # --- Solve for each combination ---
    table_data = {}
    for price in price_values:
        col = []
        for wacc in wacc_values:
            result = solve_implied_growth(
                current_fcf=current_fcf,
                current_price=price,
                shares_outstanding=shares_outstanding,
                net_debt=net_debt,
                wacc=wacc,
                terminal_growth_rate=terminal_growth_rate,
                projection_years=projection_years,
            )
            if result["converged"]:
                col.append(result["implied_growth_rate"])
            else:
                col.append(None)
        table_data[f"{price:,.0f}"] = col

    # Build DataFrame with WACC as the index
    df = pd.DataFrame(table_data, index=[f"{w:.1%}" for w in wacc_values])
    df.index.name = "WACC"

    return df

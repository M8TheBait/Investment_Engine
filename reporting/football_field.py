"""
football_field.py — Valuation range chart ("football field" diagram).

WHAT THIS IS:
A horizontal bar chart where each bar represents one valuation model's output.
The bar spans from the model's low-case to high-case fair value, with a marker
at the mid-case. A vertical line shows the current stock price so you can
immediately see whether the stock looks cheap, fair, or expensive relative to
each model.

WHY IT'S CALLED A "FOOTBALL FIELD":
The shape — horizontal bars stacked vertically with a vertical reference line —
looks vaguely like an American football field viewed from above. It's a standard
format in investment banking pitch books and equity research reports.

HOW IT WORKS:
This module doesn't run any models — it just takes their output and draws the
chart. Each model provides a dict with {"low": x, "mid": y, "high": z} and
a label. The chart handles the rest.

This means you can add a new valuation model without touching this file.
Just pass its output to build_football_field() alongside the others.
"""

import logging
import matplotlib
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
from typing import Optional

logger = logging.getLogger("reporting.football_field")


def build_football_field(
    model_ranges: list[dict],
    current_price: float,
    currency: str = "USD",
    title: str = None,
    figsize: tuple = (12, 5),
) -> plt.Figure:
    """
    Build the football field chart.

    Parameters
    ----------
    model_ranges : list of dict
        Each dict represents one valuation model's output:
        {
            "label": str       — model name shown on the y-axis, e.g. "Reverse DCF"
            "low": float       — bear-case fair value (left edge of bar)
            "mid": float       — base-case fair value (marker in the bar)
            "high": float      — bull-case fair value (right edge of bar)
            "color": str       — optional bar color, defaults to steel blue
        }
        The list can have 1 to many entries. Models are drawn bottom to top.

    current_price : float
        The stock's current market price — drawn as a vertical dashed line.
    currency : str
        Currency label for the x-axis, e.g. "USD", "SEK".
    title : str or None
        Chart title. If None, no title is shown (the UI can add its own).
    figsize : tuple
        Figure size in inches (width, height).

    Returns
    -------
    matplotlib.figure.Figure
        The chart figure. In Streamlit, pass this to st.pyplot(fig).
        Can also be saved to file with fig.savefig("chart.png").
    """

    if not model_ranges:
        logger.warning("No model ranges provided — returning empty figure")
        fig, ax = plt.subplots(figsize=figsize)
        ax.text(0.5, 0.5, "No valuation data to display",
                ha="center", va="center", fontsize=14, color="#888888")
        ax.set_axis_off()
        return fig

    # --- Setup ---
    n_models = len(model_ranges)

    # Figure height scales with number of models so bars don't get squished.
    # Minimum height of 3 inches, add 1.2 inches per model.
    dynamic_height = max(3, 1.2 * n_models + 1.5)
    fig, ax = plt.subplots(figsize=(figsize[0], dynamic_height))

    # Default color for bars if not specified per model
    default_color = "#4A90D9"

    # --- Draw each model as a horizontal bar ---
    # y-positions: one bar per model, evenly spaced
    y_positions = list(range(n_models))
    bar_height = 0.5

    labels = []
    for i, model in enumerate(model_ranges):
        low = model["low"]
        mid = model["mid"]
        high = model["high"]
        color = model.get("color", default_color)
        label = model["label"]
        labels.append(label)

        # The bar spans from low to high
        bar_width = high - low

        # Draw the bar (horizontal)
        ax.barh(
            y=i,
            width=bar_width,
            left=low,
            height=bar_height,
            color=color,
            alpha=0.7,
            edgecolor="white",
            linewidth=1.5,
        )

        # Draw the mid-case marker (diamond shape)
        ax.plot(
            mid, i,
            marker="D",         # diamond
            color="white",
            markersize=8,
            markeredgecolor="#333333",
            markeredgewidth=1.5,
            zorder=5,           # draw on top of the bar
        )

        # Add value labels at the edges and center of each bar
        # Low value — left of bar
        ax.text(
            low - (high - low) * 0.02, i,
            f"{low:,.0f}",
            ha="right", va="center",
            fontsize=9, color="#555555",
        )
        # High value — right of bar
        ax.text(
            high + (high - low) * 0.02, i,
            f"{high:,.0f}",
            ha="left", va="center",
            fontsize=9, color="#555555",
        )
        # Mid value — inside the bar
        ax.text(
            mid, i + bar_height * 0.65,
            f"{mid:,.0f}",
            ha="center", va="bottom",
            fontsize=9, fontweight="bold", color="#333333",
        )

    # --- Draw the current price line ---
    ax.axvline(
        x=current_price,
        color="#E74C3C",        # red
        linewidth=2,
        linestyle="--",
        zorder=4,
        label=f"Current Price: {current_price:,.2f} {currency}",
    )

    # Price label at the top of the line
    ax.text(
        current_price,
        n_models - 1 + bar_height * 1.3,
        f"  {current_price:,.2f}",
        ha="left", va="bottom",
        fontsize=10, fontweight="bold", color="#E74C3C",
    )

    # --- Formatting ---
    ax.set_yticks(y_positions)
    ax.set_yticklabels(labels, fontsize=11, fontweight="medium")
    ax.set_xlabel(f"Price ({currency})", fontsize=11)

    # X-axis: add some padding so labels at the edges aren't cut off
    all_lows = [m["low"] for m in model_ranges]
    all_highs = [m["high"] for m in model_ranges]
    x_min = min(min(all_lows), current_price) * 0.85
    x_max = max(max(all_highs), current_price) * 1.10
    ax.set_xlim(x_min, x_max)

    # Format x-axis ticks with commas for thousands
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))

    # Light grid on x-axis only
    ax.xaxis.grid(True, alpha=0.3, linestyle="-")
    ax.yaxis.grid(False)

    # Remove top and right spines for a cleaner look
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    # Legend
    ax.legend(loc="lower right", fontsize=10)

    if title:
        ax.set_title(title, fontsize=14, fontweight="bold", pad=15)

    fig.tight_layout()
    return fig


# ============================================================================
# HELPER: Build Reverse DCF range for the football field
# ============================================================================

def reverse_dcf_range(
    current_fcf: float,
    shares_outstanding: float,
    net_debt: float,
    wacc: float,
    terminal_growth_rate: float,
    projection_years: int,
    implied_growth: float,
    growth_spread: float = 0.03,
) -> dict:
    """
    Convert a Reverse DCF result into a football field range.

    The Reverse DCF gives you an implied growth rate. To get a price RANGE
    for the football field, we ask: "What if growth is a few percentage points
    higher or lower than implied?"

    This flips the DCF around — instead of price → growth (reverse), we do
    growth → price (forward) for three scenarios:
        - Bear case: implied growth - spread (e.g. 12% - 3% = 9%)
        - Base case: implied growth (e.g. 12%)
        - Bull case: implied growth + spread (e.g. 12% + 3% = 15%)

    Parameters
    ----------
    current_fcf, shares_outstanding, net_debt :
        Company fundamentals.
    wacc, terminal_growth_rate, projection_years :
        DCF assumptions.
    implied_growth : float
        The solved implied growth rate from solve_implied_growth().
    growth_spread : float
        How many percentage points above/below the implied rate to span.
        Default 0.03 = ±3 percentage points.

    Returns
    -------
    dict ready to be passed into build_football_field()'s model_ranges list:
    {"label": "Reverse DCF", "low": ..., "mid": ..., "high": ..., "color": ...}
    """
    # Import here to avoid circular imports
    from valuation.reverse_dcf import calculate_enterprise_value

    def growth_to_price(g: float) -> Optional[float]:
        """Given a growth rate, what's the fair value per share?"""
        result = calculate_enterprise_value(
            current_fcf=current_fcf,
            growth_rate=g,
            wacc=wacc,
            terminal_growth_rate=terminal_growth_rate,
            projection_years=projection_years,
        )
        ev = result["enterprise_value"]
        if ev is None:
            return None
        equity = ev - net_debt
        return equity / shares_outstanding

    bear_growth = implied_growth - growth_spread
    bull_growth = implied_growth + growth_spread

    low_price = growth_to_price(bear_growth)
    mid_price = growth_to_price(implied_growth)
    high_price = growth_to_price(bull_growth)

    # If any calculation failed, use what we have
    if low_price is None:
        low_price = mid_price * 0.8 if mid_price else 0
    if high_price is None:
        high_price = mid_price * 1.2 if mid_price else 0
    if mid_price is None:
        mid_price = (low_price + high_price) / 2

    return {
        "label": f"Reverse DCF (±{growth_spread:.0%} growth)",
        "low": low_price,
        "mid": mid_price,
        "high": high_price,
        "color": "#4A90D9",
    }


# ============================================================================
# HELPER: Build Forward DCF range for the football field
# ============================================================================

def forward_dcf_range(
    current_fcf: float,
    shares_outstanding: float,
    net_debt: float,
    wacc: float,
    terminal_growth_rate: float,
    high_growth_rate: float,
    high_growth_years: int,
    fade_years: int,
    wacc_spread: float = 0.015,
) -> dict:
    """
    Convert a Forward DCF result into a football field range.

    For the Forward DCF, the range comes from varying the WACC assumption:
        - Bear case: higher WACC (more conservative → lower price)
        - Base case: your chosen WACC
        - Bull case: lower WACC (more optimistic → higher price)

    We vary WACC rather than growth because the growth rate is your explicit
    assumption — you already chose it. WACC is the uncertain part.

    Parameters
    ----------
    current_fcf, shares_outstanding, net_debt :
        Company fundamentals.
    wacc, terminal_growth_rate :
        DCF assumptions.
    high_growth_rate, high_growth_years, fade_years :
        Two-stage growth assumptions.
    wacc_spread : float
        How many percentage points above/below the base WACC to span.
        Default 0.015 = ±1.5 percentage points.

    Returns
    -------
    dict ready for build_football_field()'s model_ranges list.
    """
    from valuation.forward_dcf import run_forward_dcf

    def wacc_to_price(w: float) -> Optional[float]:
        result = run_forward_dcf(
            current_fcf=current_fcf,
            shares_outstanding=shares_outstanding,
            net_debt=net_debt,
            wacc=w,
            terminal_growth_rate=terminal_growth_rate,
            high_growth_rate=high_growth_rate,
            high_growth_years=high_growth_years,
            fade_years=fade_years,
        )
        return result.get("fair_value_per_share")

    # Higher WACC → lower price (bear case)
    # Lower WACC → higher price (bull case)
    bear_wacc = wacc + wacc_spread
    bull_wacc = max(wacc - wacc_spread, terminal_growth_rate + 0.005)

    low_price = wacc_to_price(bear_wacc)
    mid_price = wacc_to_price(wacc)
    high_price = wacc_to_price(bull_wacc)

    # Fallbacks
    if low_price is None:
        low_price = mid_price * 0.8 if mid_price else 0
    if high_price is None:
        high_price = mid_price * 1.2 if mid_price else 0
    if mid_price is None:
        mid_price = (low_price + high_price) / 2

    return {
        "label": f"Forward DCF (WACC ±{wacc_spread:.1%})",
        "low": low_price,
        "mid": mid_price,
        "high": high_price,
        "color": "#50B86C",
    }

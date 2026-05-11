"""
config.py — Central configuration for the Investment Engine.

WHY THIS FILE EXISTS:
Every valuation model needs assumptions (discount rates, growth rates, projection
periods, etc.). Instead of scattering these numbers across different files, we
define them all here. This means:
  1. You can see every assumption in one place.
  2. Changing a default (e.g. risk-free rate) updates it everywhere.
  3. The Streamlit UI reads from here to populate input fields, so the UI
     and the models always agree on defaults.

HOW IT WORKS:
Each section is a plain Python dictionary. Other files import what they need:
    from config import REVERSE_DCF_DEFAULTS
"""

# =============================================================================
# REVERSE DCF — Default assumptions
# =============================================================================
# The Reverse DCF asks: "Given the current stock price, what FCF growth rate
# is the market implicitly expecting?" These defaults populate the UI sliders
# and are used if the user doesn't override them.

REVERSE_DCF_DEFAULTS = {
    # Weighted Average Cost of Capital — the discount rate.
    # 10% is a common starting point for a typical US equity.
    # The UI will let users adjust this per company.
    "wacc": 0.10,

    # Terminal growth rate — the perpetual growth rate after the projection period.
    # Should never exceed long-run GDP growth (~2-3% nominal).
    # Using 2.5% as default — slightly below US nominal GDP growth.
    "terminal_growth_rate": 0.025,

    # Number of years to project before applying the terminal value.
    # 10 years is standard in most DCF models.
    "projection_years": 10,

    # Convergence tolerance for the binary search solver.
    # When the difference between calculated price and actual price is less
    # than this fraction of the actual price, we consider it solved.
    # 0.001 = within 0.1% of the target price.
    "solver_tolerance": 0.001,

    # Maximum iterations for the binary search.
    # Safety valve — prevents infinite loops if something goes wrong.
    "max_iterations": 200,

    # Search bounds for the implied growth rate.
    # The solver looks for a growth rate between these two values.
    # -50% to +60% covers everything from shrinking businesses to hypergrowth.
    "growth_rate_lower_bound": -0.50,
    "growth_rate_upper_bound": 0.60,
}


# =============================================================================
# SENSITIVITY TABLE — Grid ranges for the output matrix
# =============================================================================
# The Reverse DCF outputs a sensitivity table: implied growth across different
# combinations of WACC and price. These define the grid.

SENSITIVITY_DEFAULTS = {
    # How many steps above and below the base WACC to show.
    # 3 steps at 0.5% each means the table spans WACC ± 1.5%.
    "wacc_steps": 3,
    "wacc_step_size": 0.005,  # 0.5 percentage points per step

    # How many steps above and below the current price to show.
    # 3 steps at 5% each means the table spans price ± 15%.
    "price_steps": 3,
    "price_step_pct": 0.05,  # 5% per step
}


# =============================================================================
# DATA FETCHING — yfinance settings
# =============================================================================

DATA_SETTINGS = {
    # How long cached data stays valid before we re-fetch.
    # 3600 seconds = 1 hour. Financial statements don't change intraday,
    # so this is aggressive enough for live use but avoids hammering the API.
    "cache_ttl_seconds": 3600,

    # Where to store cached data files.
    "cache_dir": "data/cache",

    # yfinance sometimes returns incomplete data. If a critical field is
    # missing, we need to decide whether to error out or proceed with
    # what we have. True = raise an error. False = log a warning and continue.
    "strict_mode": False,
}


# =============================================================================
# UI — Streamlit display settings
# =============================================================================

UI_SETTINGS = {
    # Page title shown in the browser tab.
    "page_title": "Scion Finance",

    # Sidebar width isn't directly controllable in Streamlit, but we can
    # set the page layout. "wide" uses the full browser width.
    "layout": "wide",

    # Number formatting — how many decimal places to show.
    "pct_decimals": 2,      # For percentages: 12.34%
    "currency_decimals": 2,  # For dollar amounts: $142.30
    "ratio_decimals": 2,     # For ratios like P/E: 23.45
}

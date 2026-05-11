"""
summary.py — Single-firm valuation summary.

WHY THIS FILE EXISTS:
The UI needs a single function call that says: "Here's everything about this
company's valuation — display it." This module collects the outputs from the
data layer and the valuation model(s) into one structured dict that the
Streamlit UI can render section by section.

This is NOT a PDF report generator — it's an internal data structure. The UI
decides how to display it (layout, formatting, interactivity). If we add PDF
export later, it would read from this same structure.

HOW IT WORKS:
run_reverse_dcf_analysis() is the main entry point. It:
1. Takes the extracted company data (from metrics.py)
2. Takes the user's chosen FCF and assumptions
3. Runs the Reverse DCF solver
4. Builds the sensitivity table
5. Builds the football field range
6. Packages everything into a single dict

The UI calls this ONE function and gets back everything it needs to render
the full analysis page.
"""

import logging
import pandas as pd
from typing import Optional

logger = logging.getLogger("reporting.summary")


def run_reverse_dcf_analysis(
    company_inputs: dict,
    chosen_fcf: float,
    wacc: float,
    terminal_growth_rate: float,
    projection_years: int,
    growth_spread: float = 0.03,
) -> dict:
    """
    Run a complete Reverse DCF analysis and package the results.

    Parameters
    ----------
    company_inputs : dict
        Output from metrics.extract_reverse_dcf_inputs(). Contains:
        ticker, name, currency, current_price, shares_outstanding,
        market_cap, fcf_history, latest_fcf, net_debt, etc.
    chosen_fcf : float
        The FCF the user selected after reviewing the history.
        This is the starting point for the DCF projection.
    wacc : float
        Discount rate chosen by the user, e.g. 0.10 for 10%.
    terminal_growth_rate : float
        Perpetual growth rate after projection period, e.g. 0.025 for 2.5%.
    projection_years : int
        Number of years to project, e.g. 10.
    growth_spread : float
        How many percentage points above/below the implied growth to use
        for the football field range. Default 0.03 = ±3%.

    Returns
    -------
    dict with these sections:

    "company" — basic info:
        ticker, name, currency, current_price, shares_outstanding, market_cap

    "balance_sheet_snapshot" — debt and cash:
        net_debt, total_debt, cash_and_equivalents

    "fcf_data" — what the user saw and chose:
        fcf_history (DataFrame), chosen_fcf, fcf_per_share

    "assumptions" — what went into the model:
        wacc, terminal_growth_rate, projection_years, growth_spread

    "reverse_dcf" — the model output:
        implied_growth_rate, converged, calculated_price, price_error_pct,
        ev_breakdown (dict with enterprise_value, pv_projection, pv_terminal,
        terminal_value, projected_fcfs)

    "sensitivity" — the sensitivity table:
        pd.DataFrame (WACC rows × price columns → implied growth rates)

    "football_field" — range for the chart:
        dict with label, low, mid, high, color

    "warnings" — any data quality issues:
        list of str

    "error" — if the analysis failed entirely:
        str or None
    """
    # Import here to keep the module dependency clear
    from valuation.reverse_dcf import solve_implied_growth, build_sensitivity_table
    from reporting.football_field import reverse_dcf_range

    # --- Unpack company data ---
    ticker = company_inputs.get("ticker", "???")
    name = company_inputs.get("name")
    currency = company_inputs.get("currency", "USD")
    price = company_inputs.get("current_price")
    shares = company_inputs.get("shares_outstanding")
    market_cap = company_inputs.get("market_cap")
    net_debt = company_inputs.get("net_debt")
    warnings = list(company_inputs.get("warnings", []))

    # --- Validate we have enough to run ---
    missing = []
    if price is None:
        missing.append("current price")
    if shares is None:
        missing.append("shares outstanding")
    if net_debt is None:
        missing.append("net debt")

    if missing:
        error_msg = f"Cannot run Reverse DCF — missing: {', '.join(missing)}"
        logger.error(error_msg)
        return _build_result(
            company_inputs=company_inputs,
            chosen_fcf=chosen_fcf,
            wacc=wacc,
            terminal_growth_rate=terminal_growth_rate,
            projection_years=projection_years,
            growth_spread=growth_spread,
            reverse_dcf=None,
            sensitivity=None,
            football_field=None,
            warnings=warnings,
            error=error_msg,
        )

    # --- Run the Reverse DCF solver ---
    logger.info(
        f"Running Reverse DCF for {ticker}: FCF={chosen_fcf:,.0f}, "
        f"price={price:,.2f}, WACC={wacc:.2%}"
    )

    rdcf_result = solve_implied_growth(
        current_fcf=chosen_fcf,
        current_price=price,
        shares_outstanding=shares,
        net_debt=net_debt,
        wacc=wacc,
        terminal_growth_rate=terminal_growth_rate,
        projection_years=projection_years,
    )

    if rdcf_result.get("error"):
        warnings.append(f"Reverse DCF: {rdcf_result['error']}")

    # --- Build sensitivity table ---
    sensitivity = None
    if rdcf_result.get("converged"):
        try:
            sensitivity = build_sensitivity_table(
                current_fcf=chosen_fcf,
                shares_outstanding=shares,
                net_debt=net_debt,
                base_wacc=wacc,
                base_price=price,
                terminal_growth_rate=terminal_growth_rate,
                projection_years=projection_years,
            )
        except Exception as e:
            logger.error(f"Sensitivity table failed: {e}")
            warnings.append(f"Could not build sensitivity table: {e}")

    # --- Build football field range ---
    football_field = None
    if rdcf_result.get("converged") and rdcf_result.get("implied_growth_rate") is not None:
        try:
            football_field = reverse_dcf_range(
                current_fcf=chosen_fcf,
                shares_outstanding=shares,
                net_debt=net_debt,
                wacc=wacc,
                terminal_growth_rate=terminal_growth_rate,
                projection_years=projection_years,
                implied_growth=rdcf_result["implied_growth_rate"],
                growth_spread=growth_spread,
            )
        except Exception as e:
            logger.error(f"Football field range failed: {e}")
            warnings.append(f"Could not build football field range: {e}")

    return _build_result(
        company_inputs=company_inputs,
        chosen_fcf=chosen_fcf,
        wacc=wacc,
        terminal_growth_rate=terminal_growth_rate,
        projection_years=projection_years,
        growth_spread=growth_spread,
        reverse_dcf=rdcf_result,
        sensitivity=sensitivity,
        football_field=football_field,
        warnings=warnings,
        error=None,
    )


def _build_result(
    company_inputs: dict,
    chosen_fcf: float,
    wacc: float,
    terminal_growth_rate: float,
    projection_years: int,
    growth_spread: float,
    reverse_dcf: Optional[dict],
    sensitivity: Optional[pd.DataFrame],
    football_field: Optional[dict],
    warnings: list,
    error: Optional[str],
) -> dict:
    """
    Assemble the final result dict. Separated into its own function so
    both the success path and the error path use the same structure.
    The UI can always expect the same keys regardless of what happened.
    """
    shares = company_inputs.get("shares_outstanding")
    fcf_per_share = None
    if chosen_fcf is not None and shares is not None and shares > 0:
        fcf_per_share = chosen_fcf / shares

    return {
        "company": {
            "ticker": company_inputs.get("ticker"),
            "name": company_inputs.get("name"),
            "currency": company_inputs.get("currency", "USD"),
            "current_price": company_inputs.get("current_price"),
            "shares_outstanding": shares,
            "market_cap": company_inputs.get("market_cap"),
        },
        "balance_sheet_snapshot": {
            "net_debt": company_inputs.get("net_debt"),
            "total_debt": company_inputs.get("total_debt"),
            "cash_and_equivalents": company_inputs.get("cash_and_equivalents"),
        },
        "fcf_data": {
            "fcf_history": company_inputs.get("fcf_history"),
            "chosen_fcf": chosen_fcf,
            "fcf_per_share": fcf_per_share,
        },
        "assumptions": {
            "wacc": wacc,
            "terminal_growth_rate": terminal_growth_rate,
            "projection_years": projection_years,
            "growth_spread": growth_spread,
        },
        "reverse_dcf": reverse_dcf,
        "sensitivity": sensitivity,
        "football_field": football_field,
        "warnings": warnings,
        "error": error,
    }

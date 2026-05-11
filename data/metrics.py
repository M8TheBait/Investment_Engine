"""
metrics.py — Extract and compute financial metrics from raw yfinance data.

WHY THIS FILE EXISTS:
fetcher.py gives us raw DataFrames straight from yfinance. But yfinance's row
labels are inconsistent — "Operating Cash Flow" might appear as:
  - "Operating Cash Flow"
  - "Total Cash From Operating Activities"
  - "Cash Flow From Continuing Operating Activities"

This file handles that messiness. It knows all the possible label variants
and tries each one until it finds a match. The rest of the application never
has to worry about yfinance's naming quirks.

HOW IT WORKS:
Each function takes a DataFrame (cash flow, balance sheet, or income statement)
and returns a specific number or series. If the data isn't available, it returns
None — never raises an exception for missing data.

The helper function _find_row() is the core pattern: give it a DataFrame and a
list of possible row labels, and it returns the first one it finds.
"""

import logging
import pandas as pd
import numpy as np
from typing import Optional

logger = logging.getLogger("data.metrics")


# ============================================================================
# HELPER: Find a row in a yfinance DataFrame
# ============================================================================

def _find_row(df: pd.DataFrame, possible_labels: list[str]) -> Optional[pd.Series]:
    """
    Search a yfinance financial statement DataFrame for a row matching
    any of the given labels.

    Parameters
    ----------
    df : pd.DataFrame
        A financial statement from yfinance. Rows are line items, columns are dates.
    possible_labels : list of str
        Labels to try, in order of preference. Returns the first match.

    Returns
    -------
    pd.Series if found (values are the amounts for each fiscal year),
    None if no matching label exists in the DataFrame.

    WHY THIS EXISTS:
    yfinance pulls data from Yahoo Finance, which doesn't use consistent names
    across all companies. Rather than crashing when a label is missing, we try
    multiple known variants. This is the single most important helper in the
    data layer — almost every metric extraction function uses it.
    """
    if df is None or df.empty:
        return None

    for label in possible_labels:
        if label in df.index:
            return df.loc[label]

    # None of the labels matched — log what we were looking for so we can
    # add new variants if yfinance changes their naming.
    logger.debug(
        f"Could not find any of {possible_labels} in DataFrame. "
        f"Available rows: {list(df.index)}"
    )
    return None


def _latest_value(series: Optional[pd.Series]) -> Optional[float]:
    """
    Extract the most recent (first column) value from a yfinance row.

    yfinance DataFrames have the most recent fiscal year as the FIRST column.
    This helper grabs that value and converts it to a plain Python float.
    Returns None if the series is None or the value is NaN.
    """
    if series is None or series.empty:
        return None

    val = series.iloc[0]

    # numpy NaN check — pandas/yfinance sometimes returns NaN for missing data
    if pd.isna(val):
        return None

    return float(val)


# ============================================================================
# FREE CASH FLOW
# ============================================================================

def get_operating_cash_flow(cash_flow: pd.DataFrame) -> Optional[pd.Series]:
    """
    Extract the Operating Cash Flow row from the cash flow statement.
    Returns the full series (all years), or None if not found.
    """
    return _find_row(cash_flow, [
        "Operating Cash Flow",
        "Total Cash From Operating Activities",
        "Cash Flow From Continuing Operating Activities",
    ])


def get_capital_expenditure(cash_flow: pd.DataFrame) -> Optional[pd.Series]:
    """
    Extract Capital Expenditure from the cash flow statement.
    Returns the full series (all years), or None if not found.

    NOTE: In yfinance, capex is typically reported as a NEGATIVE number
    (it's a cash outflow). Our FCF calculation accounts for this — see get_fcf().
    """
    return _find_row(cash_flow, [
        "Capital Expenditure",
        "Capital Expenditures",
    ])


def get_fcf(cash_flow: pd.DataFrame) -> Optional[pd.Series]:
    """
    Compute Free Cash Flow = Operating Cash Flow + Capital Expenditure.

    Wait — why PLUS? Because yfinance reports capex as a negative number
    (cash going out). So:
        OCF = +50,000,000 (cash coming in)
        CapEx = -10,000,000 (cash going out, stored as negative)
        FCF = 50,000,000 + (-10,000,000) = 40,000,000

    This is equivalent to OCF - |CapEx|, which is the textbook formula.

    Returns the full series (all years) or None if either component is missing.
    """
    ocf = get_operating_cash_flow(cash_flow)
    capex = get_capital_expenditure(cash_flow)

    if ocf is None or capex is None:
        logger.warning("Cannot compute FCF — missing OCF or CapEx")
        return None

    fcf = ocf + capex  # capex is already negative, so this subtracts it
    return fcf


def get_latest_fcf(cash_flow: pd.DataFrame) -> Optional[float]:
    """
    Get the most recent year's Free Cash Flow as a single number.
    Convenience function — use get_fcf_history() if you want all years.
    """
    fcf_series = get_fcf(cash_flow)
    return _latest_value(fcf_series)


def get_fcf_history(cash_flow: pd.DataFrame) -> Optional[pd.DataFrame]:
    """
    Build a table showing OCF, CapEx, FCF, and year-over-year growth rates
    for every available year.

    The growth rates are critical for making informed assumptions in the
    Forward DCF. If historical FCF growth has been 8% per year and you're
    assuming 20%, you should know you're being aggressive.

    Returns
    -------
    pd.DataFrame with columns:
        - "Operating Cash Flow": raw OCF per year
        - "OCF Growth": year-over-year growth in OCF
        - "Capital Expenditure": raw CapEx per year (negative number)
        - "Free Cash Flow": OCF + CapEx
        - "FCF Growth": year-over-year growth in FCF
        - "FCF Margin %": FCF as a percentage of OCF

    Index = fiscal year dates (most recent first).
    The oldest year will show NaN for growth rates (no prior year to compare).
    Returns None if data is unavailable.
    """
    ocf = get_operating_cash_flow(cash_flow)
    capex = get_capital_expenditure(cash_flow)

    if ocf is None:
        logger.warning("Cannot build FCF history — no Operating Cash Flow data")
        return None

    # Start building the table with what we have
    data = {"Operating Cash Flow": ocf}

    # YoY growth for OCF.
    # yfinance returns most recent year first, so we use pct_change(periods=-1)
    # to compare each year to the NEXT row (which is the prior year).
    # Row 0 (2024) vs Row 1 (2023) = (2024 - 2023) / |2023|
    # We use abs() in the denominator so that growth FROM a negative number
    # is calculated correctly (e.g. OCF going from -100 to +200 is +300%).
    ocf_shifted = ocf.shift(-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        ocf_growth = np.where(
            ocf_shifted != 0,
            (ocf - ocf_shifted) / np.abs(ocf_shifted),
            np.nan,
        )
    # Last row (oldest year) has no prior year → NaN
    data["OCF Growth"] = ocf_growth

    if capex is not None:
        data["Capital Expenditure"] = capex
        fcf = ocf + capex  # capex is negative, so this subtracts it
        data["Free Cash Flow"] = fcf

        # YoY growth for FCF — same logic as OCF growth
        fcf_shifted = fcf.shift(-1)
        with np.errstate(divide="ignore", invalid="ignore"):
            fcf_growth = np.where(
                fcf_shifted != 0,
                (fcf - fcf_shifted) / np.abs(fcf_shifted),
                np.nan,
            )
        data["FCF Growth"] = fcf_growth

        # FCF Margin = FCF / OCF
        with np.errstate(divide="ignore", invalid="ignore"):
            margin = np.where(ocf != 0, fcf / ocf, np.nan)
        data["FCF Margin %"] = margin
    else:
        logger.warning("No CapEx data — FCF history will only show OCF")

    history = pd.DataFrame(data)
    return history


# ============================================================================
# NET DEBT
# ============================================================================

def get_total_debt(balance_sheet: pd.DataFrame) -> Optional[float]:
    """
    Extract total debt (most recent year) from the balance sheet.

    Total debt = all interest-bearing liabilities. yfinance may report this
    directly, or we may need to sum long-term and short-term debt.
    """
    # First, try the direct total debt row
    direct = _find_row(balance_sheet, [
        "Total Debt",
        "Total Liabilities Net Minority Interest",
    ])
    if direct is not None:
        val = _latest_value(direct)
        if val is not None:
            return val

    # Fallback: sum long-term debt + current debt
    lt_debt = _latest_value(_find_row(balance_sheet, [
        "Long Term Debt",
        "Long Term Debt And Capital Lease Obligation",
    ]))
    st_debt = _latest_value(_find_row(balance_sheet, [
        "Current Debt",
        "Current Debt And Capital Lease Obligation",
        "Short Long Term Debt",
    ]))

    if lt_debt is None and st_debt is None:
        logger.warning("Cannot find any debt figures on balance sheet")
        return None

    # If one component is missing, treat it as zero (the company may
    # genuinely have no short-term debt, for example)
    return (lt_debt or 0) + (st_debt or 0)


def get_cash_and_equivalents(balance_sheet: pd.DataFrame) -> Optional[float]:
    """
    Extract cash and short-term investments (most recent year).
    This gets subtracted from total debt to compute net debt.
    """
    row = _find_row(balance_sheet, [
        "Cash And Cash Equivalents",
        "Cash Cash Equivalents And Short Term Investments",
        "Cash Financial",
        "Cash And Short Term Investments",
    ])
    return _latest_value(row)


def get_net_debt(balance_sheet: pd.DataFrame) -> Optional[float]:
    """
    Net Debt = Total Debt - Cash & Equivalents.

    This tells you how much debt remains after using all available cash to pay
    it down. A NEGATIVE net debt means the company has more cash than debt —
    common for big tech companies like Apple or Google.

    Used in valuation to bridge between Enterprise Value and Equity Value:
        Equity Value = Enterprise Value - Net Debt
        Price per Share = Equity Value / Shares Outstanding
    """
    debt = get_total_debt(balance_sheet)
    cash = get_cash_and_equivalents(balance_sheet)

    if debt is None and cash is None:
        logger.warning("Cannot compute net debt — missing both debt and cash")
        return None

    net = (debt or 0) - (cash or 0)
    logger.info(f"Net debt: {net:,.0f} (debt={debt}, cash={cash})")
    return net


# ============================================================================
# BALANCE SHEET — additional items for NAV / book value analysis
# ============================================================================

def get_total_assets(balance_sheet: pd.DataFrame) -> Optional[float]:
    """
    Extract total assets (most recent year) from the balance sheet.
    Used in the book value NAV as the gross asset base.
    """
    row = _find_row(balance_sheet, [
        "Total Assets",
    ])
    return _latest_value(row)


def get_total_liabilities(balance_sheet: pd.DataFrame) -> Optional[float]:
    """
    Extract total liabilities (most recent year) from the balance sheet.
    Book equity = Total Assets - Total Liabilities.
    """
    row = _find_row(balance_sheet, [
        "Total Liabilities Net Minority Interest",
        "Total Liab",
    ])
    return _latest_value(row)


def get_intangible_assets(balance_sheet: pd.DataFrame) -> Optional[float]:
    """
    Extract goodwill + other intangible assets from the balance sheet.

    Tangible Book Value = Total Assets - Intangible Assets - Total Liabilities.
    This is a stricter floor valuation — intangibles (goodwill, patents, brand
    value) can be impaired or written down, so tangible book strips them out.
    """
    goodwill = _latest_value(_find_row(balance_sheet, [
        "Goodwill",
        "Goodwill And Other Intangible Assets",
    ]))
    other_intangibles = _latest_value(_find_row(balance_sheet, [
        "Other Intangible Assets",
        "Net Intangible Assets",  # sometimes reported as a single line
    ]))

    # If we found the combined "Goodwill And Other Intangible Assets", that's
    # already the total — don't double-count
    if goodwill is not None and other_intangibles is not None:
        # Check if they're reported separately or as one combined line
        combined = _latest_value(_find_row(balance_sheet, [
            "Goodwill And Other Intangible Assets",
        ]))
        if combined is not None:
            return combined  # Already the total
        return goodwill + other_intangibles
    elif goodwill is not None:
        return goodwill
    elif other_intangibles is not None:
        return other_intangibles

    return None


# ============================================================================
# WACC CALCULATION
# ============================================================================
# WACC = (E/V × Re) + (D/V × Rd × (1 - Tc))
#
# Where:
#   E = Market value of equity (market cap)
#   D = Market value of debt (total debt from balance sheet)
#   V = E + D (total firm value)
#   Re = Cost of equity (estimated via CAPM)
#   Rd = Cost of debt (interest expense / total debt)
#   Tc = Corporate tax rate
#
# Cost of equity via CAPM:
#   Re = Risk-Free Rate + Beta × Equity Risk Premium
#
# The user provides the risk-free rate and equity risk premium because
# these are market-level assumptions, not company-specific data.

def get_interest_expense(income_stmt: pd.DataFrame) -> Optional[float]:
    """
    Extract the most recent year's interest expense from the income statement.

    Used to estimate the cost of debt: Rd = Interest Expense / Total Debt.

    NOTE: yfinance typically reports interest expense as a POSITIVE number
    (even though it's a cost). Some sources report it as negative. We take
    the absolute value to be safe.
    """
    row = _find_row(income_stmt, [
        "Interest Expense",
        "Interest Expense Non Operating",
        "Net Interest Income",
        "Interest And Debt Expense",
    ])
    val = _latest_value(row)
    if val is not None:
        return abs(val)  # Always positive — it's a cost
    return None


def get_effective_tax_rate(income_stmt: pd.DataFrame) -> Optional[float]:
    """
    Compute effective tax rate = Tax Provision / Pre-Tax Income.

    This is the actual tax rate the company paid, not the statutory rate.
    Companies often pay less than the statutory rate due to deductions,
    credits, and international tax structures.

    Returns a decimal (e.g. 0.21 for 21%), or None if data is missing.
    """
    tax = _latest_value(_find_row(income_stmt, [
        "Tax Provision",
        "Income Tax Expense",
        "Tax Effect Of Unusual Items",
    ]))
    pretax = _latest_value(_find_row(income_stmt, [
        "Pretax Income",
        "Income Before Tax",
        "EBIT",
    ]))

    if tax is None or pretax is None:
        logger.warning("Cannot compute effective tax rate — missing tax or pre-tax income")
        return None

    if pretax == 0:
        logger.warning("Pre-tax income is zero — cannot compute tax rate")
        return None

    rate = abs(tax) / abs(pretax)

    # Sanity check — tax rates above 50% or negative are likely data errors
    if rate > 0.50:
        logger.warning(f"Effective tax rate looks unusually high: {rate:.1%}")
    if rate < 0:
        logger.warning(f"Effective tax rate is negative: {rate:.1%}")

    return rate


def calculate_wacc(
    market_cap: float,
    total_debt: float,
    beta: float,
    risk_free_rate: float,
    equity_risk_premium: float,
    interest_expense: float,
    tax_rate: float,
) -> dict:
    """
    Calculate WACC from its components.

    Parameters
    ----------
    market_cap : float
        Market value of equity (E).
    total_debt : float
        Market value of debt (D). We use book value as a proxy since
        market value of debt is rarely available for most companies.
    beta : float
        Stock's beta (volatility relative to market).
    risk_free_rate : float
        Current risk-free rate, e.g. 0.04 for 4% (10-year treasury yield).
    equity_risk_premium : float
        Expected market return above risk-free rate, e.g. 0.055 for 5.5%.
    interest_expense : float
        Annual interest expense (from income statement).
    tax_rate : float
        Effective corporate tax rate, e.g. 0.21 for 21%.

    Returns
    -------
    dict with:
        - "wacc": float — the calculated WACC (e.g. 0.0875 for 8.75%)
        - "cost_of_equity": float — Re from CAPM
        - "cost_of_debt_pretax": float — Rd before tax shield
        - "cost_of_debt_aftertax": float — Rd × (1 - Tc)
        - "equity_weight": float — E/V
        - "debt_weight": float — D/V
        - "total_firm_value": float — V = E + D
        - "components": dict — breakdown for display
    """
    # --- Cost of Equity via CAPM ---
    # Re = Risk-Free Rate + Beta × Equity Risk Premium
    cost_of_equity = risk_free_rate + beta * equity_risk_premium

    # --- Cost of Debt ---
    # Rd = Interest Expense / Total Debt
    # This is a rough estimate. Ideally you'd use yield to maturity on
    # outstanding bonds, but that data isn't freely available for most companies.
    if total_debt > 0:
        cost_of_debt_pretax = interest_expense / total_debt
    else:
        cost_of_debt_pretax = 0.0

    cost_of_debt_aftertax = cost_of_debt_pretax * (1 - tax_rate)

    # --- Capital Structure Weights ---
    total_value = market_cap + total_debt  # V = E + D
    equity_weight = market_cap / total_value if total_value > 0 else 1.0
    debt_weight = total_debt / total_value if total_value > 0 else 0.0

    # --- WACC ---
    wacc = (equity_weight * cost_of_equity) + (debt_weight * cost_of_debt_aftertax)

    logger.info(
        f"WACC calculated: {wacc:.2%} "
        f"(Re={cost_of_equity:.2%}, Rd={cost_of_debt_pretax:.2%}, "
        f"Tc={tax_rate:.1%}, E/V={equity_weight:.1%}, D/V={debt_weight:.1%})"
    )

    return {
        "wacc": wacc,
        "cost_of_equity": cost_of_equity,
        "cost_of_debt_pretax": cost_of_debt_pretax,
        "cost_of_debt_aftertax": cost_of_debt_aftertax,
        "equity_weight": equity_weight,
        "debt_weight": debt_weight,
        "total_firm_value": total_value,
    }


# ============================================================================
# SUMMARY: Package everything the Reverse DCF needs
# ============================================================================

def extract_reverse_dcf_inputs(company_data: dict) -> dict:
    """
    Take the raw dict from fetcher.fetch_company_data() and extract
    everything the Reverse DCF model and the UI need.

    DESIGN PHILOSOPHY:
    This function does NOT decide which FCF to use — the user does.
    It provides the full FCF history (all available years with OCF, CapEx,
    and FCF broken out) so the user can inspect the data and pick the FCF
    they think is most representative. Maybe last year had a one-time charge.
    Maybe two years ago is more normal. That's a judgment call only a human
    should make.

    Parameters
    ----------
    company_data : dict
        Output from fetcher.fetch_company_data().

    Returns
    -------
    dict with keys:
        - "ticker": str
        - "name": str or None
        - "currency": str or None
        - "current_price": float or None
        - "shares_outstanding": float or None
        - "market_cap": float or None
        - "fcf_history": pd.DataFrame or None — OCF, CapEx, FCF for all years
        - "latest_fcf": float or None — most recent annual FCF (as a suggestion)
        - "net_debt": float or None
        - "total_debt": float or None
        - "cash_and_equivalents": float or None
        - "warnings": list of str — data quality issues (never blocks the model)
    """
    warnings = []

    # --- Price and shares (straight from fetcher) ---
    price = company_data.get("current_price")
    shares = company_data.get("shares_outstanding")
    market_cap = company_data.get("market_cap")

    if price is None:
        warnings.append("Current price not available")
    if shares is None:
        warnings.append("Shares outstanding not available")

    # --- FCF history (all years, with components) ---
    cf = company_data.get("cash_flow")
    fcf_history = get_fcf_history(cf) if cf is not None else None
    latest_fcf = get_latest_fcf(cf) if cf is not None else None

    if fcf_history is None:
        warnings.append("Cash flow data not available — cannot compute FCF")
    elif latest_fcf is not None and latest_fcf <= 0:
        # Not a blocker — just a heads-up. The user sees the history and decides.
        warnings.append(
            f"Most recent FCF is negative ({latest_fcf:,.0f}). "
            f"Check the history — an earlier year may be more representative."
        )

    # --- Net debt (from balance sheet) ---
    bs = company_data.get("balance_sheet")
    net_debt = get_net_debt(bs) if bs is not None else None
    total_debt = get_total_debt(bs) if bs is not None else None
    cash = get_cash_and_equivalents(bs) if bs is not None else None

    # --- Balance sheet items for NAV / book value ---
    total_assets = get_total_assets(bs) if bs is not None else None
    total_liabilities = get_total_liabilities(bs) if bs is not None else None
    intangible_assets = get_intangible_assets(bs) if bs is not None else None

    if net_debt is None:
        warnings.append("Net debt could not be computed — missing balance sheet data")

    # --- WACC ingredients (for the auto-calculator) ---
    beta = company_data.get("beta")
    if beta is None:
        warnings.append("Beta not available — WACC auto-calculation will need manual beta input")

    inc = company_data.get("income_stmt")
    interest_expense = get_interest_expense(inc) if inc is not None else None
    effective_tax_rate = get_effective_tax_rate(inc) if inc is not None else None

    if interest_expense is None:
        warnings.append("Interest expense not found — cost of debt will need manual input")
    if effective_tax_rate is None:
        warnings.append("Could not compute effective tax rate — will need manual input")

    if warnings:
        logger.warning(f"Warnings for {company_data.get('ticker')}: {warnings}")

    return {
        "ticker": company_data.get("ticker"),
        "name": company_data.get("name"),
        "currency": company_data.get("currency"),
        "current_price": price,
        "shares_outstanding": shares,
        "market_cap": market_cap,
        "fcf_history": fcf_history,
        "latest_fcf": latest_fcf,
        "net_debt": net_debt,
        "total_debt": total_debt,
        "cash_and_equivalents": cash,
        "total_assets": total_assets,
        "total_liabilities": total_liabilities,
        "intangible_assets": intangible_assets,
        "beta": beta,
        "interest_expense": interest_expense,
        "effective_tax_rate": effective_tax_rate,
        "warnings": warnings,
    }
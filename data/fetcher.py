"""
fetcher.py — All data retrieval from yfinance lives here.

WHY THIS FILE EXISTS:
This is the ONLY file in the project that imports yfinance or talks to any
external API. Every other module calls functions in this file to get data.
This isolation means:
  1. If yfinance breaks or gets replaced, you only rewrite this one file.
  2. Error handling for API failures is centralized here.
  3. Caching logic lives in one place.

HOW IT WORKS:
The main function is fetch_company_data(ticker). It returns a plain Python
dictionary with everything the valuation models need. The dictionary has a
predictable structure — if a field is missing from yfinance, it shows up
as None rather than being absent, so downstream code can check explicitly.

WHAT YFINANCE GIVES US:
  - ticker.info: a big dict with company metadata, current price, shares, etc.
  - ticker.cashflow: cash flow statement (annual, last 4 years typically)
  - ticker.balance_sheet: balance sheet (annual, last 4 years typically)
  - ticker.financials: income statement (annual, last 4 years typically)
Each financial statement is a pandas DataFrame where:
  - Rows = line items (e.g. "Operating Cash Flow", "Capital Expenditure")
  - Columns = dates (most recent fiscal year first)
"""

import logging
import yfinance as yf
import pandas as pd
from typing import Optional

# ============================================================================
# LOGGING SETUP
# ============================================================================
# We create a logger specific to this module. When something goes wrong with
# data fetching, the log entries will be tagged with "data.fetcher" so you
# know exactly where the problem originated.
logger = logging.getLogger("data.fetcher")


def fetch_company_data(ticker_symbol: str) -> dict:
    """
    Fetch all data needed for valuation models from yfinance.

    Parameters
    ----------
    ticker_symbol : str
        The stock ticker, e.g. "AAPL", "VOLV-B.ST", "MSFT".

    Returns
    -------
    dict with these keys:
        - "ticker": str — the ticker symbol (echoed back for reference)
        - "name": str or None — company name
        - "currency": str or None — currency the stock trades in (e.g. "USD", "SEK")
        - "sector": str or None — sector classification
        - "industry": str or None — industry classification
        - "current_price": float or None — latest stock price
        - "shares_outstanding": int or None — total shares outstanding
        - "market_cap": float or None — market capitalization
        - "cash_flow": pd.DataFrame or None — cash flow statement (annual)
        - "balance_sheet": pd.DataFrame or None — balance sheet (annual)
        - "income_stmt": pd.DataFrame or None — income statement (annual)
        - "error": str or None — if something went wrong, this explains what

    If the ticker is invalid or yfinance fails entirely, "error" will be set
    and most other fields will be None. Always check "error" first.
    """

    # Start with a result dict where every field has a safe default.
    # This way, even if fetching partially fails, the caller always gets
    # a dict with the same keys — no KeyError surprises downstream.
    result = {
        "ticker": ticker_symbol.upper().strip(),
        "name": None,
        "currency": None,
        "sector": None,
        "industry": None,
        "current_price": None,
        "shares_outstanding": None,
        "market_cap": None,
        "beta": None,
        "cash_flow": None,
        "balance_sheet": None,
        "income_stmt": None,
        "error": None,
    }

    # ------------------------------------------------------------------
    # STEP 1: Create the yfinance Ticker object
    # ------------------------------------------------------------------
    # This doesn't actually fetch anything yet — it just sets up the object.
    # The real API calls happen when we access .info, .cashflow, etc.
    try:
        yf_ticker = yf.Ticker(ticker_symbol)
    except Exception as e:
        logger.error(f"Failed to create yfinance Ticker for '{ticker_symbol}': {e}")
        result["error"] = f"Invalid ticker or yfinance error: {e}"
        return result

    # ------------------------------------------------------------------
    # STEP 2: Fetch company info (price, name, shares, etc.)
    # ------------------------------------------------------------------
    # ticker.info is a dict with 100+ fields. We only extract what we need.
    # This is the most likely place for things to go wrong — if the ticker
    # doesn't exist, yfinance may return an empty dict or raise an exception.
    try:
        info = yf_ticker.info

        # yfinance returns an empty dict or a dict with just {'trailingPegRatio': None}
        # for invalid tickers. We check for a reliable field to confirm validity.
        if not info or "shortName" not in info:
            logger.warning(f"Ticker '{ticker_symbol}' returned no info — likely invalid.")
            result["error"] = f"Ticker '{ticker_symbol}' not found. Check the symbol and try again."
            return result

        result["name"] = info.get("shortName")
        result["currency"] = info.get("currency")
        result["sector"] = info.get("sector")
        result["industry"] = info.get("industry")
        result["current_price"] = info.get("currentPrice") or info.get("regularMarketPrice")
        result["shares_outstanding"] = info.get("sharesOutstanding")
        result["market_cap"] = info.get("marketCap")

        # Beta measures the stock's volatility relative to the overall market.
        # A beta of 1.0 means the stock moves with the market. > 1.0 means
        # more volatile, < 1.0 means less volatile. Used in CAPM to estimate
        # cost of equity: Re = Risk-Free Rate + Beta × Equity Risk Premium.
        result["beta"] = info.get("beta")

        logger.info(
            f"Fetched info for {ticker_symbol}: "
            f"{result['name']}, price={result['current_price']}, "
            f"shares={result['shares_outstanding']}"
        )

    except Exception as e:
        logger.error(f"Failed to fetch info for '{ticker_symbol}': {e}")
        result["error"] = f"Could not fetch company info: {e}"
        return result

    # ------------------------------------------------------------------
    # STEP 3: Fetch financial statements
    # ------------------------------------------------------------------
    # Each statement is a pandas DataFrame. yfinance returns annual data
    # by default, with the most recent fiscal year as the first column.
    #
    # Common gotcha: yfinance uses DIFFERENT row labels depending on the
    # company and data availability. For example, "Capital Expenditure"
    # might appear as "Capital Expenditure" or "CapitalExpenditure".
    # We handle this in metrics.py, not here — fetcher.py just grabs
    # the raw DataFrames.

    # --- Cash Flow Statement ---
    try:
        cf = yf_ticker.cashflow
        if cf is not None and not cf.empty:
            result["cash_flow"] = cf
            logger.info(f"Cash flow: {cf.shape[1]} years of data")
        else:
            logger.warning(f"No cash flow data for '{ticker_symbol}'")
    except Exception as e:
        logger.error(f"Failed to fetch cash flow for '{ticker_symbol}': {e}")

    # --- Balance Sheet ---
    try:
        bs = yf_ticker.balance_sheet
        if bs is not None and not bs.empty:
            result["balance_sheet"] = bs
            logger.info(f"Balance sheet: {bs.shape[1]} years of data")
        else:
            logger.warning(f"No balance sheet data for '{ticker_symbol}'")
    except Exception as e:
        logger.error(f"Failed to fetch balance sheet for '{ticker_symbol}': {e}")

    # --- Income Statement ---
    try:
        inc = yf_ticker.financials
        if inc is not None and not inc.empty:
            result["income_stmt"] = inc
            logger.info(f"Income statement: {inc.shape[1]} years of data")
        else:
            logger.warning(f"No income statement data for '{ticker_symbol}'")
    except Exception as e:
        logger.error(f"Failed to fetch income statement for '{ticker_symbol}': {e}")

    return result


def validate_ticker(ticker_symbol: str) -> bool:
    """
    Quick check: does this ticker exist in yfinance?

    This is a lighter call than fetch_company_data — useful for search/autocomplete
    in the UI where you just want to know if a symbol is valid without pulling
    all the financial statements.

    Returns True if the ticker appears to be valid, False otherwise.
    """
    try:
        info = yf.Ticker(ticker_symbol).info
        # A valid ticker will have at least a shortName
        return bool(info and info.get("shortName"))
    except Exception:
        return False


def search_tickers(query: str, max_results: int = 8) -> list[dict]:
    """
    Search for tickers matching a company name or partial symbol.

    Parameters
    ----------
    query : str
        Search term, e.g. "Apple" or "VOL".
    max_results : int
        Maximum number of results to return.

    Returns
    -------
    list of dicts, each with keys: "symbol", "name", "exchange"
    Empty list if nothing found or search fails.

    NOTE: yfinance's search functionality is limited and can be unreliable.
    This uses the yfinance search endpoint which may not always work.
    If it fails, the UI should let users type ticker symbols directly.
    """
    try:
        # yfinance has a search function that queries Yahoo Finance's search API
        results = yf.Search(query)

        # results.quotes is a list of dicts with quote info
        quotes = results.quotes if hasattr(results, "quotes") else []

        output = []
        for q in quotes[:max_results]:
            output.append({
                "symbol": q.get("symbol", ""),
                "name": q.get("shortname") or q.get("longname", "Unknown"),
                "exchange": q.get("exchange", ""),
            })

        logger.info(f"Search '{query}' returned {len(output)} results")
        return output

    except Exception as e:
        logger.warning(f"Ticker search failed for '{query}': {e}")
        return []

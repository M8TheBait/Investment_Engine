"""
ticker_search.py — Yahoo Finance ticker autocomplete for the Streamlit UI.

Used by both the main Stock Analysis page and the Financial Statements page.
Wraps Yahoo's undocumented autocomplete endpoint and presents results through
the streamlit-searchbox component as a typeahead dropdown.

WHY A SEPARATE FILE:
Both pages need the same searchbox. Putting the helper here keeps the
search logic in one place — change Yahoo's URL or the result formatting
once and both pages update.

DEPENDENCIES:
- streamlit-searchbox (added to requirements.txt)
- requests (already a transitive dep of yfinance)

PLACE THIS FILE AT: ui/ticker_search.py
"""

import requests
import streamlit as st
from streamlit_searchbox import st_searchbox


# Yahoo's autocomplete endpoint. This is the same one their own search bar
# uses on finance.yahoo.com. It's undocumented, so wrap every call in
# try/except — if Yahoo changes the URL or response shape, the searchbox
# falls back to "type the symbol manually" rather than crashing the page.
_SEARCH_URL = "https://query2.finance.yahoo.com/v1/finance/search"
_HEADERS = {"User-Agent": "Mozilla/5.0"}


@st.cache_data(ttl=300, show_spinner=False)
def _query_yahoo(searchterm: str) -> list[tuple[str, str]]:
    """
    Call Yahoo's autocomplete and return [(label, symbol), ...].

    Cached for 5 minutes — Streamlit reruns the search function on every
    keystroke, so without caching every character would hit the network.
    Returns an empty list on any failure; never raises.
    """
    if not searchterm or not searchterm.strip():
        return []

    try:
        params = {"q": searchterm, "quotesCount": 8, "newsCount": 0}
        resp = requests.get(_SEARCH_URL, params=params, headers=_HEADERS, timeout=3)
        if resp.status_code != 200:
            return []
        quotes = resp.json().get("quotes", [])
    except Exception:
        return []

    results = []
    for q in quotes:
        symbol = q.get("symbol")
        if not symbol:
            continue
        name = q.get("longname") or q.get("shortname") or ""
        exch = q.get("exchDisp") or q.get("exchange") or ""

        # Build a readable label: "AAPL — Apple Inc. (NASDAQ)"
        label = symbol
        if name:
            label += f" — {name}"
        if exch:
            label += f" ({exch})"

        results.append((label, symbol))

    return results


def _search(searchterm: str):
    """Adapter matching streamlit-searchbox's search_function signature."""
    return _query_yahoo(searchterm)


def ticker_searchbox(key: str = "ticker_searchbox", label: str = "Ticker symbol"):
    """
    Render the ticker search box.

    Returns the selected ticker symbol (e.g. "AAPL") once the user picks
    a suggestion, or the typed string if they hit submit without picking.
    Returns None until the user has interacted with it.

    Parameters
    ----------
    key : str
        Streamlit widget key. Each instance on a page must have a unique key.
    label : str
        Label shown above the search box.
    """
    return st_searchbox(
        _search,
        placeholder="Type a company name or ticker (e.g. Apple, AAPL, VOLV-B.ST)",
        label=label,
        # If the user types a ticker that doesn't appear in suggestions
        # (rare but possible for obscure listings), fall back to using
        # the typed string as the value rather than blocking submission.
        default_use_searchterm=True,
        clear_on_submit=False,
        key=key,
    )

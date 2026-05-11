# Scion Finance — Investment Engine

A Streamlit app for stock valuation (Reverse DCF, Forward DCF, financial statements viewer) backed by yfinance data.

## Project layout

```
investment_engine/
├── main.py                 # Convenience launcher (runs streamlit)
├── config.py               # Central assumption defaults
├── requirements.txt
├── data/
│   ├── fetcher.py          # yfinance wrapper — all external I/O lives here
│   └── metrics.py          # FCF / net debt / margin extraction from raw statements
├── valuation/
│   ├── reverse_dcf.py      # Solve for implied growth given current price
│   └── forward_dcf.py      # Two-stage DCF, price from growth assumptions
├── reporting/
│   ├── summary.py          # Bundles model output into a single dict for the UI
│   └── football_field.py   # Matplotlib valuation-range chart
└── ui/
    ├── Stock_Analysis.py   # Main Streamlit page
    ├── ticker_search.py    # Yahoo Finance autocomplete widget
    └── pages/
        └── 01_Financial_Statements.py   # Statements viewer (auto-added to sidebar by Streamlit)
```

## Setup in PyCharm

1. **Open the folder**: `File → Open…` and select `investment_engine/`. Choose "Trust Project" if prompted.
2. **Create a virtual environment**:
   - `File → Settings → Project → Python Interpreter → Add Interpreter → Add Local Interpreter`
   - Pick "Virtualenv Environment", set base interpreter to Python 3.10+, leave location at the default (`.venv` inside the project).
3. **Install dependencies**: open the PyCharm terminal (Alt+F12) and run:
   ```
   pip install -r requirements.txt
   ```
4. **Mark the project root as Sources Root** (this is what makes `from data.fetcher import …` resolve):
   - Right-click the `investment_engine` folder in the project tree → `Mark Directory as → Sources Root`. The folder will turn blue.

## Running the app

Streamlit apps must be launched with `streamlit run`, not the green ▶ button. Two options:

**Option A — terminal (simplest):**
```
streamlit run ui/Stock_Analysis.py
```

**Option B — PyCharm run configuration:**
1. `Run → Edit Configurations… → + → Python`
2. Set:
   - **Script path**: leave blank, switch to **Module name** and enter `streamlit`
   - **Parameters**: `run ui/Stock_Analysis.py`
   - **Working directory**: the project root
   - **Python interpreter**: the `.venv` you created
3. Save. The ▶ button now launches Streamlit.

`main.py` does the same thing as Option A — it's just a wrapper around `streamlit run ui/Stock_Analysis.py` if you want to launch from `python main.py`.

## Notes

- `Stock_Analysis.py` and `pages/01_Financial_Statements.py` both prepend the project root to `sys.path` at import time, so absolute imports like `from data.fetcher import …` work regardless of where Streamlit is launched from. Marking the directory as Sources Root in PyCharm is for the IDE's resolver (autocomplete, jump-to-definition); the runtime sys.path injection handles the actual execution.
- yfinance hits Yahoo's public endpoints — no API key needed, but Yahoo will rate-limit you if you hammer it.
- The `01_` prefix on the Financial Statements page is intentional: Streamlit uses leading numbers to order pages in the sidebar.

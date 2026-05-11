"""
main.py — Entry point for Scion Finance.

HOW TO RUN:
Open a terminal, navigate to the investment_engine folder, and run:

    streamlit run ui/stock_analysis.py

This launches the Streamlit server and opens the app in your default browser.
The app runs locally on your machine — no data leaves your computer except
the yfinance API calls to Yahoo Finance.

Alternatively, from anywhere:

    streamlit run /path/to/investment_engine/ui/stock_analysis.py

WHY NOT 'python main.py'?
Streamlit apps need to be launched with the 'streamlit run' command, not
with 'python'. This is because Streamlit manages its own server, hot-reloading,
and widget state. Running 'python ui/app.py' would just execute the script
once and exit — there would be no web interface.

This main.py file exists as a convenience and for documentation. If you
want to use the valuation models without the UI (e.g. in a Jupyter notebook
or another script), you can import them directly:

    from data.fetcher import fetch_company_data
    from data.metrics import extract_reverse_dcf_inputs
    from valuation.reverse_dcf import solve_implied_growth
"""

import subprocess
import sys
import os


def main():
    """Launch the Streamlit app."""
    # Get the path to app.py relative to this file
    app_path = os.path.join(os.path.dirname(__file__), "ui", "Stock_Analysis.py")

    print("Starting Scion Finance...")
    print(f"Running: streamlit run {app_path}")
    print("The app will open in your browser. Press Ctrl+C to stop.\n")

    subprocess.run([sys.executable, "-m", "streamlit", "run", app_path])


if __name__ == "__main__":
    main()
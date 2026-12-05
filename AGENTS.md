# Repository guidance

This project is for offline research only. Never add live trading, broker connectivity, or order submission without a separate explicit request. Do not fabricate market data, silently fill gaps, change requested intervals, or report synthetic data as historical evidence. Keep strategy decisions separate from market data access and execution. Record assumptions and limitations and add focused tests for changes that affect timing, financial accounting, and data validation. Run `python -m unittest discover -s tests -v` before handing back changes.

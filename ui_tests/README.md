# UI tests (screen walk-through)

Written by the Cursor agent on 25 Dec 2026 for a full test of the screens; kept for reuse.
They drive headless Google Chrome through Summary, Portfolio and Analyze, take screenshots and
note console errors, failed requests and layout overflow. They only look and switch views.

They follow the screens as they were on 25 Dec (button names, sample stocks), so expect to adjust
some steps after UI changes.

## Run

1. Start the app (`python3 start.py`): screens on http://127.0.0.1:5173.
2. Log in, open the browser console and run `copy(localStorage.getItem('pa_token'))`.
3. In a terminal, from the project folder:

       read -rs AN_UI_TOKEN && export AN_UI_TOKEN      # paste the token, press Enter
       backend/.venv/bin/python ui_tests/test_summary.py

Screenshots and reports go to `ui_tests/output/` (not in git; it can be deleted any time).
Scripts: `test_summary`, `test_summary_controls`, `test_portfolio`, `test_analyze_part1`,
`test_analyze_part2`, `test_followup`. `cdp_client.py` is the shared browser helper.

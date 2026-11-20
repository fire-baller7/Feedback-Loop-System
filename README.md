# FundED Futures local feedback demo

The demo seeds Juniper Ridge Demonstration School, one synthetic survey period and one frozen English questionnaire, `2.0-structured-demo`. It uses the proposed wording for Q01–Q17 from sections 12–13 of the Strategy and Pilot Blueprint. Q18 and Q19 are disabled in the questionnaire registry and rejected by the API. Use made-up answers throughout.

## Requirements

Use Windows PowerShell, Python 3.11 or later and a current browser such as Edge or Chrome. Run `py --version` to check the Python installation. Python supplies the HTTP server, SQLite driver and test runner. The demo runs on `127.0.0.1` with no additional package installation, API keys or environment variables.

## Run and verify

In PowerShell, from the project folder, run the automated tests and start the local server.

```powershell
Set-Location 'C:\Users\PC\Documents\Feedback Loop System'
py -m unittest -v test_submission
py app.py init
py app.py serve
```

Leave the server running. In a second PowerShell window, issue an invitation.

```powershell
Set-Location 'C:\Users\PC\Documents\Feedback Loop System'
py app.py status
$invite = py app.py invite
Start-Process $invite
```

1. Select **Yes, continue**. Choose a synthetic answer, for example **4 — Agree** for the first question. Leave any other questions blank or select up to three priorities.
2. Continue through both question screens, review the answers and select **Submit answers**. The receipt appears after SQLite commits.
3. Run `py app.py status` again. Compared with the first status check, `submissions` and `consumed_invitations` each increase by one and `answers` increases by 17. SQLite records skipped items explicitly. Reopen `$invite` with `Start-Process $invite` to see the used-invitation message.
4. Stop the server with **Ctrl+C** in the first window.

The automated tests use temporary databases. They verify that invalid payloads save zero submissions and zero answers and leave the invitation available. A valid submission returns `201`. Sending the same token, idempotency key and payload again returns `200` with the original receipt and a submission count of one. The suite also checks concurrency, rollback and retry after the window closes.

## Phase 2A administrator dashboard

From the same project folder, run these commands in PowerShell. Use a separate database for the dashboard demo so the synthetic data stays separate from your Phase 1 submissions. Each `admin-user` command prompts twice for a password of 15 to 128 characters.

```powershell
py -m unittest discover -v
py app.py --db demo-data/dashboard.sqlite3 init
py app.py --db demo-data/dashboard.sqlite3 seed-dashboard
py app.py --db demo-data/dashboard.sqlite3 admin-user demo-admin --school acacia-demo --school baobab-demo
py app.py --db demo-data/dashboard.sqlite3 admin-user acacia-admin --school acacia-demo
py app.py --db demo-data/dashboard.sqlite3 serve --port 8001
```

1. Open [http://127.0.0.1:8001/admin](http://127.0.0.1:8001/admin) in Edge or Chrome and sign in as **demo-admin** with the password you chose.
2. Select **Acacia Demonstration School**. Expect **30 total submissions** and **20 submissions with valid answers**. Q01 displays **4.00 / 5** from **20 valid ratings**. Q02 is hidden because only eight respondents gave numeric ratings.
3. Select **Baobab Demonstration School**. The period falls below the minimum of 10, so the dashboard hides all counts and charts.
4. Sign out and sign in as **acacia-admin**. The school selector lists only Acacia. The automated tests also verify that a direct report request for an unassigned school returns `404`.
5. Narrow the browser window to check that the filters, summary cards and rating charts stack. Sign out to return to the login screen. Press **Ctrl+C** in PowerShell to stop the server.

### Dashboard settings

- Each report covers one school and one survey period. Total submissions counts accepted records. A submission counts as valid when at least one numeric rating or a recorded priority selection is present. Question means use only numeric ratings.
- The default privacy minimum is 10. Set a different value with `serve --privacy-minimum 12`. The API withholds small periods and hides counts or ratings when publishing them could reveal a nonempty group below the minimum by subtraction. Keep the threshold stable when comparing reports. Open-period reports reflect accepted submissions as they arrive.
- For the existing Phase 1 database, run `py app.py init` once to add the administrator tables, then `py app.py admin-user juniper-admin --school juniper-ridge-demo` and `py app.py serve`. Open [http://127.0.0.1:8000/admin](http://127.0.0.1:8000/admin). The same privacy minimum applies to existing submissions.
- Repeat `--school` to grant multiple schools. Running `admin-user` again for an existing username replaces its school grants and password and expires all of its sessions.
- The application binds to `127.0.0.1` for local use. Login uses salted password hashes, server-side sessions with an eight-hour expiry, and a sign-in attempt limit. Use the printed address so browser requests and the login cookie use the same origin.

## Local settings

- The default database is `demo-data/feedback.sqlite3`. `init` preserves existing demo records. For a clean run, use `py app.py --db demo-data/fresh.sqlite3 init` and put the same `--db demo-data/fresh.sqlite3` before `serve`, `status` and `invite`.
- The survey period starts on first initialization and lasts seven days. Each invitation expires two hours after issuance or when the period closes, whichever comes first. If the period has ended, use a fresh database path to start a new synthetic run.
- If port 8000 is busy, use `py app.py serve --port 8001` and `py app.py invite --port 8001`.
- The demo uses synthetic feedback. Live student participation and withdrawal processes are outside this demo.

# FundED Futures local submission demo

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

## Local settings

- The default database is `demo-data/feedback.sqlite3`. `init` preserves existing demo records. For a clean run, use `py app.py --db demo-data/fresh.sqlite3 init` and put the same `--db demo-data/fresh.sqlite3` before `serve`, `status` and `invite`.
- The survey period starts on first initialization and lasts seven days. Each invitation expires two hours after issuance or when the period closes, whichever comes first. If the period has ended, use a fresh database path to start a new synthetic run.
- If port 8000 is busy, use `py app.py serve --port 8001` and `py app.py invite --port 8001`.
- The initial scope is synthetic submission on this computer. The live permission and withdrawal processes are outside this demo.

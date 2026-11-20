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

Run these commands in PowerShell. If a previous server is running on port 8001, stop it with **Ctrl+C** in its terminal so the dashboard uses the updated code. This example uses a separate synthetic preview database. Each `admin-user` command prompts twice for a password of 15 to 128 characters.

```powershell
Set-Location 'C:\Users\PC\Documents\Feedback Loop System'
py -m unittest discover -v
$demoDb = 'demo-data/dashboard-preview.sqlite3'
py app.py --db $demoDb init
py app.py --db $demoDb seed-dashboard
py app.py --db $demoDb admin-user demo-admin --school acacia-demo --school baobab-demo
py app.py --db $demoDb admin-user acacia-admin --school acacia-demo
py app.py --db $demoDb serve --port 8001
```

1. Open [http://127.0.0.1:8001/admin](http://127.0.0.1:8001/admin) in Edge or Chrome and sign in as **demo-admin** with the password you chose.
2. Select **Acacia Demonstration School**. Expect **30 total submissions** and **20 submissions with valid answers**. Q01 shows **50% neutral**, **50% favourable**, and a **4.00 / 5** average. Q02 is hidden because only eight respondents gave numeric ratings. In a fresh preview, the common priorities are **Learning materials** (20 of 20 Q17 respondents) and **Meals** (10 of 20).
3. Select **Baobab Demonstration School**. The period falls below the minimum of 10, so the dashboard hides all counts and charts.
4. Sign out and sign in as **acacia-admin**. The school selector lists only Acacia. The automated tests also verify that a direct report request for an unassigned school returns `404`.
5. Narrow the browser window to check that the filters, summary cards and rating charts stack. Sign out to return to the login screen. Press **Ctrl+C** in PowerShell to stop the server.

To reset a password, rerun its `admin-user` command with the same database and school grants. To run the two-school, **2,000-submission rehearsal**, change `$demoDb` to `'demo-data/dashboard-rehearsal.sqlite3'` and add `--rehearsal` to the `seed-dashboard` command. Acacia has 1,994 submissions, including 1,334 with valid answers. Baobab has six. The rehearsal repeats and shuffles 30 synthetic response profiles with seed `20261120`. It includes skipped answers, explicit rating missing reasons and exclusive Q17 selections. Rerunning the seed command for the same fixture preserves the existing batch.

### Dashboard settings

- Each report covers one school and one survey period. Total submissions counts accepted records. A submission counts as valid when at least one numeric rating or a nonempty Q17 selection is present. Rating shares and averages use numeric ratings only. Item completeness uses all accepted submissions as the denominator. The app has no verified eligible-student count for calculating a participation rate.
- Q17 shares use the number of respondents with a nonempty valid Q17 selection, counting each respondent once in the denominator. “None” and “Not sure” count towards that denominator. Skips are excluded. A respondent can select up to three areas, so the percentages can add up to more than 100%.
- The default privacy minimum is 10. Set a different value with `serve --privacy-minimum 12`. The API withholds small periods, checks complementary counts against the minimum and hides the entire rating distribution if showing part of it could expose a small group. It also withholds an exact mean if it could reveal a rare individual rating inside a larger rating category.
- Repeat `--school` to grant multiple schools. Running `admin-user` again for an existing username replaces its school grants and password and expires all of its sessions.
- The application binds to `127.0.0.1` for local synthetic use. Login uses salted password hashes, server-side sessions with an eight-hour expiry, and a process-wide sign-in attempt limit. Use the printed address so browser requests and the login cookie use the same origin.

### Security limitations

- This demo uses HTTP on loopback and relies on the laptop's file permissions to protect SQLite. Anyone with sufficient local access to the database can read stored answers or modify school grants. The web app has no MFA or administrator audit trail, and restarting the server resets its in-memory sign-in limiter.
- Suppression applies to each report response. Comparing snapshots from an open period, or reports produced with different thresholds, can reveal changes. Real data would require a reviewed release process and controls for comparing snapshots.

### Dashboard files

- `admin.py` handles credentials, sessions, school grants, aggregation and privacy rules.
- `dashboard_demo.py` creates the reproducible synthetic preview and rehearsal.
- `test_admin.py` tests authentication, school isolation, calculations, suppression and the rehearsal.
- `web/admin.html`, `web/admin.css` and `web/admin.js` provide the page structure, responsive styling and dashboard interactions.
- `app.py` serves the dashboard and provides the admin commands. `schema.sql` defines the administrator, grant and session tables alongside the survey tables.

## Test one action from approval to verification

In PowerShell from the project folder, use a separate synthetic database. The account commands prompt for passwords of 15 to 128 characters.

```powershell
$actionDb = 'demo-data/action-register.sqlite3'
py app.py --db $actionDb init
py app.py --db $actionDb seed-dashboard
py app.py --db $actionDb admin-user acacia-staff --school acacia-demo --role staff
py app.py --db $actionDb admin-user acacia-reviewer --school acacia-demo --role reviewer
py app.py --db $actionDb serve --port 8002
```

1. Open [http://127.0.0.1:8002/admin](http://127.0.0.1:8002/admin) and sign in as **acacia-staff**. In **Report approval and action register**, choose **Q01** under **Finding to include** and select **Draft report**.
2. Sign out and sign in as **acacia-reviewer**. On the Q01 draft, select **Approve report**. Note the version ID beside the approval status.
3. Sign back in as **acacia-staff**. In the approved version, enter **Trial a five-minute lesson check-in** as the agreed action, choose **acacia-staff** as owner, pick a due date, and select **Create action**.
4. Choose **In progress**, enter **Trial started in the synthetic classroom**, and select **Save update**. Then choose **Completed**, enter **Synthetic trial checklist filed** as completion evidence, and select **Save update** again.
5. Sign back in as **acacia-reviewer**. Enter **Checked the synthetic trial checklist** and select **Verify action**. Confirm that **Verified** appears under the same Q01 report version and the history shows who recorded each step.

Staff can draft from publishable rating findings in a closed survey period and create an action after a reviewer approves the version. Each draft has its own fixed finding and version ID. There is one action per version and finding. Only the assigned staff owner can record progress and completion. A reviewer from the same school who was uninvolved in creating or completing the action verifies it. Accounts already in the database default to the staff role. When using an existing synthetic database, run `init` to add the new tables before restarting its server.

The register uses the existing aggregate suppression rules when creating a draft. Raising the privacy minimum hides earlier versions and linked actions saved under a lower minimum. Keep evidence notes synthetic and free of student details. The notes are visible to authorised staff and reviewers for that school.

Run `py -m unittest discover -v` to check the survey, dashboard, report approval, and action register.

## Try a student update on Windows

Use the synthetic `demo-data/action-register.sqlite3` database from the action walkthrough above. If it has no verified action yet, complete that walkthrough first. Stop any previous server on port 8002 with **Ctrl+C**, then start the updated dashboard.

```powershell
Set-Location 'C:\Users\PC\Documents\Feedback Loop System'
py -m unittest discover -v
$actionDb = 'demo-data/action-register.sqlite3'
py app.py --db $actionDb init
py app.py --db $actionDb admin-user baobab-staff --school baobab-demo --role staff
py app.py --db $actionDb serve --port 8002
```

The `init` command adds the student update tables while keeping the existing reports and actions. Choose a password for the Baobab test account when prompted. Use the Acacia passwords from the action walkthrough, or reset them with its `admin-user` commands.

1. Open [http://127.0.0.1:8002/admin](http://127.0.0.1:8002/admin). Sign in as **acacia-staff** and find the **Verified** action under **Report approval and action register**. Select **Create student update**.
2. Enter **Students asked for more time for questions in lessons.** for **What students raised** and **Teachers added time for questions before lessons end.** for **What the school did**. Pick a date for **When we’ll share another update** and select **Save draft**.
3. Sign in as **acacia-reviewer**. Read the student update preview on the same action and select **Approve student update**.
4. Sign back in as **acacia-staff**. Select **Copy student update** and paste into Notepad to check the three plain-text sections. The copy command does not record that the update was shared.
5. Select **Edit student update**, change the date and save. The latest revision shows **Draft awaiting review** and the copy button is unavailable until the reviewer approves the new wording.
6. Sign in as **baobab-staff**. Only Baobab appears in the school selector. The automated tests also send direct requests with Acacia's report and action IDs and verify that they return `404`.

Each verified action has one student update with a revision history. Start with facts already cleared for students and use plain language. The editor starts blank, and the preview and copy use only the three update fields. Staff and reviewers are responsible for keeping manually entered names, raw comments, hidden figures and safeguarding details out of the wording.

## Local settings

- The default database is `demo-data/feedback.sqlite3`. `init` preserves existing demo records. For a clean run, use `py app.py --db demo-data/fresh.sqlite3 init` and put the same `--db demo-data/fresh.sqlite3` before `serve`, `status` and `invite`.
- The survey period starts on first initialization and lasts seven days. Each invitation expires two hours after issuance or when the period closes, whichever comes first. If the period has ended, use a fresh database path to start a new synthetic run.
- If port 8000 is busy, use `py app.py serve --port 8001` and `py app.py invite --port 8001`.
- The demo uses synthetic feedback. Live student participation and withdrawal processes are outside this demo.

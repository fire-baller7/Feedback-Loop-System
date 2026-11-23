# FundED Futures local feedback demo

The demo seeds Juniper Ridge Demonstration School, one synthetic survey period and one frozen English questionnaire, `2.0-structured-demo`. It uses the proposed wording for Q01–Q17 from sections 12–13 of the Strategy and Pilot Blueprint. Q18 and Q19 are disabled in the questionnaire registry and rejected by the API. Use made-up answers throughout.

## Requirements

Use Windows PowerShell, Python 3.11 or later, and a current browser such as Edge or Chrome. Run `py --version` to check the Python installation. Python supplies the HTTP server, SQLite driver and test runner. There is no package install, frontend build, or API key requirement for the local demo. On other platforms with Python 3.11+, use `python3` in place of `py`.

## Test the updated interface on Windows

Use a fresh filename for the synthetic rehearsal so the questionnaire starts with a new seven-day invitation period. Run these commands from this project folder.

```powershell
$db = 'demo-data/interface-rehearsal.sqlite3'
py app.py --db $db init
py app.py --db $db seed-dashboard
py app.py --db $db check
py app.py --db $db admin-user acacia-staff --school acacia-demo --school baobab-demo --role staff
py app.py --db $db admin-user acacia-reviewer --school acacia-demo --role reviewer
py app.py --db $db serve --port 8004 --claude-mode demo
```

The account commands prompt for passwords of 15 to 128 characters. Leave the server running. In a second PowerShell terminal in this folder, issue and open a student invitation.

```powershell
$invite = py app.py --db demo-data/interface-rehearsal.sqlite3 invite --port 8004
Start-Process $invite
```

1. On the questionnaire, use **Tab**, **Shift+Tab**, and **Enter** to move through the notice and both question screens. Leave some items blank. Try an invalid priority selection, then correct it. On review, go back once and check that your selections are still present.
2. Click **Exit survey** after making a change, then **Cancel** in the confirmation. Submit and check that you receive a receipt. Open the same invitation again to check that it cannot be used for another submission.
3. Open [the administrator dashboard](http://127.0.0.1:8004/admin) as **acacia-staff**. On Acacia, use the section links to reach the reports, priorities, and ratings. On Baobab, check that withheld results have a plain-language explanation and links to withheld sections are hidden.
4. On Acacia, use **Draft with Claude (demo)** on Q01. Sign in as **acacia-reviewer** to review the draft. Try cancelling the approval prompt before confirming. Follow [the action walkthrough](#test-one-action-from-approval-to-verification) and [the student update walkthrough](#try-a-student-update-on-windows) using this database and port for the remaining steps.
5. In browser DevTools, try widths of **360, 768, and 1440 pixels**, then try desktop zoom at **200%**. Check that text wraps, controls remain usable without sideways scrolling, focus stays visible, and confirmation dialogs close with **Escape**.

Run the full suite with `py -m unittest discover -v`. Tests use temporary synthetic databases. The optional live Claude connection is mocked in tests.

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
- Dashboard figures are available after a survey period closes. This prevents repeated refreshes during collection from revealing newly submitted answers.
- Repeat `--school` to grant multiple schools. Running `admin-user` again for an existing username replaces its school grants and password and expires all of its sessions.
- The application binds to `127.0.0.1` for local synthetic use. Login uses salted password hashes, server-side sessions with an eight-hour expiry, and a process-wide sign-in attempt limit. Browser sessions are bound to the server port. After upgrading from an older version or moving to another port, sign in again. Use the printed address.

### Security limitations

- This demo uses HTTP on loopback and relies on a trusted laptop. Other local processes and users with sufficient access to the database or browser can bypass application protections. The web app has no MFA or comprehensive administrator audit trail. Restarting the server resets its in-memory sign-in limiter.
- Survey records contain no direct identifiers such as names, email addresses or IP addresses. The database can still link a hashed invitation to a receipt and submission time. An external list of who received each invitation could make answers identifiable.
- Threshold suppression is applied to each report. Comparing releases made at different thresholds or combining results with outside knowledge can disclose information. Keep release settings stable. The application has no file export route. The student update clipboard feature is the supported release path.
- Automated prose checks block explicit figures and common identifying formats. Reviewing qualitative claims and checking for names, small groups, and safeguarding details remain human responsibilities.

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

Each verified action has one student update with a revision history. Use qualitative facts cleared for students and put the next update date in its own field. The app blocks figures, links and contact formats in the two prose fields when saving, approving and copying an update. If an older approved revision fails the check, edit it and have the new revision approved before copying. Staff and reviewers still need to check for names, raw comments and sensitive details.

## Generate and review a Claude demo draft

In PowerShell from the project folder, use a fresh database seeded by the current code. For an older demo database, run `init` and restart its server to keep using manual drafting with its existing reports. Generation requires a closed period where every submission was marked synthetic by the seeder.

```powershell
$claudeDb = 'demo-data/claude-demo.sqlite3'
py app.py --db $claudeDb init
py app.py --db $claudeDb seed-dashboard
py app.py --db $claudeDb admin-user acacia-staff --school acacia-demo --role staff
py app.py --db $claudeDb admin-user acacia-reviewer --school acacia-demo --role reviewer
py app.py --db $claudeDb serve --port 8003 --claude-mode demo
```

1. Choose and confirm a password of at least 15 characters for each account. Open [the local dashboard](http://127.0.0.1:8003/admin) and sign in as **acacia-staff**.
2. Under **Report approval and action register**, select **Q01** and click **Draft with Claude (demo)**. A **Claude demo draft · No API call** card should appear, marked **Draft awaiting approval**. Its cited neutral result should show **10 of 20 valid ratings (50.0%)**.
3. Sign out and sign in as **acacia-reviewer**. Check the summary, the proposed action, and the saved figures before clicking **Approve report**. Confirm the same report version now shows approval.

The demo is deterministic and runs without credentials or network access. Each draft covers one publishable rating finding. The server validates `feedback-report-v2`, checks all evidence references against the run's catalogue, rejects numerical claims in generated prose, and renders figures from the saved evidence. Reviewers still need to check qualitative claims, relevance, and proposed actions. A rejected draft leaves **Draft report** available for manual drafting.

### Try the real API with synthetic data

Stop the demo server with **Ctrl+C**. Use a Claude API key scoped to a workspace, or set `ANTHROPIC_WORKSPACE_ID` for a key that requires a workspace. The following reads the key without displaying it and sets it only in the current PowerShell process and its child server. The default model is `claude-haiku-4-5-20251001`. Set `ANTHROPIC_MODEL` in the same terminal to choose another enabled model.

```powershell
$claudeDb = 'demo-data/claude-demo.sqlite3'
$secret = Read-Host 'Anthropic API key' -AsSecureString
$env:ANTHROPIC_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
Remove-Variable secret
try {
    py app.py --db $claudeDb serve --port 8003 --claude-mode anthropic
} finally {
    Remove-Item Env:ANTHROPIC_API_KEY -ErrorAction SilentlyContinue
}
```

Reload the dashboard and use **Draft with Claude** as the staff account. This mode can incur API charges. It sends the selected finding's privacy-filtered aggregate evidence to Anthropic, with a random analysis ID and a generic period label. It sends no school names, staff identities, student answers, comments, hidden figures or safeguarding details. The live connection is disabled in the default `demo` mode. Use `--claude-mode off` to disable generation entirely. [Claude API authentication](https://platform.claude.com/docs/en/manage-claude/authentication)

Run `py -m unittest discover -v` to check the contract, mocked connection and report workflow.

## Local settings

- The default database is `demo-data/feedback.sqlite3`. `init` preserves existing demo records. For a clean run, use `py app.py --db demo-data/fresh.sqlite3 init` and put the same `--db demo-data/fresh.sqlite3` before `serve`, `status` and `invite`.
- The survey period starts on first initialization and lasts seven days. Each invitation expires two hours after issuance or when the period closes, whichever comes first. If the period has ended, use a fresh database path to start a new synthetic run.
- If port 8000 is busy, use `py app.py serve --port 8001` and `py app.py invite --port 8001`.
- The demo uses synthetic feedback. Live student participation and withdrawal processes are outside this demo.

### Configuration and startup

| Setting | Local behaviour |
| --- | --- |
| `--db PATH` | Defaults to `demo-data/feedback.sqlite3`. Place the flag before the command. Use the same path for `init`, `check`, `invite`, `admin-user`, and `serve`. |
| `serve --port PORT` | Defaults to 8000. The listener stays on `127.0.0.1`. Match the port when issuing invitation links. |
| `serve --privacy-minimum N` | Defaults to 10, with a minimum of 2. Keep this setting stable for releases from the same data. |
| `serve --claude-mode demo\|off\|anthropic` | Defaults to offline `demo`. Use `off` to remove generation controls or opt into `anthropic` with synthetic data. |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `ANTHROPIC_WORKSPACE_ID` | These are read by the server only in `anthropic` mode. The key is required for live requests. Set the workspace ID when the key requires it. The optional model defaults to `claude-haiku-4-5-20251001`. |

On an existing synthetic database, run `init` after updating the code to install any missing schema objects without replacing records. Run `check` to validate the schema, SQLite integrity, and foreign keys. Then restart `serve` with the same database. Startup verifies that the schema is present. For an integrity failure, diagnose a separate copy before bringing the database back into service. `status` gives local operational counts and should stay restricted to the operator terminal.

## Production deployment checklist

**Current status.** The application is ready for local synthetic rehearsal. The bundled `http.server` launcher is for loopback use. Complete the hosting and operational work below before putting the application on a network. [Python HTTP server documentation](https://docs.python.org/3/library/http.server.html)

1. **Runtime and hosting.** Choose a supported Python runtime and a production HTTP serving layer for the existing application logic. Use a dedicated, least-privilege service account and a private, persistent data directory. Keep the backend reachable only by the trusted ingress. Rehearse startup, restart, controlled shutdown and upgrades with synthetic data. Keep the database and backup paths outside any static web directory.
2. **HTTPS and the public origin.** Terminate TLS at trusted ingress, automate certificate renewal, and test HTTP-to-HTTPS redirects before enabling HSTS. Add explicit configuration for the trusted external HTTPS origin and public invitation URLs. The current launcher expects a loopback Host and Origin. Verify that the production configuration preserves exact origin validation, CSRF defence, secure and HTTP-only cookies, no-store responses, and opaque invitations. Restrict trusted proxy headers to the actual ingress. Exercise the flow in a browser through the final HTTPS URL.
3. **Configuration and secrets.** Separate credentials, database files and logs by environment. Set the privacy threshold deliberately and record it with the release. Provision named staff and reviewer accounts with the minimum school grants. Plan MFA and account recovery for production access. Inject API credentials from a server-side secret store, keep Claude off during staging by default, and test rotation or revocation without exposing keys in Git, logs or browser code.
4. **Database and backups.** If using SQLite, keep one writable database on supported persistent local storage and test contention under expected load. Set backup frequency, retention, encryption and access controls with an accountable owner. Use the SQLite backup API or another consistent snapshot method. Run `check` against the restored copy and validate that staff access, reports, and invitation redemptions are intact. [Python SQLite backup API](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup)
5. **Monitoring.** Assign an incident owner and configure alerts for uptime, repeated errors, sign-in throttling, database lock or disk issues, failed backups, and certificate expiry. Log operational events with minimal metadata and restricted access. Exclude passwords, invitation tokens, request bodies, responses and Claude payloads. Test that an alert reaches its owner.
6. **Recovery and release.** Agree recovery time and acceptable data loss. Rehearse a disabled-ingress or maintenance state, restoration to a separate path, integrity checks, and a synthetic smoke test before switching traffic. Rehearse rollback with a prior application version and a compatible backup. Document who can pause collection and revoke access after an incident. Treat passing synthetic acceptance tests as a staging checkpoint.

### Rehearse a backup locally

This example creates a new SQLite snapshot from the synthetic interface database. Run it in PowerShell from the project folder and keep the verified snapshot separate from the active server file.

```powershell
$db = 'demo-data/interface-rehearsal.sqlite3'
$backup = "demo-data/interface-backup-$(Get-Date -Format 'yyyyMMdd-HHmmss').sqlite3"
@'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

source = Path(sys.argv[1]).resolve()
destination = Path(sys.argv[2]).resolve()
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
    destination.touch(exist_ok=False)
    with closing(sqlite3.connect(destination)) as snapshot:
        original.backup(snapshot)
'@ | py - $db $backup
if ($LASTEXITCODE -eq 0) { py app.py --db $backup check }
```

For a restore rehearsal, point a separate local server at the checked copy on an unused port. Repeat a synthetic sign-in and report check with that server. Change only the port in an already-used synthetic invitation URL and check that the restored server still reports it as used. Leave the source database in place.

### Approval to collect real student data

Deployment readiness concerns the hosting and operational controls. Collection needs separate, documented approval from the responsible school and project authorities. Confirm the authorised purpose, privacy and safeguarding assessment, student information and consent arrangements, retention and deletion policy, and the procedure for withdrawal and incidents. Confirm any processor agreements and AI use approval separately. The checklist and local rehearsal grant no permission to enter or collect real student information.

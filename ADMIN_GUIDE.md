# FundED Futures administrator guide

This guide is for the synthetic stakeholder demonstration. Use made-up notes and responses. Keep the invitation links, access password and administrator passwords private.

## Sign in and find your school

1. Open the local dashboard at [127.0.0.1:8005/admin](http://127.0.0.1:8005/admin). For the hosted demo, open the approved HTTPS address followed by `/admin` and unlock it with the demonstration access password.
2. Use your own account. `demo-staff` can draft reports, create actions, and draft and copy student updates. `demo-reviewer` can approve reports and updates and verify work recorded by a different staff member. The demonstration access password opens the site and does not grant administrator permissions.
3. Select a school and survey period. The overview, priorities and rating charts show results from closed periods. Baobab demonstrates results withheld below the privacy minimum. Juniper Ridge is the open invitation rehearsal and shows no live totals.

## Draft and approve a report

1. As staff, select **Acacia Demonstration School** and its synthetic dashboard period.
2. Open **Reports and actions**. Select **Q01**, then **Draft report** or **Draft with Claude (demo)**. The latter uses the offline example provider. Check the saved evidence and limitations.
3. As the reviewer, open the newest draft version, check the statement against the cited figures, and confirm **Approve report** only when satisfied. The dashboard keeps the version ID and approval state.

## Complete and verify an action

1. As staff, open the approved report version. Enter an agreed action, select a staff owner, enter a due date, and select **Create action**.
2. As the assigned owner, save an **In progress** note. Then save **Completed** with completion evidence. Wait for the corresponding status to appear before switching accounts.
3. As a different reviewer, inspect the evidence, enter a verification note, then confirm **Verify action**. The action history shows who recorded each step.

## Draft, approve and copy a student update

1. As staff, choose **Create student update** on the verified action. Write what students raised and what the school did. Enter the next update date in its own field.
2. As the reviewer, read the preview for accuracy and disclosure risk. Confirm **Approve student update** to clear that revision for copying.
3. As staff, choose **Copy student update** to copy the approved text. Saving another revision requires fresh reviewer approval. Copying a revision does not record a distribution event.

## Access and recovery

- Sign out before switching roles on a shared device. Presenters can use separate browser profiles for staff and reviewer.
- For a local demo, rerun the README's `seed-demo` command with the same database to reset the two account passwords while preserving the demonstration history. For hosting, rotate the corresponding server-side secret and restart through an approved manual deploy.
- If a report is withheld, leave the privacy threshold in place. Switch to the seeded Acacia period to show examples.
- If a student invitation is expired or used, ask the operator for a new synthetic link. Invitation creation is an operator task in the terminal.
- If your hosted access session expires or the password has been rotated, reopen the original invitation or dashboard link and unlock it again.

[Stakeholder walkthrough](DEMO_GUIDE.md) · [Setup and deployment](README.md)

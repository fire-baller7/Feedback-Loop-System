# Present the FundED Futures synthetic demo

Use this walkthrough to show how feedback becomes an approved, verified school action. Allow about 10 minutes for the seeded example or 15 minutes to perform the full role handoff. Use made-up answers and notes throughout.

## Before the session

- Run [the Windows quick start](README.md#final-local-demonstration-on-windows). If an authorised hosted demo is available, rehearse the same steps at its approved HTTPS address.
- Prepare two browser profiles, one signed in as `demo-staff` and the other as `demo-reviewer`. Keep the operator terminal and passwords outside the shared screen. Generate a fresh student invitation shortly before the presentation.
- Check the seeded Acacia report and note its version. This completed example remains available if time runs short. Run `py -m unittest discover -v` and the README's database check before a live presentation.

## Presentation sequence

1. **Take the survey.** Open the invitation, read the participation notice, and choose **Yes, continue**. Select a made-up response, skip some questions, and review before submitting. Point out the receipt. Reopen the link to show it cannot create a second submission.
2. **Read the dashboard.** As staff, select **Acacia Demonstration School** and **Synthetic dashboard pilot**. Show **30 total submissions**, **20 valid responses**, and the Q01 rating distribution. Explain that these are separate, pre-seeded closed-period figures. The fresh Juniper Ridge invitation is part of an open rehearsal, so its answer does not affect Acacia's numbers.
3. **Show privacy and access.** Select **Baobab Demonstration School** to see the small-period privacy notice. The reviewer profile is scoped to Acacia only. Return to Acacia.
4. **Draft and approve.** As staff, select **Q01** and click **Draft with Claude (demo)**. Show the saved evidence and draft status. Switch to the reviewer profile, check the newest draft's evidence, and confirm **Approve report**. The demo provider runs offline.
5. **Track an action.** On that version, create **Trial a question check-in before the end of lessons**, assign **demo-staff**, and pick a due date. Save **In progress**, then **Completed** with the note **Synthetic trial checklist filed**. Switch to the reviewer profile and confirm **Verify action** after reviewing the note.
6. **Share an approved update.** As staff, draft an update such as **Students asked for more time for questions** and **Teachers added time for questions before lessons end**. Pick the next update date. The reviewer approves that revision, then staff can copy it into a local text editor for display. Explain that a later edit requires a fresh approval.

### Short version

After demonstrating the survey and privacy difference, open the seeded approved Acacia Q01 report. Point out its offline draft, approval, verified action, and approved student update. Explain who performed each approval using the visible account names and action history.

### If something goes wrong

- An invitation is used or expired. Generate a new one in the operator terminal. Reopen the full link, including its fragment, without screen-sharing it.
- A result or draft control is unavailable. Check the selected school and period. Acacia is the closed, seeded AI-eligible example. Baobab is suppressed and Juniper Ridge is for new invitation practice.
- A verification or approval button is absent. Check the account role, current report version, action status and update revision. If using one browser profile, sign out and sign in with the other account.
- A practice run changed the data. The seed command preserves existing history. For a clean local run, choose a new demo database filename, then run the same setup. Keep existing files and backups intact.

## Close the presentation

Summarise the next decision the verified action supports. Explain that these are synthetic results, the drafting example makes no Claude API request, and demonstrating the system gives no approval to collect real student information. Sign out of both profiles and close the invitation tab.

[Administrator guide](ADMIN_GUIDE.md) · [Deployment instructions](README.md#hosted-demo-on-render)

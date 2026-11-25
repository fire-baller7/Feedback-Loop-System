const byId = (id) => document.getElementById(id);
const loginForm = byId("sign-in");
const signOut = byId("sign-out");
const schoolSelect = byId("school");
const periodSelect = byId("period");
const report = byId("report");
const reportNav = byId("report-nav");
const questions = byId("questions");
const priorityOptions = byId("priority-options");
const statusLine = byId("status");
const countFormat = new Intl.NumberFormat("en-KE");
const percentFormat = new Intl.NumberFormat("en-KE", { style: "percent", maximumFractionDigits: 1 });
const dateFormat = new Intl.DateTimeFormat("en-KE", { dateStyle: "medium", timeZone: "Africa/Nairobi" });
const timeFormat = new Intl.DateTimeFormat("en-KE", { dateStyle: "medium", timeStyle: "short", timeZone: "Africa/Nairobi" });
let schools = [];
let reportRequest;
let pageRevision = 0;

function status(message = "", isError = false) {
  statusLine.textContent = message;
  statusLine.classList.toggle("error", isError);
}

async function request(path, options) {
  let response;
  let data;
  try {
    response = await fetch(`/api/admin/${path}`, { mode: "same-origin", signal: AbortSignal.timeout(60000), ...options });
    data = await response.json();
  } catch {
    throw new Error("The dashboard could not connect. Check that the local server is running.");
  }
  if (!response.ok) {
    if (data.code === "demo_access_required") location.reload();
    const error = new Error(data.message);
    error.status = response.status;
    throw error;
  }
  return data;
}

function clearReport() {
  report.hidden = true;
  reportNav.hidden = true;
  questions.replaceChildren();
  priorityOptions.replaceChildren();
  byId("priority-summary").textContent = "";
  byId("total-submissions").textContent = "";
  byId("valid-responses").textContent = "";
  byId("privacy-note").textContent = "";
  byId("workflow").hidden = true;
  byId("workflow-content").replaceChildren();
  byId("workflow-summary").textContent = "";
}

function showLogin(message = "", isError = false) {
  reportRequest?.abort();
  schools = [];
  schoolSelect.replaceChildren();
  periodSelect.replaceChildren();
  clearReport();
  byId("dashboard").hidden = signOut.hidden = true;
  byId("intro-text").textContent = "Sign in to view student feedback summaries for your schools.";
  loginForm.hidden = false;
  status(message, isError);
  byId("username").focus();
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function chartRow({ label, count, percent }, tone) {
  const row = element("li", "", "metric");
  const labels = element("div", "", "rating-labels");
  const share = percentFormat.format(percent / 100);
  labels.append(element("span", label), element("span", `${countFormat.format(count)} · ${share}`));
  const bar = document.createElement("meter");
  bar.max = 100;
  bar.value = percent;
  bar.className = tone;
  bar.setAttribute("aria-hidden", "true");
  row.append(labels, bar);
  return row;
}

function questionRow({ id, prompt, valid_ratings: valid, completeness, mean, distribution }) {
  const row = element("li", "", "question");
  const title = element("h3", "");
  title.append(element("span", id, "question-id"), document.createTextNode(prompt));
  row.append(title);
  if (valid === null) {
    row.append(element("p", "Hidden for privacy", "suppressed"));
    return row;
  }
  const measure = element("div", "");
  const details = [`${countFormat.format(valid)} valid ratings`, `${percentFormat.format(completeness / 100)} of submissions`];
  if (mean !== null) details.push(`Average ${mean.toFixed(2)} / 5`);
  measure.append(element("p", details.join(" · "), "rating-count"));
  if (distribution) {
    const list = element("ul", "", "metric-list");
    list.setAttribute("role", "list");
    list.append(...distribution.map((metric) => chartRow(metric, metric.label.toLowerCase())));
    measure.append(list);
  } else {
    measure.append(element("p", "Rating breakdown hidden for privacy.", "suppressed"));
  }
  row.append(measure);
  return row;
}

function renderReport(data) {
  if (data.version !== 3) {
    throw new Error("The dashboard page and server versions differ. Restart the Python server, then reload this page.");
  }
  const tooSmall = data.total_submissions === null;
  let privacyMessage = `Privacy minimum: ${data.minimum}. Counts and ratings are hidden if displaying them would reveal a group below this minimum.`;
  if (!data.closed) privacyMessage = "Results are released after the survey period closes.";
  else if (tooSmall) privacyMessage = `Results are hidden. A survey period needs at least ${data.minimum} submissions to display results.`;
  byId("privacy-note").textContent = privacyMessage;
  if (!tooSmall) {
    byId("total-submissions").textContent = countFormat.format(data.total_submissions);
    const valid = byId("valid-responses");
    valid.textContent = data.valid_responses === null ? "Hidden for privacy" : countFormat.format(data.valid_responses);
    valid.classList.toggle("suppressed", data.valid_responses === null);
    questions.replaceChildren(...data.questions.map(questionRow));
    const priorities = data.priorities;
    if (priorities?.options.length) {
      byId("priority-summary").textContent =
        `Share of ${countFormat.format(priorities.respondents)} respondents who answered Q17. Students could choose up to three areas.`;
      priorityOptions.replaceChildren(...priorities.options.map((option) => chartRow(option, "priority")));
    } else {
      byId("priority-summary").textContent = "No improvement priorities can be displayed for this period.";
    }
  }
  byId("summary").hidden = tooSmall;
  byId("ratings").hidden = !data.questions.length;
  byId("priorities").hidden = tooSmall;
  report.hidden = false;
  updateReportNavigation();
}

function updateReportNavigation() {
  for (const link of reportNav.querySelectorAll("a")) {
    link.hidden = byId(link.hash.slice(1)).hidden;
  }
  reportNav.hidden = report.hidden;
}

const workflowStates = { agreed: "Agreed", in_progress: "In progress", completed: "Completed", verified: "Verified" };

function reportQuery() {
  return new URLSearchParams({ school: schoolSelect.value, period: periodSelect.value }).toString();
}

function workflowField(name, label, control) {
  const field = element("label", label);
  control.name = name;
  control.required = true;
  field.append(control);
  return field;
}

function workflowSelect(name, label, options) {
  const select = document.createElement("select");
  select.add(new Option("Choose an option", ""));
  for (const [value, title] of options) select.add(new Option(title, value));
  return workflowField(name, label, select);
}

function workflowText(name, label, { limit = 500, value = "" } = {}) {
  const input = document.createElement("textarea");
  input.maxLength = limit;
  input.defaultValue = value;
  return workflowField(name, label, input);
}

function postWorkflow(query, payload) {
  return request(`workflow?${query}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

const reviewPrompts = {
  approve: ["Approve this report?", "This approves the current report version. Staff can then create an action from its finding."],
  verify: ["Verify this action?", "Confirm that you reviewed the completion evidence for this action."],
  approve_update: ["Approve this student update?", "Staff will be able to copy this revision for sharing with students."],
};
const savedMessages = {
  draft: "Report draft saved. A reviewer can now open it.",
  draft_claude: "Generated draft saved for review.",
  approve: "Report approved.",
  create_action: "Action created.",
  change_action: "Action update saved.",
  verify: "Action verified.",
  draft_update: "Student update draft saved for review.",
  edit_update: "Student update changes saved for review.",
  approve_update: "Student update approved for sharing.",
};

function workflowForm(query, label, payload, fields = [], alternate = null) {
  const form = element("form", "", "workflow-form");
  const button = element("button", label);
  form.method = "post";
  const actions = element("div", "", "actions");
  actions.append(button);
  const buttons = [button];
  const progress = element("p", "", "notice workflow-feedback");
  progress.setAttribute("role", "status");
  progress.setAttribute("aria-atomic", "true");
  if (alternate) {
    buttons.push(element("button", alternate.label, "secondary"));
    actions.append(buttons[1]);
  }
  form.append(...fields, actions, progress);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const generating = alternate && event.submitter === buttons[1];
    const operation = generating ? "draft_claude" : payload.operation;
    const outcome = payload.state === "verified" ? "verify" : operation;
    const prompt = reviewPrompts[outcome];
    if (prompt && !await confirmChange(...prompt, label)) return;
    if (!button.isConnected || query !== reportQuery()) return;
    buttons.forEach((control) => { control.disabled = true; });
    progress.classList.remove("error");
    progress.textContent = generating ? "Generating draft…" : "Saving changes…";
    try {
      const saved = await postWorkflow(query, { ...payload, ...Object.fromEntries(new FormData(form)), operation });
      if (query === reportQuery() && button.isConnected && await loadReport()) {
        if (query !== reportQuery()) return;
        status(savedMessages[outcome]);
        const entry = byId(`report-version-${payload.report_id || saved.id}`);
        let heading = "h3";
        if (["create_action", "change_action", "verify"].includes(outcome)) heading = ".action-detail h4";
        if (["draft_update", "edit_update", "approve_update"].includes(outcome)) heading = ".student-update h4";
        const target = entry?.querySelector(heading) || byId("workflow-title");
        target.tabIndex = -1;
        target.focus();
      }
    } catch (error) {
      if (!button.isConnected || query !== reportQuery()) return;
      if (error.status === 401) showLogin("Your session has ended. Sign in again.");
      else {
        progress.classList.add("error");
        progress.textContent = error.message;
      }
    } finally {
      buttons.forEach((control) => { control.disabled = false; });
    }
  });
  return form;
}

function renderGeneratedDraft(generated) {
  const section = element("section", "", "generated-draft");
  const { draft } = generated;
  const saved = new Map(generated.evidence.map((metric) => [metric.id, metric]));
  const label = generated.mode === "demo" ? "Claude demo draft · No API call" : "Claude-generated draft";
  section.append(element("h4", label));
  function references(parent, refs) {
    if (!refs.length) return;
    const list = element("ul", "", "rating-count");
    for (const id of refs) {
      const metric = saved.get(id);
      list.append(element("li",
        `${id} · ${metric.category} · ${metric.numerator} of ${metric.denominator} valid ratings (${metric.display_value})`));
    }
    parent.append(list);
  }
  section.append(element("p", draft.summary.text));
  references(section, draft.summary.evidence_refs);
  const readable = (value) => value.replaceAll("_", " ");
  const groups = [
    ["Strengths", draft.strengths, (item) => item.title],
    ["Themes", draft.themes, (item) => `${readable(item.theme_id)} · ${item.description} (${item.importance}, ${item.confidence})`],
    ["Proposed actions", draft.priorities, (item) =>
      `${item.action} ${item.reason} Owner role: ${readable(item.owner_role)}. Horizon: ${readable(item.timeframe_id)}. Success measure: ${item.success_measure}`],
  ];
  for (const [heading, items, format] of groups) {
    if (!items.length) continue;
    section.append(element("h5", heading));
    for (const item of items) {
      section.append(element("p", format(item)));
      references(section, item.evidence_refs);
    }
  }
  section.append(element("h5", "Limitations"));
  const limitations = element("ul", "");
  limitations.append(...draft.limitations.map((text) => element("li", text)));
  section.append(limitations, element("p",
    "Check the wording and evidence before approval. Use the school’s separate support route for individual concerns.",
    "rating-count"));
  return section;
}

function renderWorkflow(data, query) {
  const content = byId("workflow-content");
  const summary = byId("workflow-summary");
  const staff = data.role === "staff";
  summary.textContent = data.closed
    ? `Signed in as ${data.role}. Use synthetic operational notes without student details.`
    : "Report approval and actions are available after the survey period closes.";
  content.replaceChildren();
  byId("workflow").hidden = false;
  updateReportNavigation();
  if (!data.closed) return;
  if (staff && data.findings.length) {
    const choices = data.findings.map(({ id, prompt }) => [id, `${id} · ${prompt}`]);
    const claudeLabel = { demo: "Draft with Claude (demo)", anthropic: "Draft with Claude" }[data.claude_mode];
    content.append(workflowForm(query, "Draft report", { operation: "draft" }, [
      workflowSelect("finding_id", "Finding to include", choices),
    ], claudeLabel ? { label: claudeLabel } : null));
  } else if (!data.reports.length) {
    const message = staff ? "No findings meet the privacy rules for drafting a report in this period."
      : "No drafts are available yet. A staff member can draft a report from a publishable finding.";
    content.append(element("p", message, "notice"));
  }
  for (const version of data.reports) {
    const { finding, action } = version;
    const entry = element("article", "", "workflow-entry");
    entry.id = `report-version-${version.id}`;
    const approval = version.approved_by ? `Approved by ${version.approved_by}` : "Draft awaiting approval";
    entry.append(
      element("h3", `${finding.id} · ${finding.prompt}`),
      element("p", approval, version.approved_by ? "badge" : "badge review"),
      element("p", `${countFormat.format(finding.valid_ratings)} valid ratings · Version ${version.id}`, "rating-count meta"),
    );
    const chart = element("ul", "", "metric-list");
    chart.setAttribute("role", "list");
    chart.append(...finding.distribution.map((metric) => chartRow(metric, metric.label.toLowerCase())));
    entry.append(chart);
    if (version.generated) entry.append(renderGeneratedDraft(version.generated));
    if (!version.approved_by && !staff && version.drafted_by !== data.username) {
      entry.append(workflowForm(query, "Approve report", { operation: "approve", report_id: version.id }));
    }
    if (version.approved_by && staff && !action && data.owners.length) {
      const dueDate = document.createElement("input");
      dueDate.type = "date";
      entry.append(workflowForm(query, "Create action", {
        operation: "create_action", report_id: version.id, finding_id: finding.id,
      }, [
        workflowText("agreed_action", "Agreed action"),
        workflowSelect("owner", "Staff owner", data.owners.map((owner) => [owner, owner])),
        workflowField("due_date", "Due date", dueDate),
      ]));
    }
    if (action) renderAction(entry, action, version.id, data, query);
    content.append(entry);
  }
}

function renderAction(entry, action, reportId, data, query) {
  const last = action.history.at(-1);
  const section = element("section", "", "action-detail");
  entry.append(section);
  section.append(
    element("h4", "Action"),
    element("p", workflowStates[last.state], last.state === "completed" ? "badge review" : "badge"),
    element("p", action.agreed_action),
    element("p", `Owner ${action.owner} · Due ${dateFormat.format(new Date(`${action.due_date}T00:00:00Z`))}`, "rating-count"),
  );
  const history = element("ol", "", "workflow-history");
  for (const event of action.history) {
    const when = timeFormat.format(new Date(event.recorded_at * 1000));
    const note = event.note ? ` — ${event.note}` : "";
    history.append(element("li", `${workflowStates[event.state]} · ${event.actor} · ${when}${note}`));
  }
  section.append(history);

  const base = { operation: "change_action", report_id: reportId, action_id: action.id };
  if (data.role === "staff" && data.username === action.owner && ["agreed", "in_progress"].includes(last.state)) {
    const options = [["in_progress", "In progress"]];
    if (last.state === "in_progress") options.push(["completed", "Completed"]);
    section.append(workflowForm(query, "Save update", base, [
      workflowSelect("state", "Update state", options),
      workflowText("note", "Progress note or completion evidence"),
    ]));
  }
  if (last.state === "completed" && data.role === "reviewer"
      && ![action.owner, action.created_by, last.actor].includes(data.username)) {
    section.append(workflowForm(query, "Verify action", { ...base, state: "verified" }, [
      workflowText("note", "Verification note"),
    ]));
  }
  if (last.state === "verified") renderStudentUpdate(entry, action, reportId, data, query);
}

function copyStudentUpdate(query, payload, preview) {
  const button = element("button", "Copy student update");
  button.type = "button";
  const feedback = element("p", "");
  feedback.setAttribute("role", "status");
  button.addEventListener("click", async () => {
    button.disabled = true;
    feedback.textContent = "";
    try {
      const { text } = await postWorkflow(query, { ...payload, operation: "copy_update" });
      if (!button.isConnected || query !== reportQuery()) return;
      try {
        await navigator.clipboard.writeText(text);
        feedback.textContent = "Student update copied.";
      } catch {
        const selection = window.getSelection();
        const range = document.createRange();
        preview.focus();
        range.selectNodeContents(preview);
        selection.removeAllRanges();
        selection.addRange(range);
        feedback.textContent = "Press Ctrl+C to copy the selected update.";
      }
    } catch (error) {
      if (!button.isConnected || query !== reportQuery()) return;
      if (error.status === 401) showLogin("Your session has ended. Sign in again.");
      else feedback.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  const controls = element("div", "");
  controls.append(button, feedback);
  return controls;
}

function studentUpdateEditor(section, query, payload, update) {
  const label = update ? "Edit student update" : "Create student update";
  const toggle = element("button", label);
  toggle.type = "button";
  toggle.setAttribute("aria-expanded", "false");
  const date = document.createElement("input");
  date.type = "date";
  date.defaultValue = update?.next_update_date ?? "";
  const form = workflowForm(query, update ? "Save changes for review" : "Save draft", {
    ...payload, operation: update ? "edit_update" : "draft_update",
  }, [
    workflowText("what_students_raised", "What students raised", { limit: 280, value: update?.what_students_raised }),
    workflowText("what_school_did", "What the school did", { limit: 280, value: update?.what_school_did }),
    workflowField("next_update_date", "When we’ll share another update", date),
  ]);
  form.prepend(element("p", "Use facts cleared for sharing with students. Leave out raw comments, names, hidden figures and safeguarding details."));
  form.id = `student-update-${payload.action_id}`;
  toggle.setAttribute("aria-controls", form.id);
  form.hidden = true;
  toggle.addEventListener("click", () => {
    form.hidden = !form.hidden;
    toggle.textContent = form.hidden ? label : "Cancel edit";
    toggle.setAttribute("aria-expanded", String(!form.hidden));
    if (form.hidden) form.reset();
    else form.elements.namedItem("what_students_raised").focus();
  });
  section.append(toggle, form);
}

function renderStudentUpdate(entry, action, reportId, data, query) {
  const update = action.student_update;
  const staff = data.role === "staff";
  if (!update && !staff) return;
  const section = element("section", "", "student-update");
  section.append(element("h4", "Student update"));
  const payload = { report_id: reportId, action_id: action.id };
  if (update) {
    payload.revision = update.revision;
    const preview = element("pre", update.preview, "student-update-preview");
    preview.tabIndex = -1;
    preview.setAttribute("aria-label", "Student update preview");
    const releaseStatus = update.approved ? "Approved for student sharing" : "Draft awaiting review";
    const badge = update.approved ? "badge" : "badge review";
    section.append(element("p", update.shareable ? releaseStatus : "Sharing blocked. Edit the wording and submit it for review.",
      update.shareable ? badge : "notice error"), preview);
    if (staff && update.approved && update.shareable) section.append(copyStudentUpdate(query, payload, preview));
    if (!staff && update.shareable && !update.approved && update.edited_by !== data.username) {
      section.append(element("p", "Before approving this wording for students, check for names, raw comments, hidden figures and safeguarding details."));
      section.append(workflowForm(query, "Approve student update", { ...payload, operation: "approve_update" }));
    }
  }
  if (staff) studentUpdateEditor(section, query, payload, update);
  entry.append(section);
}

async function loadReport() {
  reportRequest?.abort();
  clearReport();
  if (!schoolSelect.value || !periodSelect.value) {
    status("No survey periods are available for this school.");
    return;
  }
  const controller = new AbortController();
  reportRequest = controller;
  status("Loading results…");
  const query = reportQuery();
  try {
    const data = await request(`report?${query}`, { signal: controller.signal });
    if (!controller.signal.aborted) {
      renderReport(data);
      const workflow = await request(`workflow?${query}`, { signal: controller.signal });
      if (controller.signal.aborted) return;
      renderWorkflow(workflow, query);
      status();
      return true;
    }
  } catch (error) {
    if (controller.signal.aborted) return;
    if (error.status === 401) showLogin("Your session has ended. Sign in again.");
    else status(error.message, true);
  }
}

function selectSchool() {
  const periods = schools.find((school) => school.id === schoolSelect.value)?.periods ?? [];
  periodSelect.replaceChildren(...periods.map((period) => new Option(period.label, period.id)));
  periodSelect.disabled = !periods.length;
  return loadReport();
}

async function openDashboard() {
  const revision = pageRevision;
  const data = await request("schools");
  if (revision !== pageRevision) return;
  schools = data.schools;
  loginForm.hidden = true;
  signOut.hidden = false;
  byId("intro-text").textContent = "Student feedback summaries by school and survey period.";
  byId("dashboard").hidden = !schools.length;
  if (!schools.length) {
    status("Your account has no assigned schools.");
    return;
  }
  schoolSelect.replaceChildren(...schools.map((school) => new Option(school.label, school.id)));
  schoolSelect.focus();
  await selectSchool();
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = loginForm.querySelector("button");
  button.disabled = true;
  status("Signing in…");
  try {
    await request("login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(loginForm))),
    });
    await openDashboard();
  } catch (error) {
    status(error.message, true);
  } finally {
    byId("password").value = "";
    button.disabled = false;
  }
});

signOut.addEventListener("click", async () => {
  signOut.disabled = true;
  try {
    await request("logout", { method: "POST" });
    loginForm.reset();
    showLogin("Signed out.");
  } catch (error) {
    status(error.message, true);
  } finally {
    signOut.disabled = false;
  }
});

schoolSelect.addEventListener("change", selectSchool);
periodSelect.addEventListener("change", loadReport);
window.addEventListener("pagehide", () => {
  pageRevision += 1;
  reportRequest?.abort();
  clearReport();
  schoolSelect.replaceChildren();
  periodSelect.replaceChildren();
  schools = [];
  byId("dashboard").hidden = true;
  signOut.hidden = true;
  byId("password").value = "";
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) openDashboard().catch((error) => showLogin(error.status === 401 ? "" : error.message, error.status !== 401));
});
status("Opening dashboard…");
openDashboard().catch((error) => showLogin(error.status === 401 ? "" : error.message, error.status !== 401));

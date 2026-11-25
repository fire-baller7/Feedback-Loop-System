const byId = (id) => document.getElementById(id);
const form = byId("survey");
const status = byId("status");
const error = byId("error");
const saveStatus = byId("save-status");
const buttons = { back: byId("back"), next: byId("next"), exit: byId("exit") };
const stages = [byId("first"), byId("second"), byId("review")];
let token = location.hash.slice(1);
if (location.hash) history.replaceState(null, "", location.pathname);
let questionnaire;
let step = 0;
let pending;
let inFlight = false;
let active = true;
let changed = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function questionControl(question) {
  if (question.kind === "rating") {
    const field = element("div", "");
    field.className = "question";
    const label = element("label", question.prompt);
    label.htmlFor = question.id;
    const select = document.createElement("select");
    select.id = select.name = question.id;
    select.add(new Option("Skip this question", ""));
    for (const [code, label] of questionnaire.rating_options) {
      const text = typeof code === "number" ? `${code} — ${label}` : label;
      select.add(new Option(text, JSON.stringify(code)));
    }
    field.append(label, select);
    return field;
  }
  const group = element("fieldset", "");
  const instructions = element("p", "Choose None or Not sure on its own.", "priority-count");
  instructions.id = "priority-help";
  const count = element("p", `0 of ${question.maximum} selected`, "priority-count");
  count.setAttribute("role", "status");
  group.setAttribute("aria-describedby", instructions.id);
  group.append(element("legend", question.prompt), instructions, count);
  for (const [code, text] of question.options) {
    const label = element("label", "");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = question.id;
    input.value = code;
    label.append(input, document.createTextNode(text));
    group.append(label);
  }
  group.addEventListener("change", () => {
    const selected = [...group.querySelectorAll("input:checked")].map((input) => input.value);
    count.textContent = priorityError(question, selected) || `${selected.length} of ${question.maximum} selected`;
  });
  return group;
}

function showStep() {
  stages.forEach((stage, index) => { stage.hidden = index !== step; });
  byId("progress").value = step + 1;
  byId("progress-label").textContent = `Step ${step + 1} of 3`;
  const title = byId("step-title");
  title.textContent = ["Questions 1–8 of 17", "Questions 9–17 of 17", "Review your answers"][step];
  byId("instructions").textContent = step === 2
    ? "Check your answers before sending. Use Back to make changes."
    : `${questionnaire.reference_period} Every question is optional.`;
  buttons.next.textContent = ["Continue", "Review answers", "Submit answers"][step];
  error.textContent = "";
  title.focus();
}

function priorityError(question, selected) {
  if (selected.length > question.maximum) return `Choose up to ${question.maximum} priorities.`;
  if (selected.length > 1 && selected.some((code) => question.exclusive.includes(code))) {
    return "Select None or Not sure on its own.";
  }
  return "";
}

function collectAnswers() {
  const fields = new FormData(form);
  const answers = {};
  for (const question of questionnaire.questions) {
    if (question.kind === "rating") {
      const value = fields.get(question.id);
      if (value) answers[question.id] = JSON.parse(value);
    } else {
      const selected = fields.getAll(question.id);
      const message = priorityError(question, selected);
      if (message) throw new Error(message);
      if (selected.length) answers[question.id] = selected;
    }
  }
  return answers;
}

function renderReview(answers) {
  stages[2].replaceChildren();
  for (const question of questionnaire.questions) {
    const value = answers[question.id];
    let label = "Skipped";
    if (Array.isArray(value)) {
      const options = new Map(question.options);
      label = value.map((code) => options.get(code)).join(", ");
    } else if (value !== undefined) {
      label = new Map(questionnaire.rating_options).get(value);
    }
    const row = element("div", "");
    row.className = "review-row";
    row.append(element("dt", question.prompt), element("dd", label));
    stages[2].append(row);
  }
}

function finish(title, message) {
  token = "";
  pending = undefined;
  changed = false;
  form.reset();
  stages[2].replaceChildren();
  byId("welcome").hidden = true;
  form.hidden = true;
  status.textContent = "";
  saveStatus.textContent = "";
  byId("result-title").textContent = title;
  byId("result-message").textContent = message;
  byId("finished").hidden = false;
  byId("finished").classList.toggle("saved", title === "Answers saved");
  byId("result-title").focus();
}

function showError(message) {
  error.textContent = message;
  error.focus();
}

async function send() {
  if (!pending) {
    pending = {
      key: crypto.randomUUID(),
      body: JSON.stringify({
        version: questionnaire.version,
        assent_version: questionnaire.assent_version,
        assent: true,
        answers: collectAnswers(),
      }),
    };
  }
  inFlight = true;
  buttons.next.disabled = buttons.exit.disabled = buttons.back.disabled = true;
  error.textContent = "";
  saveStatus.textContent = "Saving your answers…";
  buttons.next.textContent = "Saving…";
  try {
    const response = await fetch("/api/responses", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        "Idempotency-Key": pending.key,
      },
      body: pending.body,
      signal: AbortSignal.timeout(8000),
    });
    const result = await response.json();
    if (!active) return;
    if (response.ok) {
      finish("Answers saved", `Thank you. Your receipt is ${result.receipt}.`);
    } else if ([408, 429, 500, 502, 503, 504].includes(response.status)) {
      showError(result.message);
    } else if (response.status === 422) {
      pending = undefined;
      showError(result.field ? `${result.field} — ${result.message} Use Back to review your answers.` : result.message);
    } else {
      finish("Submission unavailable", result.message);
    }
  } catch {
    if (active) showError("The save could not be confirmed. Select Retry submission to check the same submission.");
  } finally {
    inFlight = false;
    if (active) {
      saveStatus.textContent = "";
      buttons.next.disabled = buttons.exit.disabled = false;
      buttons.back.disabled = Boolean(pending);
      buttons.next.textContent = pending ? "Retry submission" : "Submit answers";
    }
  }
}

byId("agree").addEventListener("click", () => {
  byId("welcome").hidden = true;
  form.hidden = false;
  showStep();
});

async function requestExit() {
  if (inFlight) return;
  const message = pending ? "The save has not been confirmed. You can stay and retry the submission."
    : "Your unsent answers will be discarded.";
  if ((changed || pending) && !await confirmChange("Leave the survey?", message, "Leave survey")) return;
  if (!active) return;
  finish("Survey closed", pending ? "You left before the save could be confirmed." : "No answers were sent.");
}
byId("decline").addEventListener("click", requestExit);
buttons.exit.addEventListener("click", requestExit);
form.addEventListener("change", () => { changed = true; });

buttons.back.addEventListener("click", () => {
  if (step === 0) {
    form.hidden = true;
    byId("welcome").hidden = false;
    byId("agree").focus();
  } else {
    step -= 1;
    showStep();
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (inFlight) return;
  try {
    if (step === 2) {
      await send();
    } else {
      if (step === 1) renderReview(collectAnswers());
      step += 1;
      showStep();
    }
  } catch (failure) {
    showError(failure.message);
  }
});

async function load() {
  if (!token) {
    status.textContent = "Open your invitation link to start the questionnaire.";
    return;
  }
  status.textContent = "Opening invitation…";
  try {
    const response = await fetch("/api/survey", {
      headers: { Authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(8000),
    });
    const result = await response.json();
    if (!active) return;
    if (!response.ok) {
      status.textContent = result.code === "demo_access_required"
        ? "Demo access has expired. Reopen the invitation link and unlock the demo."
        : result.message;
      return;
    }
    questionnaire = result;
    const date = new Intl.DateTimeFormat("en-KE", { dateStyle: "medium", timeZone: "Africa/Nairobi" });
    const windowDates = date.formatRange(new Date(result.opens_at), new Date(result.closes_at));
    const context = byId("context");
    context.textContent = `${result.school} · ${result.period} · ${windowDates}`;
    context.hidden = false;
    byId("notice").textContent = result.notice;
    byId("assent").textContent = result.assent;
    result.questions.forEach((question, index) => stages[index < 8 ? 0 : 1].append(questionControl(question)));
    byId("welcome").hidden = false;
    status.textContent = "";
    byId("welcome-title").focus();
  } catch {
    if (active) status.textContent = "The invitation could not be opened. Reopen the original invitation link to try again.";
  }
}

window.addEventListener("pagehide", () => {
  active = false;
  token = "";
  pending = undefined;
  changed = false;
  questionnaire = undefined;
  form.reset();
  stages.forEach((stage) => stage.replaceChildren());
  byId("welcome").hidden = form.hidden = byId("finished").hidden = true;
  byId("result-message").textContent = "";
  error.textContent = "";
  saveStatus.textContent = "";
  status.textContent = "Reopen the original invitation link to continue.";
});
window.addEventListener("hashchange", () => location.reload());
load();

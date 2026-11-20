const byId = (id) => document.getElementById(id);
const form = byId("survey");
const status = byId("status");
const error = byId("error");
const buttons = { back: byId("back"), next: byId("next"), exit: byId("exit") };
const stages = [byId("first"), byId("second"), byId("review")];
let token = location.hash.slice(1);
if (location.hash) history.replaceState(null, "", location.pathname);
let questionnaire;
let step = 0;
let pending;
let inFlight = false;

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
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
  group.append(element("legend", question.prompt));
  for (const [code, text] of question.options) {
    const label = element("label", "");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = question.id;
    input.value = code;
    label.append(input, document.createTextNode(text));
    group.append(label);
  }
  return group;
}

function showStep() {
  stages.forEach((stage, index) => { stage.hidden = index !== step; });
  const title = byId("step-title");
  title.textContent = ["Questions 1–8 of 17", "Questions 9–17 of 17", "Review your answers"][step];
  byId("instructions").textContent = step === 2
    ? "Check your answers before sending. Use Back to make changes."
    : `${questionnaire.reference_period} Every question is optional.`;
  buttons.next.textContent = ["Continue", "Review answers", "Submit answers"][step];
  error.textContent = "";
  title.focus();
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
      if (selected.length > question.maximum) throw new Error("Choose up to three priorities.");
      if (selected.length > 1 && selected.some((code) => question.exclusive.includes(code))) {
        throw new Error("Select None or Not sure on its own.");
      }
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
    stages[2].append(element("dt", question.prompt), element("dd", label));
  }
}

function finish(title, message) {
  token = "";
  pending = undefined;
  form.reset();
  stages[2].replaceChildren();
  byId("welcome").hidden = true;
  form.hidden = true;
  status.textContent = "";
  byId("result-title").textContent = title;
  byId("result-message").textContent = message;
  byId("finished").hidden = false;
  byId("result-title").focus();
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
  status.textContent = "Waiting for confirmation…";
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
    if (response.ok) {
      finish("Answers saved", `Thank you. Your receipt is ${result.receipt}.`);
    } else if ([408, 429, 500, 502, 503, 504].includes(response.status)) {
      error.textContent = result.message;
    } else if (response.status === 422) {
      pending = undefined;
      error.textContent = result.field ? `${result.field} — ${result.message}` : result.message;
    } else {
      finish("Submission unavailable", result.message);
    }
  } catch {
    error.textContent = "The save could not be confirmed. Retry to check the same submission.";
  } finally {
    inFlight = false;
    status.textContent = "";
    buttons.next.disabled = buttons.exit.disabled = false;
    buttons.back.disabled = Boolean(pending);
    buttons.next.textContent = pending ? "Retry submission" : "Submit answers";
  }
}

byId("agree").addEventListener("click", () => {
  byId("welcome").hidden = true;
  form.hidden = false;
  showStep();
});

byId("decline").addEventListener("click", () => finish("Survey closed", "No answers were sent."));
buttons.exit.addEventListener("click", () => finish("Survey closed", pending
  ? "You left before the save could be confirmed."
  : "No answers were sent."));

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
    error.textContent = failure.message;
  }
});

async function load() {
  if (!token) {
    status.textContent = "Open the invitation link printed by the demo.";
    return;
  }
  status.textContent = "Opening invitation…";
  try {
    const response = await fetch("/api/survey", {
      headers: { Authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(8000),
    });
    const result = await response.json();
    if (!response.ok) {
      status.textContent = result.message;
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
  } catch {
    status.textContent = "The invitation could not be opened. Reopen the original invitation link to try again.";
  }
}

window.addEventListener("hashchange", () => location.reload());
load();

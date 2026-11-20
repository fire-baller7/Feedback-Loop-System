const byId = (id) => document.getElementById(id);
const loginForm = byId("sign-in");
const signOut = byId("sign-out");
const schoolSelect = byId("school");
const periodSelect = byId("period");
const report = byId("report");
const questions = byId("questions");
const statusLine = byId("status");
const countFormat = new Intl.NumberFormat("en-KE");
let schools = [];
let reportRequest;

function status(message = "", isError = false) {
  statusLine.textContent = message;
  statusLine.classList.toggle("error", isError);
}

async function request(path, options) {
  let response;
  let data;
  try {
    response = await fetch(`/api/admin/${path}`, options);
    data = await response.json();
  } catch {
    throw new Error("The dashboard could not connect. Check that the local server is running.");
  }
  if (!response.ok) {
    const error = new Error(data.message);
    error.status = response.status;
    throw error;
  }
  return data;
}

function clearReport() {
  report.hidden = true;
  questions.replaceChildren();
  byId("total-submissions").textContent = "";
  byId("valid-responses").textContent = "";
  byId("privacy-note").textContent = "";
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

function questionRow({ id, prompt, valid_ratings: valid, mean }) {
  const row = element("li", "", "question");
  const title = element("h3", "");
  title.append(element("span", id, "question-id"), document.createTextNode(prompt));
  row.append(title);
  if (mean === null) {
    row.append(element("p", "Hidden for privacy", "suppressed"));
    return row;
  }
  const measure = element("div", "");
  const labels = element("div", "", "rating-labels");
  labels.append(
    element("span", `${mean.toFixed(2)} / 5`, "mean"),
    element("span", `${countFormat.format(valid)} valid ratings`, "rating-count"),
  );
  const bar = document.createElement("meter");
  bar.min = 1;
  bar.max = 5;
  bar.value = mean;
  bar.setAttribute("aria-label", `Average rating for ${id}`);
  measure.append(labels, bar);
  row.append(measure);
  return row;
}

function renderReport(data) {
  const tooSmall = data.total_submissions === null;
  byId("privacy-note").textContent = tooSmall
    ? `Results are hidden. A survey period needs at least ${data.minimum} submissions to display results.`
    : `Privacy minimum: ${data.minimum}. Counts and ratings are hidden if displaying them would reveal a group below this minimum.`;
  if (!tooSmall) {
    byId("total-submissions").textContent = countFormat.format(data.total_submissions);
    const valid = byId("valid-responses");
    valid.textContent = data.valid_responses === null ? "Hidden for privacy" : countFormat.format(data.valid_responses);
    valid.classList.toggle("suppressed", data.valid_responses === null);
    questions.replaceChildren(...data.questions.map(questionRow));
  }
  byId("summary").hidden = tooSmall;
  byId("ratings").hidden = !data.questions.length;
  report.hidden = false;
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
  const query = new URLSearchParams({ school: schoolSelect.value, period: periodSelect.value });
  try {
    const data = await request(`report?${query}`, { signal: controller.signal });
    if (!controller.signal.aborted) {
      renderReport(data);
      status();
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
  const data = await request("schools");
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
status("Opening dashboard…");
openDashboard().catch((error) => showLogin(error.status === 401 ? "" : error.message, error.status !== 401));

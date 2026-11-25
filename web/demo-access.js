const form = document.getElementById("demo-access");
const password = document.getElementById("access-password");
const statusLine = document.getElementById("access-status");
const unlock = form.querySelector("button");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  unlock.disabled = true;
  statusLine.classList.remove("error");
  statusLine.textContent = "Checking access…";
  try {
    const response = await fetch("/demo-access", {
      method: "POST",
      mode: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: password.value }),
      signal: AbortSignal.timeout(10000),
    });
    password.value = "";
    if (response.ok) {
      // Reload the original path and keep any invitation fragment in the browser.
      location.reload();
      return;
    }
    statusLine.textContent = (await response.json()).message;
  } catch {
    statusLine.textContent = "The demo could not be unlocked. Try again.";
  }
  statusLine.classList.add("error");
  unlock.disabled = false;
  password.focus();
});

window.addEventListener("pagehide", () => { password.value = ""; });

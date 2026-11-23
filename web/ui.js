const confirmation = document.getElementById("confirmation");

function confirmChange(title, message, acceptLabel) {
  if (typeof confirmation?.showModal !== "function") {
    return Promise.resolve(window.confirm(`${title}\n\n${message}`));
  }
  if (confirmation.open) return Promise.resolve(false);
  document.getElementById("confirmation-title").textContent = title;
  document.getElementById("confirmation-message").textContent = message;
  document.getElementById("confirmation-accept").textContent = acceptLabel;
  confirmation.returnValue = "";
  return new Promise((resolve) => {
    confirmation.addEventListener("close", () => resolve(confirmation.returnValue === "accept"), { once: true });
    confirmation.showModal();
  });
}

window.addEventListener("pagehide", () => {
  if (confirmation?.open) confirmation.close("cancel");
});

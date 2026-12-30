// Pairing must run under the existing script-src 'self' CSP, without inline script.
(() => {
  const token = new URLSearchParams(location.search).get("t");
  const form = document.getElementById("f");
  const error = document.getElementById("err");
  let busy = false;
  // The one-time token need not remain in browser history or the address bar.
  if (token) history.replaceState(null, "", location.pathname);
  async function pair(secret) {
    if (busy || !secret) return;
    busy = true;
    try {
      const response = await fetch("/api/lan/pair", {
        method: "POST",
        credentials: "same-origin",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({secret}),
      });
      if (response.ok) {
        location.replace("/");
        return;
      }
      error.textContent = "That code did not work. Check the code on your computer and try again.";
    } catch {
      error.textContent = "Could not connect. Check your Wi-Fi and try again.";
    } finally {
      busy = false;
    }
  }
  form.addEventListener("submit", event => {
    event.preventDefault();
    pair(document.getElementById("code").value);
  });
  if (token) pair(token);
})();

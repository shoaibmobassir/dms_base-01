/* The sign-in dialog an Office add-in opens (plan 25, A7 / part C).
 * It runs on the Precentis site with the person's ordinary sign-in, asks for a one-time ticket (five minutes, one use),
 * and hands it to the add-in. Not signed in yet: it sends the person through the firm's sign-in and comes back here.
 */
(function () {
  "use strict";
  function cookie(name) {
    var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : null;
  }
  function say(text) { document.getElementById("msg").textContent = text; }
  function send(payload) {
    try { Office.context.ui.messageParent(JSON.stringify(payload)); } catch (e) { say("Close this window and try again from Outlook."); }
  }

  Office.onReady(function () {
    var headers = {};
    var csrf = cookie("precentis_csrf");
    if (csrf) headers["X-CSRF-Token"] = csrf;
    // Development servers (sign-in off) act as the person chosen in the web app.
    try { var persona = localStorage.getItem("precentis.persona"); if (persona && !csrf) headers["X-Member-Id"] = persona; } catch (e) { /* ignore */ }
    fetch("/api/auth/handoff/ticket", { method: "POST", credentials: "same-origin", headers: headers })
      .then(function (r) {
        if (r.status === 401) {
          say("Signing you in…");
          // The sign-in screen offers whatever the firm uses (single sign-on, or a password and code) and comes back here.
          location.href = "/ui/?return=" + encodeURIComponent("/ui/addin/connect.html");
          return null;
        }
        return r.json().then(function (d) { if (!r.ok) throw new Error((d.detail && (d.detail.message || d.detail)) || "Sign-in failed"); return d; });
      })
      .then(function (d) { if (d && d.ticket) { say("Signed in. You can close this window."); send({ ticket: d.ticket }); } })
      .catch(function (e) { say(e.message); send({ error: e.message }); });
  });
})();

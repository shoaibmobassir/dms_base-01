// Opened in a dialog by the Word pane (plan 38, phase 6). As a top-level window on Precentis's own address it carries
// the browser's session, which the pane (framed inside Word) cannot. It asks for a one-time ticket (five minutes, one
// use) and hands it to the pane, which trades it for a session of its own. The session itself never passes through here.
(function () {
  function show(title, message, isError) {
    document.getElementById('title').textContent = title;
    var m = document.getElementById('message');
    m.textContent = message;
    m.className = isError ? 'err' : '';
  }
  function cookie(name) {
    var hit = document.cookie.split('; ').find(function (c) { return c.indexOf(name + '=') === 0; });
    return hit ? decodeURIComponent(hit.slice(name.length + 1)) : null;
  }
  function hand(ticket) {
    var payload = JSON.stringify({ ticket: ticket });
    if (window.Office && Office.context && Office.context.ui && Office.context.ui.messageParent) {
      Office.context.ui.messageParent(payload);
      show('Connected', 'You can close this window.');
    } else if (window.opener && window.opener !== window) {
      // The pane's browser stand-in (development): the opener checks this came from our address and this window.
      window.opener.postMessage(payload, window.location.origin);
      show('Connected', 'You can close this window.');
    } else {
      show('Open this from Word', 'This page finishes signing in the Word pane. Use "Sign in" in the Precentis pane in Word.');
    }
  }
  async function connect() {
    var headers = { 'X-CSRF-Token': cookie('precentis_csrf') || '' };
    // Development servers (sign-in off) act as the person chosen in the web app.
    try {
      var persona = localStorage.getItem('precentis.persona');
      if (persona && !cookie('precentis_csrf')) headers['X-Member-Id'] = persona;
    } catch (e) { /* storage blocked */ }
    var res;
    try {
      res = await fetch('/api/word/handoff/ticket', { method: 'POST', credentials: 'same-origin', headers: headers });
    } catch (err) {
      show('Could not reach Precentis', 'Check your connection and try again.', true);
      return;
    }
    if (res.status === 401) {
      show('Sign in first', 'Sign in to Precentis in this window; it comes back here to finish connecting Word.');
      document.getElementById('signin').hidden = false;
      return;
    }
    if (!res.ok) {
      show('Word cannot connect', 'The server refused (' + res.status + ').', true);
      return;
    }
    hand((await res.json()).ticket);
  }
  if (window.Office && Office.onReady) Office.onReady(connect); else connect();
})();

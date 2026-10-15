/* Precentis for Outlook (plan 25, part C): file the message you are reading into a matter.
 *
 * Signing in: the pane opens a small Precentis page in an Office dialog; that page, signed in as usual, asks the server
 * for a one-time ticket and passes it back; the pane exchanges the ticket once for a session of its own (a bearer token
 * that reaches /api/addin/ only). Filing sends the message's own MIME source, so what is filed is exactly what arrived,
 * attachments included, and the server files it the same way as an upload: once per matter, under the matter's access.
 */
(function () {
  "use strict";
  var TOKEN = "precentis.addin.token";
  var NAME = "precentis.addin.name";
  var FILED_CATEGORY = "Filed in Precentis";
  var app = function () { return document.getElementById("app"); };
  var state = { chosen: null, suggestions: [], search: [], filedIn: [], busy: false, error: "" };

  function store(key, value) { try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch (e) { /* private mode */ } }
  function read(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }

  function api(method, path, body) {
    var headers = { "Authorization": "Bearer " + read(TOKEN) };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    return fetch(path, { method: method, headers: headers, body: body === undefined ? undefined : JSON.stringify(body) }).then(function (r) {
      if (r.status === 401) { store(TOKEN, null); render(); throw new Error("Signed out — sign in again"); }
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) throw new Error((data.detail && (data.detail.message || data.detail)) || ("Request failed (" + r.status + ")"));
        return data;
      });
    });
  }

  // ── signing in ──────────────────────────────────────────────────────────────
  function signIn() {
    var url = location.origin + "/ui/addin/connect.html";
    Office.context.ui.displayDialogAsync(url, { height: 45, width: 30, displayInIframe: false }, function (res) {
      if (res.status !== Office.AsyncResultStatus.Succeeded) { state.error = "The sign-in window could not open"; render(); return; }
      var dialog = res.value;
      dialog.addEventHandler(Office.EventType.DialogMessageReceived, function (arg) {
        dialog.close();
        var msg = {};
        try { msg = JSON.parse(arg.message); } catch (e) { msg = { error: "Unexpected answer from the sign-in window" }; }
        if (!msg.ticket) { state.error = msg.error || "Sign-in did not finish"; render(); return; }
        fetch("/api/auth/handoff/exchange", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ticket: msg.ticket }) })
          .then(function (r) { return r.json().then(function (d) { if (!r.ok) throw new Error(d.detail || "Sign-in failed"); return d; }); })
          .then(function (s) { store(TOKEN, s.token); store(NAME, s.name); state.error = ""; load(); })
          .catch(function (e) { state.error = e.message; render(); });
      });
    });
  }

  function signOut() {
    fetch("/api/auth/addin/logout", { method: "POST", headers: { "Authorization": "Bearer " + read(TOKEN) } }).finally(function () {
      store(TOKEN, null); store(NAME, null); render();
    });
  }

  // ── the message ─────────────────────────────────────────────────────────────
  function item() { return Office.context.mailbox && Office.context.mailbox.item; }
  function people(it) {
    var list = [];
    function add(x) { (x || []).forEach(function (p) { if (p && p.emailAddress) list.push(p.emailAddress.toLowerCase()); }); }
    if (it.from) add([it.from]);
    add(it.to); add(it.cc);
    return list;
  }

  function load() {
    var it = item();
    if (!read(TOKEN) || !it) { render(); return; }
    state.chosen = null; state.search = []; state.error = "";
    var q = new URLSearchParams();
    if (it.internetMessageId) q.set("message_id", it.internetMessageId);
    if (it.subject) q.set("subject", it.subject);
    people(it).forEach(function (p) { q.append("people", p); });
    render(true);
    api("GET", "/api/addin/outlook/suggest?" + q.toString()).then(function (d) {
      state.filedIn = d.filed_in || []; state.suggestions = d.suggestions || [];
      state.chosen = state.suggestions.length ? state.suggestions[0].matter_id : null;
      render();
    }).catch(function (e) { state.error = e.message; render(); });
  }

  function searchMatters(q) {
    if ((q || "").trim().length < 2) { state.search = []; render(); return; }
    api("GET", "/api/addin/outlook/matters?q=" + encodeURIComponent(q.trim())).then(function (d) {
      state.search = d.items || []; render(true);
    }).catch(function (e) { state.error = e.message; render(); });
  }

  function markFiled() {
    var it = item();
    if (!it || !it.categories || !Office.context.mailbox.masterCategories) return;
    var add = function () { it.categories.addAsync([FILED_CATEGORY], function () { /* a courtesy; filing already happened */ }); };
    Office.context.mailbox.masterCategories.getAsync(function (r) {
      var have = r.status === Office.AsyncResultStatus.Succeeded && (r.value || []).some(function (c) { return c.displayName === FILED_CATEGORY; });
      if (have) { add(); return; }
      Office.context.mailbox.masterCategories.addAsync([{ displayName: FILED_CATEGORY, color: Office.MailboxEnums.CategoryColor.Preset4 }], add);
    });
  }

  function fileNow() {
    var it = item();
    if (!state.chosen || state.busy) return;
    if (!it.getAsFileAsync) { state.error = "This version of Outlook cannot hand the message to add-ins. Save it as a file and drag it into the matter instead."; render(); return; }
    state.busy = true; state.error = ""; render(true);
    it.getAsFileAsync(function (res) {
      if (res.status !== Office.AsyncResultStatus.Succeeded) { state.busy = false; state.error = "Outlook did not hand over the message"; render(); return; }
      api("POST", "/api/addin/outlook/file", { matter_id: state.chosen, eml_base64: res.value }).then(function (d) {
        state.busy = false;
        markFiled();
        state.filedIn = state.filedIn.concat([{ matter_id: d.matter.matter_id, matter_number: d.matter.matter_number, title: d.matter.title, document_id: d.document_id, doc_number: d.doc_number, just: !d.already }]);
        state.suggestions = state.suggestions.filter(function (s) { return s.matter_id !== d.matter.matter_id; });
        state.chosen = null;
        render();
      }).catch(function (e) { state.busy = false; state.error = e.message; render(); });
    });
  }

  // ── drawing ─────────────────────────────────────────────────────────────────
  function matterRow(m, reason) {
    return '<li><label><input type="radio" name="matter" value="' + esc(m.matter_id) + '"' + (state.chosen === m.matter_id ? " checked" : "") + " />" +
      '<span><span class="title">' + esc(m.title) + '</span><br><span class="num">' + esc(m.matter_number || m.matter_code || "") + "</span>" +
      (reason ? ' <span class="meta">· ' + esc(reason) + "</span>" : m.client_name ? ' <span class="meta">· ' + esc(m.client_name) + "</span>" : "") +
      "</span></label></li>";
  }

  function render(keepScroll) {
    var root = app();
    var it = item();
    var name = read(NAME);
    var head = '<header><span class="brand"><b>P</b>Precentis</span>' +
      (read(TOKEN) ? '<span class="who">' + esc(name || "") + ' · <button class="link" id="out">Sign out</button></span>' : "") + "</header>";
    if (!read(TOKEN)) {
      root.innerHTML = head + '<div class="card center stack"><p>File email into a matter without leaving Outlook.</p>' +
        '<button class="primary" id="in">Sign in to Precentis</button>' + (state.error ? '<p class="card error">' + esc(state.error) + "</p>" : "") + "</div>";
      document.getElementById("in").onclick = signIn;
      return;
    }
    if (!it) { root.innerHTML = head + '<p class="muted">Open a message to file it.</p>'; return; }
    var filed = state.filedIn.map(function (f) {
      return '<div class="card status-ok">✓ ' + (f.just ? "Filed in " : "Filed in ") + "<b>" + esc(f.title) + "</b> " +
        '<span class="num">' + esc(f.matter_number || "") + "</span>" +
        (f.doc_number ? ' · <a target="_blank" rel="noopener" href="/ui/documents/' + encodeURIComponent(f.document_id) + '">No. ' + esc(f.doc_number) + "</a>" : "") + "</div>";
    }).join("");
    var choices = state.suggestions.map(function (s) { return matterRow(s, s.reason); }).join("");
    var found = state.search.filter(function (m) { return !state.suggestions.some(function (s) { return s.matter_id === m.matter_id; }); })
      .map(function (m) { return matterRow(m, ""); }).join("");
    root.innerHTML = head +
      '<div class="card"><div class="subject">' + esc(it.subject || "(no subject)") + '</div><div class="meta">' + esc((it.from && it.from.displayName) || "") + "</div></div>" +
      (filed ? "<h2>Already filed</h2>" + '<div class="stack">' + filed + "</div>" : "") +
      "<h2>" + (filed ? "Also file in" : "File in") + "</h2>" +
      (choices ? '<ul class="choices">' + choices + "</ul>" : '<p class="muted">No suggestion yet — search for the matter.</p>') +
      '<div style="margin-top:10px"><input type="search" id="q" placeholder="Search matters by name, number or client" aria-label="Search matters" /></div>' +
      (found ? '<ul class="choices" style="margin-top:8px">' + found + "</ul>" : "") +
      '<div style="margin-top:14px"><button class="primary" id="file"' + (!state.chosen || state.busy ? " disabled" : "") + ">" +
      (state.busy ? "Filing…" : "File this email") + "</button></div>" +
      (state.error ? '<p class="card error" style="margin-top:10px">' + esc(state.error) + "</p>" : "") +
      '<p class="meta" style="margin-top:12px">Attachments are filed beside the message. Filing twice into the same matter keeps one copy.</p>';
    document.getElementById("out").onclick = signOut;
    document.getElementById("file").onclick = fileNow;
    Array.prototype.forEach.call(document.querySelectorAll('input[name="matter"]'), function (r) {
      r.onchange = function () { state.chosen = r.value; document.getElementById("file").disabled = false; };
    });
    var box = document.getElementById("q");
    var timer;
    box.oninput = function () { clearTimeout(timer); var v = box.value; timer = setTimeout(function () { searchMatters(v); }, 250); };
    if (keepScroll && state.lastQuery) { box.value = state.lastQuery; }
    box.addEventListener("input", function () { state.lastQuery = box.value; });
  }

  Office.onReady(function () {
    if (Office.context.mailbox && Office.context.mailbox.addHandlerAsync) {
      // A pinned pane follows the reader from message to message.
      Office.context.mailbox.addHandlerAsync(Office.EventType.ItemChanged, function () { state.filedIn = []; load(); });
    }
    load();
  });
})();

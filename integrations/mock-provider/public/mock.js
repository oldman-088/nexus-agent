// NEXUS mock provider page logic. Demo only: imitates a provider chat/agent UI with configurable failures.
(function () {
  "use strict";
  var params = new URLSearchParams(location.search);
  var mode = params.get("fail") || "none";
  var isAgent = !!document.querySelector("[data-agent-mode]");
  var form = document.getElementById("composer-form");
  var composer = document.getElementById("composer");
  var sendBtn = document.getElementById("send");
  var stopBtn = document.getElementById("stop");
  var messages = document.getElementById("messages");
  var indicator = document.getElementById("generating-indicator");
  var banners = document.getElementById("banners");
  var modeSelect = document.getElementById("mock-mode");
  var timer = null;
  var current = null;
  var agentStage = 0; // 0: nothing yet, 1: first turn done, 2: continued, 3: PR created
  var prCount = 0;

  function el(id) { return document.getElementById(id); }

  function applyLayout() {
    composer.id = mode === "layout_change" ? "composer-v2" : "composer";
    sendBtn.id = mode === "layout_change" ? "send-v2" : "send";
  }

  function setMode(next) {
    mode = next;
    modeSelect.value = next;
    applyLayout();
  }

  modeSelect.value = mode;
  modeSelect.addEventListener("change", function () { setMode(modeSelect.value); });
  applyLayout();

  function banner(className, id, text) {
    var div = document.createElement("div");
    div.className = "banner " + className;
    if (id) div.id = id;
    div.textContent = text;
    banners.appendChild(div);
  }

  // Opt-in (a test sets sessionStorage "mock.persist"): the conversation and a half-written answer survive a page
  // reload, as they do on a real provider. Without it a reload starts an empty chat.
  function remember(pending) {
    if (!sessionStorage.getItem("mock.persist")) return;
    var list = Array.prototype.map.call(messages.querySelectorAll(".msg"), function (m) {
      return { role: m.getAttribute("data-role"), text: m.textContent };
    });
    sessionStorage.setItem("mock.chat", JSON.stringify({ messages: list, pending: pending || null }));
  }

  function stream(reply, pos, step) {
    timer = setInterval(function () {
      if (mode === "timeout" && pos > 12) return; // stalls forever while "generating"
      pos = Math.min(reply.length, pos + 6);
      current.textContent = reply.slice(0, pos);
      remember(pos < reply.length ? { reply: reply, pos: pos, step: step } : null);
      if (pos >= reply.length) finish();
    }, step);
  }

  function restore() {
    var saved = sessionStorage.getItem("mock.persist") && sessionStorage.getItem("mock.chat");
    if (!saved) return;
    var chat = JSON.parse(saved);
    chat.messages.forEach(function (m) { addMessage(m.role, m.text); });
    if (!chat.pending) return;
    current = messages.querySelector(".msg:last-child");
    setGenerating(true);
    stream(chat.pending.reply, chat.pending.pos, chat.pending.step);
  }

  function addMessage(role, text) {
    var div = document.createElement("div");
    div.className = "msg";
    div.setAttribute("data-role", role);
    div.textContent = text;
    messages.appendChild(div);
    return div;
  }

  function setGenerating(on) {
    stopBtn.hidden = !on;
    indicator.hidden = !on;
    if (current) current.setAttribute("data-generating", on ? "true" : "false");
  }

  function finish() {
    if (timer) clearInterval(timer);
    timer = null;
    setGenerating(false);
    current = null;
    if (isAgent) afterAgentTurn();
  }

  function afterAgentTurn() {
    if (agentStage === 0) {
      agentStage = 1;
      if (mode === "tool_call_limit") el("tool-limit").hidden = false;
      el("keep-working").hidden = false;
    } else if (agentStage === 1) {
      agentStage = 2;
      el("create-pr").hidden = false;
    }
  }

  // Demo "model": when the prompt carries the NEXUS action protocol, answer with ACTION:/FINAL: lines so the
  // platform's tool flow can be tested end to end without a real provider. It is a test fixture, not a model.
  var PROTOCOL = "[NEXUS-ACTION-PROTOCOL v1]";

  function lastSection(text) {
    var best = { index: -1, label: "", body: "" };
    ["User", "Assistant", "Tool result"].forEach(function (label) {
      var marker = "\n\n" + label + ":\n";
      var i = text.lastIndexOf(marker);
      if (i === -1 && text.indexOf(label + ":\n") === 0) i = -2;
      if (i > best.index || (i === -2 && best.index === -1)) {
        var start = i === -2 ? label.length + 2 : i + marker.length;
        best = { index: i, label: label, body: text.slice(start) };
      }
    });
    return best;
  }

  function protocolReply(text) {
    var last = lastSection(text);
    if (last.label === "Tool result") {
      var raw = last.body.replace(/^OBSERVATION:\s*/, "");
      var obs = null;
      try { obs = JSON.parse(raw); } catch { /* not JSON: fall through to the plain-text answer */ }
      if (obs && obs.ok && obs.output && obs.output.result !== undefined) return "FINAL: The result is " + obs.output.result + ".";
      if (obs && obs.ok && obs.output && obs.output.iso) return "FINAL: The current time is " + obs.output.iso + ".";
      if (obs && obs.ok && obs.output && typeof obs.output.body === "string") return "FINAL: The page says: " + obs.output.body.slice(0, 120).replace(/\s+/g, " ").trim();
      if (obs && !obs.ok) return "FINAL: I could not finish that: " + ((obs.error && obs.error.code) || "tool error") + ".";
      return "FINAL: The tool returned: " + raw.slice(0, 120);
    }
    var task = last.body.trim();
    var fetchMatch = task.match(/fetch\s+(https?:\/\/\S+)/i);
    if (fetchMatch) return 'ACTION: {"tool": "http_get", "input": {"url": ' + JSON.stringify(fetchMatch[1]) + "}}";
    var calcMatch = task.match(/(?:calculate|what is)\s+([0-9(][^?]*)/i);
    if (calcMatch) return 'ACTION: {"tool": "calculator", "input": {"expression": ' + JSON.stringify(calcMatch[1].trim()) + "}}";
    if (/what time|current time/i.test(task)) return 'ACTION: {"tool": "current_time", "input": {}}';
    return "FINAL: Mock agent reply to: " + task;
  }

  function replyFor(text) {
    if (text.indexOf(PROTOCOL) !== -1) return protocolReply(text);
    return "Mock reply to: " + text + "\n\nThis is a demo answer streamed by the NEXUS mock provider.\n- first point\n- second point";
  }

  function generate(text) {
    current = addMessage("assistant", "");
    setGenerating(true);
    if (mode === "error_message") {
      setTimeout(function () {
        current.remove();
        current = null;
        setGenerating(false);
        banner("error-banner", null, "Something went wrong. Please try again.");
      }, 300);
      return;
    }
    stream(replyFor(text), 0, mode === "slow" ? 300 : 30);
  }

  function showHumanCheck(onDone) {
    var overlay = document.createElement("div");
    overlay.id = "human-check";
    overlay.innerHTML = '<div class="card" role="dialog" aria-label="Verification"><p>Verify you are human</p>' +
      '<button id="human-check-confirm" type="button">I am human</button></div>';
    document.body.appendChild(overlay);
    el("human-check-confirm").addEventListener("click", function () {
      overlay.remove();
      setMode("none");
      onDone();
    });
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var text = composer.value.trim();
    if (!text || current) return;
    if (mode === "session_expired") {
      banner("", "session-expired", "Your session has expired. Please sign in again.");
      return;
    }
    addMessage("user", text);
    composer.value = "";
    if (mode === "rate_limited") {
      banner("rate-limit", null, "Too many requests. Please slow down and try again later.");
      return;
    }
    if (mode === "verification") {
      showHumanCheck(function () { generate(text); });
      return;
    }
    generate(text);
  });

  composer.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault();
      form.requestSubmit();
    }
  });

  stopBtn.addEventListener("click", function () {
    if (timer) clearInterval(timer);
    timer = null;
    setGenerating(false);
    current = null;
  });

  if (isAgent) {
    el("keep-working").addEventListener("click", function () {
      el("keep-working").hidden = true;
      el("tool-limit").hidden = true;
      if (mode === "tool_call_limit") setMode("none");
      generate("continue");
    });
    el("create-pr").addEventListener("click", function () {
      el("create-pr").hidden = true;
      prCount += 1;
      var link = el("pr-link");
      link.href = "/pr/" + prCount;
      link.textContent = "PR #" + prCount + " opened on " + (el("repo").value || "no repository");
      link.hidden = false;
      el("feedback").hidden = false;
      agentStage = 3;
    });
    el("feedback-close").addEventListener("click", function () { el("feedback").hidden = true; });
    el("new-session").addEventListener("click", function () {
      if (timer) clearInterval(timer);
      timer = null;
      current = null;
      setGenerating(false);
      messages.textContent = "";
      banners.textContent = "";
      ["keep-working", "create-pr", "pr-link", "tool-limit", "feedback"].forEach(function (id) { el(id).hidden = true; });
      agentStage = 0;
    });
  }

  restore();
  window.__mock = { setMode: setMode, mode: function () { return mode; } };
})();

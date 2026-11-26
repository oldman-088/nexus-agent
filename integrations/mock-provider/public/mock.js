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

  function replyFor(text) {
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
    var reply = replyFor(text);
    var pos = 0;
    var step = mode === "slow" ? 300 : 30;
    timer = setInterval(function () {
      if (mode === "timeout" && pos > 12) return; // stalls forever while "generating"
      pos = Math.min(reply.length, pos + 6);
      current.textContent = reply.slice(0, pos);
      if (pos >= reply.length) finish();
    }, step);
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

  window.__mock = { setMode: setMode, mode: function () { return mode; } };
})();

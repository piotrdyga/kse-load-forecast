// Assistant page: a small chat. Sends the question, the last 10 questions and answers and a
// summary of older ones (made by the server) to /api/assistant and
// shows the answer as a chat bubble. Answers are inserted as plain text (textContent), never as
// HTML, so nothing the language model writes can run in the visitor's browser. The conversation
// lives only in this variable: nothing is stored on the server or in the browser's storage.
(function () {
  const form = document.getElementById("ask-form");
  if (!form) return;
  const box = document.getElementById("question");
  const btn = document.getElementById("ask-btn");
  const log = document.getElementById("chat-log");
  const examples = document.getElementById("examples");
  const counter = document.getElementById("counter");
  const ring = document.getElementById("ring");
  const ringFg = document.getElementById("ring-fg");
  const ringLeft = document.getElementById("ring-left");
  const max = box.maxLength;
  const perVisitor = Number(ring.dataset.max) || 1;
  const greeting = log.innerHTML;
  const KEEP = 20; // the server keeps 10 questions and answers word for word, older ones as a summary
  let history = []; // [{role: "user"|"assistant", text}]
  let summary = ""; // running summary of older turns, made by the server

  const TOOL_NAMES = {
    get_forecast_day: "prognoza na dzień",
    get_forecast_accuracy: "trafność prognoz",
    get_load_history: "historia zapotrzebowania",
    get_model_health: "monitoring modelu",
    get_final_test_results: "test końcowy",
    search_project_docs: "dokumentacja",
  };

  // Ring: the coloured arc is the share of today's questions still left.
  const CIRC = 2 * Math.PI * 52;
  ringFg.style.strokeDasharray = `${CIRC}`;
  function setRemaining(left) {
    if (typeof left !== "number") return;
    const share = Math.max(0, Math.min(1, left / perVisitor));
    ringFg.style.strokeDashoffset = `${CIRC * (1 - share)}`;
    ringLeft.textContent = String(left);
    ring.classList.toggle("low", share <= 0.25);
    ring.setAttribute("aria-label", `Pozostało ${left} z ${perVisitor} pytań na dziś`);
  }
  setRemaining(perVisitor);
  fetch("/api/assistant/limit").then((r) => r.json()).then((b) => setRemaining(b.remaining_today))
    .catch(() => {});

  function grow() {
    box.style.height = "auto";
    box.style.height = Math.min(box.scrollHeight, 160) + "px";
    box.style.overflowY = box.scrollHeight > 160 ? "auto" : "hidden";
  }
  box.addEventListener("input", () => { counter.textContent = `${box.value.length} / ${max}`; grow(); });
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
  });
  document.querySelectorAll(".chip").forEach((chip) => chip.addEventListener("click", () => {
    box.value = chip.textContent;
    box.dispatchEvent(new Event("input"));
    form.requestSubmit();
  }));
  document.getElementById("new-chat").addEventListener("click", () => {
    history = [];
    summary = "";
    log.innerHTML = greeting;
    examples.hidden = false;
    box.focus();
  });

  function bubble(kind, text, meta) {
    const div = document.createElement("div");
    div.className = "msg " + kind;
    const p = document.createElement("p");
    p.textContent = text;
    div.appendChild(p);
    if (meta) {
      const m = document.createElement("p");
      m.className = "meta";
      m.textContent = meta;
      div.appendChild(m);
    }
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
    return div;
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const question = box.value.trim();
    if (!question || btn.disabled) return;
    btn.disabled = true;
    examples.hidden = true;
    bubble("user", question);
    box.value = "";
    box.dispatchEvent(new Event("input"));
    const waiting = bubble("bot loading", "Szukam odpowiedzi w danych…");
    try {
      const res = await fetch("/api/assistant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, history, summary }),
      });
      const body = await res.json();
      waiting.remove();
      let meta = "";
      if (body.tools_used && body.tools_used.length) {
        meta = "Źródła: " + [...new Set(body.tools_used.map((t) => TOOL_NAMES[t] || t))].join(", ");
      }
      const answer = body.answer || "Brak odpowiedzi.";
      bubble(body.ok ? "bot" : "bot error", answer, meta);
      if (body.ok) {
        if (body.summarized) history = history.slice(-KEEP);
        summary = body.summary || "";
        history.push({ role: "user", text: question }, { role: "assistant", text: answer });
      }
      setRemaining(body.remaining_today);
    } catch (err) {
      waiting.remove();
      bubble("bot error", "Nie udało się połączyć z asystentem. Spróbuj za chwilę.");
    } finally {
      btn.disabled = false;
      box.focus();
    }
  });
})();

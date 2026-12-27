// Assistant page: sends the question to /api/assistant and shows the answer.
// The answer is inserted as plain text (textContent), never as HTML, so nothing the language
// model writes can run in the visitor's browser.
(function () {
  const form = document.getElementById("ask-form");
  if (!form) return;
  const box = document.getElementById("question");
  const btn = document.getElementById("ask-btn");
  const out = document.getElementById("answer");
  const counter = document.getElementById("counter");
  const max = box.maxLength;

  const TOOL_NAMES = {
    get_forecast_day: "prognoza na dzień",
    get_forecast_accuracy: "trafność prognoz",
    get_load_history: "historia zapotrzebowania",
    get_model_health: "monitoring modelu",
    get_final_test_results: "test końcowy",
    search_project_docs: "dokumentacja",
  };

  box.addEventListener("input", () => { counter.textContent = `${box.value.length} / ${max}`; });
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
  });
  document.querySelectorAll(".chip").forEach((chip) => chip.addEventListener("click", () => {
    box.value = chip.textContent;
    box.dispatchEvent(new Event("input"));
    form.requestSubmit();
  }));

  function show(text, meta, isError) {
    out.hidden = false;
    out.className = "answer" + (isError ? " error" : "");
    out.replaceChildren();
    const p = document.createElement("p");
    p.textContent = text;
    out.appendChild(p);
    if (meta) {
      const m = document.createElement("p");
      m.className = "note";
      m.textContent = meta;
      out.appendChild(m);
    }
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const question = box.value.trim();
    if (!question || btn.disabled) return;
    btn.disabled = true;
    show("Szukam odpowiedzi w danych…", null, false);
    out.classList.add("loading");
    try {
      const res = await fetch("/api/assistant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      const body = await res.json();
      const parts = [];
      if (body.tools_used && body.tools_used.length) {
        const used = [...new Set(body.tools_used.map((t) => TOOL_NAMES[t] || t))];
        parts.push("Źródła: " + used.join(", "));
      }
      if (typeof body.remaining_today === "number") {
        parts.push(`pozostało pytań dziś: ${body.remaining_today}`);
      }
      show(body.answer || "Brak odpowiedzi.", parts.join(" · "), !body.ok);
    } catch (err) {
      show("Nie udało się połączyć z asystentem. Spróbuj za chwilę.", null, true);
    } finally {
      btn.disabled = false;
    }
  });
})();

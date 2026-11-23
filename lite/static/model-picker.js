export function installModelPicker({ request }) {
  const byId = (id) => document.getElementById(id);
  const trigger = byId("model-picker-button");
  const dialog = byId("model-picker");
  const close = byId("model-picker-close");
  const search = byId("model-search");
  const options = byId("model-options");
  const feedback = byId("model-feedback");
  const customForm = byId("custom-model-form");
  const custom = byId("custom-model");
  let current = "";
  let models = [];
  let catalogRequest = 0;
  let saving = false;

  function setModel(model) {
    current = model;
    byId("composer-model").textContent = model;
    byId("model-value").textContent = model;
    trigger.title = model;
    trigger.setAttribute("aria-label", `Choose model. Current model: ${model}`);
  }

  function inform(message) {
    feedback.textContent = message;
    feedback.hidden = !message;
  }

  function renderOptions() {
    const query = search.value.trim().toLowerCase();
    const matches = models.filter((model) => model.toLowerCase().includes(query));
    const rows = [];
    function row(label, model) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.disabled = saving;
      if (model === current) button.setAttribute("aria-current", "true");
      button.addEventListener("click", () => void choose(model));
      item.append(button);
      return item;
    }
    if (!query) rows.push(row("Use app default", null));
    for (const model of matches) rows.push(row(model, model));
    if (query && !matches.length) {
      const empty = document.createElement("li");
      empty.textContent = "No matching models.";
      rows.push(empty);
    }
    options.replaceChildren(...rows);
  }

  async function choose(model) {
    if (saving) return;
    saving = true;
    inform("Saving model…");
    const controls = [close, search, custom, customForm.querySelector("button"), ...options.querySelectorAll("button")];
    for (const control of controls) control.disabled = true;
    try {
      const result = await request("/api/settings/model", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model }),
      });
      setModel(result.model);
      dialog.close();
    } catch (error) {
      inform(error.message);
    } finally {
      saving = false;
      for (const control of controls) control.disabled = false;
      if (dialog.open) {
        renderOptions();
        custom.focus();
      }
    }
  }

  trigger.addEventListener("click", async () => {
    const generation = ++catalogRequest;
    search.value = "";
    custom.value = "";
    models = current ? [current] : [];
    renderOptions();
    inform("Loading NVIDIA catalog…");
    dialog.showModal();
    try {
      const catalog = await request("/api/models");
      if (generation !== catalogRequest || !dialog.open) return;
      models = [...new Set([current, ...catalog.models].filter(Boolean))];
      if (!saving) {
        renderOptions();
        if (feedback.textContent === "Loading NVIDIA catalog…") inform("");
      }
    } catch (error) {
      if (generation === catalogRequest && dialog.open && !saving && feedback.textContent === "Loading NVIDIA catalog…") {
        inform(error.message);
      }
    }
  });
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (event) => {
    if (saving) event.preventDefault();
  });
  dialog.addEventListener("close", () => trigger.focus());
  search.addEventListener("input", renderOptions);
  customForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const model = custom.value.trim();
    if (/^[a-z0-9][a-z0-9._:/-]{0,199}$/i.test(model)) void choose(model);
    else inform("Enter a model ID such as nvidia/nemotron-3-ultra-550b-a55b.");
  });
  // Settings > Connections: model IDs saved for the picker.
  const savedList = byId("custom-models-list");
  const savedForm = byId("custom-models-form");
  const savedInput = byId("custom-models-input");
  const savedFeedback = byId("custom-models-feedback");

  function savedInform(message, error = false) {
    savedFeedback.textContent = message;
    savedFeedback.dataset.error = String(error);
    savedFeedback.hidden = !message;
  }

  function renderSaved(saved) {
    savedList.replaceChildren(...saved.map((model) => {
      const item = document.createElement("li");
      const name = document.createElement("code");
      name.textContent = model;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", `Remove ${model}`);
      remove.addEventListener("click", () => void updateSaved(
        `/api/settings/custom-models?model=${encodeURIComponent(model)}`, { method: "DELETE" }, `Removed ${model}.`));
      item.append(name, remove);
      return item;
    }));
  }

  async function updateSaved(url, options, done) {
    const controls = [savedInput, byId("custom-models-add"), ...savedList.querySelectorAll("button")];
    for (const control of controls) control.disabled = true;
    try {
      renderSaved((await request(url, options)).models);
      savedInform(done);
      return true;
    } catch (error) {
      savedInform(error.message, true);
      return false;
    } finally {
      for (const control of controls) control.disabled = false;
    }
  }

  savedForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const model = savedInput.value.trim();
    if (!/^[a-z0-9][a-z0-9._:/-]{0,199}$/i.test(model)) {
      savedInform("Enter a model ID such as nvidia/nemotron-3-ultra-550b-a55b.", true);
      return;
    }
    const added = await updateSaved("/api/settings/custom-models", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model }),
    }, `Added ${model}. Choose it from the model picker.`);
    if (added) savedInput.value = "";
  });
  request("/api/settings/custom-models").then((result) => renderSaved(result.models)).catch(() => {});

  return { setModel };
}

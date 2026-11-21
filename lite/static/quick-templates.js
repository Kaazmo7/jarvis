export function installQuickTemplates({ request, input, insertIntoChat, inform }) {
  const get = (id) => document.getElementById(id);
  const dialog = get("prompt-templates-dialog");
  const form = get("quick-template-form");
  const name = get("quick-template-name");
  const prompt = get("quick-template-prompt");
  const save = get("quick-template-save");
  const close = get("quick-template-close");
  const insert = get("quick-template-insert");
  const selection = get("quick-template-select");
  const status = get("quick-template-status");
  const entriesUrl = "/api/plugins/templates/entries";
  let templates = [];
  let enabled = false;
  let busy = false;

  function render() {
    selection.replaceChildren(...templates.map(({ title, id }) => new Option(title, id)));
    get("quick-template-use").hidden = !templates.length;
    save.textContent = enabled ? "Save as template" : "Enable and save";
  }

  function lock(value) {
    busy = value;
    for (const control of [name, prompt, save, close, insert, selection]) control.disabled = value;
  }

  get("prompt-templates-menu").addEventListener("click", async () => {
    get("composer-add-menu").hidePopover();
    name.value = "";
    prompt.value = input.value;
    templates = [];
    status.textContent = "Loading templates…";
    render();
    dialog.showModal();
    lock(true);
    try {
      const { plugins } = await request("/api/plugins");
      enabled = plugins.some((plugin) => plugin.id === "templates" && plugin.enabled);
      if (enabled) ({ entries: templates } = await request(entriesUrl));
      render();
      status.textContent = enabled ? "" : "Enable Prompt Templates to save reusable prompts on this device.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      lock(false);
      (templates.length && !input.value.trim() ? selection : name).focus();
    }
  });

  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (event) => { if (busy) event.preventDefault(); });
  dialog.addEventListener("close", () => input.focus());
  insert.addEventListener("click", () => {
    const template = templates.find(({ id }) => id === selection.value);
    if (!template) return;
    const error = insertIntoChat(template.content);
    if (error) status.textContent = error;
    else dialog.close();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    const title = name.value.trim();
    const content = prompt.value.trim();
    if (!title || !content) {
      status.textContent = "Enter a name and a prompt.";
      return;
    }
    lock(true);
    try {
      const headers = { "Content-Type": "application/json" };
      if (!enabled) {
        await request("/api/plugins/templates", { method: "PUT", headers, body: JSON.stringify({ enabled: true }) });
        enabled = true;
      }
      await request(entriesUrl, { method: "POST", headers, body: JSON.stringify({ title, content }) });
      dialog.close();
      inform("Template saved on this device.");
    } catch (error) {
      render();
      status.textContent = error.message;
      name.focus();
    } finally {
      lock(false);
    }
  });
}

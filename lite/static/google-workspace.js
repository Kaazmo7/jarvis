const route = "/api/plugins/google-workspace";

function fillList(list, values, describe) {
  list.replaceChildren(...values.map((value) => {
    const item = document.createElement("li");
    const [title, detail] = describe(value);
    const label = document.createElement("strong");
    label.textContent = title;
    const info = document.createElement("small");
    info.textContent = detail;
    item.append(label, info);
    return item;
  }));
}

export function installGoogleWorkspace({ request }) {
  const get = (id) => document.getElementById(id);
  const panel = get("google-workspace");
  const heading = get("google-heading");
  const status = get("google-status");
  const setup = get("google-setup");
  const file = get("google-client-file");
  const save = get("google-save-client");
  const connect = get("google-connect");
  const disconnect = get("google-disconnect");
  const changeClient = get("google-change-client");
  const data = get("google-data");
  const calendar = get("google-calendar");
  const inbox = get("google-inbox");
  const events = get("google-events");
  const messages = get("google-messages");
  const feedback = get("google-feedback");
  let connection = null;
  let replacing = false;
  let busy = false;
  let timer;
  let generation = 0;

  function render() {
    const state = connection?.state;
    const connecting = state === "connecting";
    const canReplace = connection?.configured && !connection.connected && !connecting;
    status.textContent = {
      unconfigured: "OAuth client required",
      disconnected: "Ready to connect",
      connecting: "Waiting for Google sign-in…",
      connected: "Connected",
      error: connection?.error || "Could not connect",
    }[state] ?? "Checking connection…";
    setup.hidden = !connection || (connection.configured && !(canReplace && replacing));
    save.disabled = busy || !file.files.length;
    changeClient.hidden = !canReplace;
    changeClient.disabled = busy;
    changeClient.setAttribute("aria-expanded", String(replacing && canReplace));
    connect.hidden = !canReplace || replacing;
    connect.disabled = busy;
    disconnect.hidden = !connection?.connected && !connecting;
    disconnect.textContent = connecting ? "Cancel sign-in" : "Disconnect";
    disconnect.disabled = busy;
    data.hidden = !connection?.connected;
    calendar.disabled = busy;
    inbox.disabled = busy;
  }

  async function refresh() {
    const showing = generation;
    const updated = await request(route + "/connection");
    if (showing === generation) update(updated);
  }

  function update(updated) {
    if (connection?.connected && !updated.connected) clearResults();
    connection = updated;
    clearTimeout(timer);
    render();
    if (updated.state === "connecting" && !panel.hidden) {
      timer = setTimeout(() => refresh().catch(() => {
        if (!panel.hidden) feedback.textContent = "Could not check sign-in. Open the plugin to retry.";
      }), 900);
    }
  }

  async function perform(action, errorMessage = null) {
    if (busy) return;
    busy = true;
    feedback.textContent = "";
    render();
    try {
      await action();
    } catch (error) {
      feedback.textContent = errorMessage ?? error.message;
    } finally {
      busy = false;
      render();
    }
  }

  function clearResults() {
    events.replaceChildren();
    messages.replaceChildren();
  }

  async function read(resource) {
    try {
      return await request(route + resource);
    } catch (error) {
      // Expired credentials can change the connection state during a read.
      await refresh().catch(() => {});
      throw error;
    }
  }

  changeClient.addEventListener("click", () => {
    replacing = !replacing;
    file.value = "";
    render();
    if (replacing) file.focus();
  });

  file.addEventListener("change", render);
  setup.addEventListener("submit", (event) => {
    event.preventDefault();
    const selected = file.files[0];
    if (!selected) return;
    void perform(async () => {
      let configuration;
      try {
        if (selected.size > 16_384) throw new Error();
        configuration = JSON.parse(await selected.text());
        if (!configuration?.installed?.client_id || !configuration.installed.client_secret) throw new Error();
      } catch {
        feedback.textContent = "Choose the JSON file for a Google Desktop OAuth client.";
        return;
      }
      update(await request(route + "/configuration", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(configuration),
      }));
      replacing = false;
      file.value = "";
    }, "Could not save the Google OAuth client configuration.");
  });

  connect.addEventListener("click", () => {
    void perform(async () => update(await request(route + "/connect", { method: "POST" })));
  });
  disconnect.addEventListener("click", () => {
    if (connection?.connected && !window.confirm("Disconnect Google Workspace and revoke this Google Cloud project's access?")) return;
    void perform(async () => {
      update(await request(route + "/disconnect", { method: "POST" }));
      clearResults();
    });
  });

  calendar.addEventListener("click", () => {
    void perform(async () => {
      const response = await read("/calendar");
      fillList(events, response.events, (event) => [
        event.title || "(Untitled event)", [event.start, event.location].filter(Boolean).join(" · "),
      ]);
      feedback.textContent = response.events.length ? "Upcoming events loaded." : "No upcoming events.";
    });
  });
  inbox.addEventListener("click", () => {
    void perform(async () => {
      const response = await read("/inbox");
      fillList(messages, response.messages, (message) => [
        message.subject || "(No subject)", [message.from, message.date].filter(Boolean).join(" · "),
      ]);
      feedback.textContent = response.messages.length ? "Recent inbox headers loaded." : "No recent inbox messages.";
    });
  });

  return {
    heading,
    show(plugin) {
      generation += 1;
      heading.textContent = plugin.name;
      panel.hidden = false;
      return perform(refresh);
    },
    hide() {
      if (panel.hidden) return;
      generation += 1;
      clearTimeout(timer);
      file.value = "";
      connection = null;
      replacing = false;
      clearResults();
      panel.hidden = true;
    },
  };
}

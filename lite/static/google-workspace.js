import { installGoogleActions } from "./google-actions.js";

const route = "/api/plugins/google-workspace";

function fillList(list, values, describe, action) {
  list.replaceChildren(...values.map((value) => {
    const item = document.createElement("li");
    const [title, detail] = describe(value);
    const control = action(value);
    const label = document.createElement(control ? "button" : "strong");
    label.textContent = title;
    if (control) {
      label.type = "button";
      label.className = "plugin-button google-result";
      label.setAttribute("aria-label", control.label);
      label.addEventListener("click", control.open);
    }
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
  const unavailable = get("google-unavailable");
  const connect = get("google-connect");
  const disconnect = get("google-disconnect");
  const data = get("google-data");
  const calendar = get("google-calendar");
  const inbox = get("google-inbox");
  const newEvent = get("google-new-event");
  const newMail = get("google-new-mail");
  const events = get("google-events");
  const messages = get("google-messages");
  const feedback = get("google-feedback");
  let connection = null;
  let busy = false;
  let timer;
  let generation = 0;

  function call(path, method = "GET", payload = undefined) {
    const options = { method };
    if (payload !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(payload);
    }
    return request(route + path, options);
  }

  const actions = installGoogleActions({
    call,
    onWrite(action) {
      if (action === "send_mail") {
        feedback.textContent = "Email sent.";
      } else {
        const message = action === "create_event" ? "Event created." : "Event updated.";
        void perform(async () => {
          try {
            await loadCalendar();
            feedback.textContent = message;
          } catch {
            feedback.textContent = `${message} Refresh the calendar to see the change.`;
          }
        });
      }
    },
    onError() { void refresh().catch(() => {}); },
  });

  function render() {
    const state = connection?.state;
    const connecting = state === "connecting";
    status.textContent = {
      unconfigured: "Sign-in unavailable",
      disconnected: "Ready to connect",
      connecting: "Waiting for Google sign-in…",
      connected: "Connected",
      error: connection?.error || "Could not connect",
    }[state] ?? "Checking connection…";
    unavailable.hidden = state !== "unconfigured";
    connect.hidden = !connection?.configured || connection.connected || connecting;
    connect.disabled = busy;
    disconnect.hidden = !connection?.connected && !connecting;
    disconnect.textContent = connecting ? "Cancel sign-in" : "Disconnect";
    disconnect.disabled = busy;
    data.hidden = !connection?.connected;
    for (const control of [calendar, inbox, newEvent, newMail]) control.disabled = busy;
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

  async function perform(action) {
    if (busy) return;
    busy = true;
    feedback.textContent = "";
    render();
    try {
      await action();
    } catch (error) {
      feedback.textContent = error.message;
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

  async function loadCalendar() {
    const showing = generation;
    const { events: upcoming } = await read("/calendar");
    if (showing !== generation) return;
    fillList(events, upcoming, (event) => [
      event.title || "Untitled event", [event.start, event.location].filter(Boolean).join(" · "),
    ], (event) => event.editable !== false && event.id && event.etag ? {
      label: `Edit event: ${event.title}`, open: () => actions.openEvent(event),
    } : null);
    feedback.textContent = upcoming.length ? "Upcoming events loaded." : "No upcoming events.";
  }

  calendar.addEventListener("click", () => {
    void perform(loadCalendar);
  });
  inbox.addEventListener("click", () => {
    void perform(async () => {
      const showing = generation;
      const { messages: recent } = await read("/inbox");
      if (showing !== generation) return;
      fillList(messages, recent, (message) => [
        message.subject || "(No subject)", [message.from, message.date].filter(Boolean).join(" · "),
      ], (message) => message.id ? {
        label: `Read email: ${message.subject}`, open: () => actions.openMessage(message),
      } : null);
      feedback.textContent = recent.length ? "Inbox loaded." : "No recent inbox messages.";
    });
  });
  newEvent.addEventListener("click", () => actions.openEvent());
  newMail.addEventListener("click", actions.compose);

  return {
    heading,
    review: actions.review,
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
      connection = null;
      clearResults();
      panel.hidden = true;
    },
  };
}

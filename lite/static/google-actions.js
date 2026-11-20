function showFields(list, fields) {
  list.replaceChildren();
  for (const [label, value, multiline] of fields) {
    const term = document.createElement("dt");
    term.textContent = label;
    const detail = document.createElement("dd");
    if (multiline) {
      const text = document.createElement("pre");
      text.textContent = value || "—";
      text.tabIndex = 0;
      detail.append(text);
    } else {
      detail.textContent = value || "—";
    }
    list.append(term, detail);
  }
}

function localTimestamp(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const part = (number) => String(number).padStart(2, "0");
  return `${date.getFullYear()}-${part(date.getMonth() + 1)}-${part(date.getDate())}T${part(date.getHours())}:${part(date.getMinutes())}:${part(date.getSeconds())}`;
}

export function installGoogleActions({ call, onWrite, onError }) {
  const get = (id) => document.getElementById("google-" + id);
  const dialog = get("dialog");
  const heading = get("dialog-title");
  const feedback = get("dialog-feedback");
  const messageView = get("message-view");
  const replyButton = get("reply");
  const mailForm = get("mail-form");
  const to = get("mail-to");
  const subject = get("mail-subject");
  const body = get("mail-body");
  const eventForm = get("event-form");
  const title = get("event-title");
  const allDay = get("event-all-day");
  const start = get("event-start");
  const end = get("event-end");
  const locationInput = get("event-location");
  const description = get("event-description");
  const review = get("action-review");
  const back = get("review-back");
  const confirm = get("review-confirm");
  const closeButton = get("dialog-close");
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const screens = { message: messageView, mail: mailForm, event: eventForm, review };
  let screen = "";
  let selectedMail = null;
  let reply = null;
  let event = null;
  let approval = null;
  let pending = false;
  let writing = false;
  let generation = 0;

  function updateControls() {
    for (const form of [mailForm, eventForm]) form.querySelector('button[type="submit"]').disabled = pending;
    confirm.disabled = pending || !approval;
    back.disabled = writing;
    closeButton.disabled = writing;
  }

  function show(screenName, label, focus = heading) {
    screen = screenName;
    heading.textContent = label;
    for (const [name, element] of Object.entries(screens)) element.hidden = name !== screen;
    closeButton.textContent = screen === "message" ? "Close" : "Cancel";
    feedback.textContent = "";
    if (!dialog.open) dialog.showModal();
    focus.focus();
    updateControls();
  }

  function showMail(original = null) {
    reply = original;
    to.value = original?.reply_to ?? "";
    subject.value = original ? (/^re:/i.test(original.subject) ? original.subject : "Re: " + original.subject) : "";
    to.readOnly = subject.readOnly = Boolean(original);
    body.value = "";
    show("mail", original ? "Reply to email" : "Compose email", original ? body : to);
  }

  function openMessage(row) {
    selectedMail = null;
    replyButton.hidden = true;
    get("message-fields").replaceChildren();
    show("message", row.subject || "(No subject)");
    feedback.textContent = "Loading message…";
    const revision = ++generation;
    void call("/inbox/" + encodeURIComponent(row.id)).then(({ message }) => {
      if (revision !== generation || !dialog.open) return;
      selectedMail = message;
      replyButton.hidden = !message.reply_to;
      heading.textContent = message.subject || "(No subject)";
      showFields(get("message-fields"), [
        ["From", message.from], ["To", message.to], ["Date", message.date],
        ["Message", message.body, true],
      ]);
      feedback.textContent = "";
    }).catch((error) => {
      if (revision === generation && dialog.open) feedback.textContent = error.message;
      onError();
    });
  }

  function setTimeFields() {
    const values = [start.value, end.value];
    for (const [index, field] of [start, end].entries()) {
      field.type = allDay.checked ? "date" : "datetime-local";
      field.value = allDay.checked ? values[index].slice(0, 10) : values[index];
    }
    get("event-timezone").textContent = allDay.checked
      ? "The end date is the first day after the event."
      : `Times use ${timeZone || "your browser's time zone"}.`;
  }

  function openEvent(item = null) {
    event = item;
    eventForm.reset();
    title.value = item?.title ?? "";
    allDay.checked = Boolean(item?.all_day);
    allDay.disabled = Boolean(item);
    setTimeFields();
    start.value = allDay.checked ? item.start : localTimestamp(item?.start);
    end.value = allDay.checked ? item.end : localTimestamp(item?.end);
    locationInput.value = item?.location ?? "";
    description.value = item?.description ?? "";
    show("event", item ? "Edit calendar event" : "New calendar event", title);
  }

  function showEditor(previous) {
    if (previous === "mail") show("mail", reply ? "Reply to email" : "Compose email", body);
    else show("event", event ? "Edit calendar event" : "New calendar event", title);
  }

  function showReview(response, previous) {
    const { action, confirmation_token: token, preview } = response;
    const isMail = action === "send_mail";
    const fieldLabels = { summary: "Title", start: "Start", end: "End", location: "Location", description: "Description" };
    const changes = preview.changed_fields?.map((field) => fieldLabels[field]).filter(Boolean).join(", ");
    approval = { token, previous, action };
    confirm.textContent = isMail
      ? (reply ? "Send reply" : "Send email")
      : (action === "create_event" ? "Create event" : "Save event changes");
    showFields(get("review-fields"), isMail ? [
      ["From", preview.from], ["To", preview.to], ["Subject", preview.subject], ["Message", preview.body, true],
    ] : [
      ...(changes ? [["Fields changing", changes]] : []),
      ["Title", preview.title],
      ["Start", preview.start], [preview.all_day ? "End (exclusive)" : "End", preview.end],
      ["All day", preview.all_day ? "Yes" : "No"], ["Location", preview.location],
      ["Description", preview.description, true], ["Guest notifications", preview.send_updates === "none" ? "None" : preview.send_updates],
    ]);
    show("review", isMail ? "Review email" : "Review calendar event");
  }

  async function prepare(resource, payload) {
    if (pending) return;
    const previous = screen;
    const revision = ++generation;
    pending = true;
    feedback.textContent = "Preparing preview…";
    updateControls();
    try {
      const response = await call(resource, "POST", payload);
      if (revision === generation && dialog.open) showReview(response, previous);
    } catch (error) {
      if (revision === generation && dialog.open) feedback.textContent = error.message;
      onError();
    } finally {
      if (revision === generation) {
        pending = false;
        updateControls();
      }
    }
  }

  // A draft Jarvis prepared in chat: load it into the editor (so Back can edit
  // it) and open the same review screen; nothing is sent until Confirm.
  function reviewDraft(response, onDone) {
    if (dialog.open || writing) return false;
    const { action, preview } = response;
    if (action === "send_mail") {
      reply = preview.reply_to_id ? { id: preview.reply_to_id } : null;
      to.value = preview.to;
      subject.value = preview.subject;
      to.readOnly = subject.readOnly = Boolean(reply);
      body.value = preview.body;
    } else {
      event = null;
      eventForm.reset();
      title.value = preview.title;
      allDay.checked = preview.all_day;
      allDay.disabled = false;
      setTimeFields();
      start.value = preview.all_day ? preview.start : localTimestamp(preview.start);
      end.value = preview.all_day ? preview.end : localTimestamp(preview.end);
      locationInput.value = preview.location;
      description.value = preview.description;
    }
    showReview(response, action === "send_mail" ? "mail" : "event");
    approval.onDone = onDone;
    return true;
  }

  replyButton.addEventListener("click", () => {
    if (selectedMail?.reply_to) showMail(selectedMail);
  });
  to.type = "email";
  mailForm.addEventListener("submit", (submit) => {
    submit.preventDefault();
    void prepare("/mail/preview", {
      to: to.value.trim(), subject: subject.value.trim(), body: body.value,
      ...(reply ? { reply_to_id: reply.id } : {}),
    });
  });
  allDay.addEventListener("change", setTimeFields);
  eventForm.addEventListener("submit", (submit) => {
    submit.preventDefault();
    const checked = allDay.checked;
    const eventTime = (input, original) => {
      if (checked) return input.value;
      if (original && input.value === localTimestamp(original)) return original;
      return new Date(input.value).toISOString();
    };
    void prepare("/calendar/preview", {
      operation: event ? "edit" : "create",
      ...(event ? { event_id: event.id, etag: event.etag } : {}),
      title: title.value.trim(), all_day: checked, location: locationInput.value, description: description.value,
      start: eventTime(start, event?.start),
      end: eventTime(end, event?.end),
    });
  });

  back.addEventListener("click", () => {
    if (!approval || writing) return;
    const { previous } = approval;
    approval = null;
    showEditor(previous);
  });
  confirm.addEventListener("click", async () => {
    if (!approval || pending) return;
    const { token, previous, action, onDone } = approval;
    approval = null;
    writing = pending = true;
    feedback.textContent = "Applying to Google…";
    updateControls();
    try {
      await call("/actions/confirm", "POST", { token });
      dialog.close();
      onWrite(action);
      onDone?.(action);
    } catch (error) {
      showEditor(previous);
      feedback.textContent = error.message;
      onError();
    } finally {
      writing = pending = false;
      updateControls();
    }
  });
  closeButton.addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (cancel) => {
    if (writing) cancel.preventDefault();
  });
  dialog.addEventListener("close", () => {
    generation += 1;
    selectedMail = reply = event = approval = null;
    pending = false;
    mailForm.reset();
    eventForm.reset();
    get("message-fields").replaceChildren();
    get("review-fields").replaceChildren();
  });

  return { openMessage, openEvent, compose: () => showMail(), review: reviewDraft };
}

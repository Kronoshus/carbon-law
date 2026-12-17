const CONFLICT_LABELS = { pending: "Pending", clear: "Clear", hold: "On hold" };
const STEP_LABELS = {
  lesson_will: "Will lesson", lesson_trust: "Trust lesson", lesson_ahcd: "Health care directive lesson",
  lesson_poa: "Power of attorney lesson", pay: "Agreement and payment", attorney_review: "Attorney review",
  client_review: "Client review", changes: "Changes", signing: "Signing", final_lesson: "Final lesson",
};
const SECTION_LABELS = {
  cliente: "Client", familia: "Family, children and guardian", bienes: "Assets, home and deeds", herederos: "Beneficiaries and shares",
  fiduciarios: "Executor, trustee and agents", salud: "Health care wishes", contacto: "Contact and questions",
};
const KIND_LABELS = { consultation: "Consultation", signing: "Signing" };
const LA_TIME = new Intl.DateTimeFormat("en-US", { timeZone: "America/Los_Angeles", dateStyle: "medium", timeStyle: "short" });

function el(tag, props, ...children) {
  const node = Object.assign(document.createElement(tag), props || {});
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

function staffFetch(path, options) {
  const headers = { Authorization: "Bearer " + getToken() };
  if (options && options.body) headers["Content-Type"] = "application/json";
  return fetch(CARBON_API_BASE + path, Object.assign({ headers }, options || {}));
}

function say(text) {
  const msg = document.getElementById("clientesMessage");
  if (msg) msg.textContent = text;
}

async function loadClients() {
  const rows = document.getElementById("clientesRows");
  if (!rows) return;
  let me = null;
  let list = [];
  try {
    me = await staffFetch("/auth/me").then((r) => r.json());
    const res = await staffFetch("/staff/journeys");
    if (!res.ok) throw new Error(String(res.status));
    list = await res.json();
  } catch (_) {
    say("Could not load the client list. Try again later.");
    return;
  }
  if (!list.length) {
    rows.replaceChildren(el("tr", { className: "empty-row" }, el("td", { colSpan: 10, textContent: "No clients yet." })));
    return;
  }
  rows.replaceChildren(...list.map((r) => {
    const open = el("button", { type: "button", className: "btn secondary sm", textContent: r.client_name });
    open.addEventListener("click", () => openClient(r.journey_id, me));
    const late = (r.late || []).map((s) => STEP_LABELS[s] || s).join(", ");
    const cells = [
      el("td", null, open),
      el("td", { textContent: String(r.day) }),
      el("td", { textContent: late, className: late ? "late" : "" }),
      el("td", { textContent: CONFLICT_LABELS[r.conflict] || r.conflict }),
      el("td", { textContent: r.datos.done + " of " + r.datos.total }),
      el("td", { textContent: r.payment.paid ? "Paid" : "Not paid" }),
      el("td", { textContent: String(r.drafts_waiting) }),
      el("td", null, ...(r.appointments || []).map((a) => el("div", { textContent: (KIND_LABELS[a.kind] || a.kind) + ": " + LA_TIME.format(new Date(a.start_utc)) }))),
      el("td", { textContent: r.questions.open + " open, " + r.questions.answered + " answered" }),
      el("td", { textContent: r.messages.unread ? r.messages.unread + " new" : (r.messages.waiting ? "Needs a reply" : ""),
                 className: r.messages.unread || r.messages.waiting ? "late" : "" }),
    ];
    return el("tr", null, ...cells);
  }));
}

/** The client's intake answers by topic: the same answers whether given in the form or to a character. */
function intakeSection(section, items) {
  return el("section", { className: "client-intake" },
    el("h4", { textContent: SECTION_LABELS[section] || section }),
    el("dl", null, ...items.flatMap((q) => [
      el("dt", { textContent: q.text + (q.required ? " (required)" : "") }),
      el("dd", { textContent: q.status === "answered" ? q.answer : (q.status === "skipped" ? "Skipped (for the attorney)" : "Not answered yet"),
                 className: q.status === "answered" ? "" : "muted" }),
    ])));
}

function questionItem(q, canAnswer) {
  const item = el("li", { className: "client-question" }, el("p", { textContent: q.question }));
  if (!canAnswer) {
    if (q.answer) item.append(el("p", null, el("strong", { textContent: "Attorney's answer: " }), q.answer));
    return item;
  }
  const box = el("textarea", { id: "respuesta-" + q.id, value: q.answer || "" });
  const send = el("button", { type: "button", className: "btn sm", textContent: q.answer ? "Change answer" : "Send answer" });
  send.addEventListener("click", async () => {
    const r = await staffFetch("/staff/attorney-questions/" + q.id + "/answer", { method: "POST", body: JSON.stringify({ answer: box.value }) });
    say(r.ok ? "Answer sent. The client sees it under Preguntas in the app." : "Could not send the answer.");
  });
  item.append(el("label", { htmlFor: box.id, textContent: "Attorney's answer" }), box, send);
  return item;
}

function messagesSection(jid, list) {
  const log = el("ol", { className: "person-messages" }, ...(list.length ? list.map((m) => el("li", { className: "person-message " + m.from },
    el("p", { className: "person-message-who", textContent: (m.from === "client" ? "Client" : (m.author || "Staff")) + " · " + LA_TIME.format(new Date(m.created_at + "Z")) }),
    el("p", { className: "person-message-body", textContent: m.body }))) : [el("li", { textContent: "No messages yet." })]));
  const box = el("textarea", { id: "personReply", maxLength: 2000 });
  const send = el("button", { type: "button", className: "btn sm", textContent: "Send reply" });
  send.addEventListener("click", async () => {
    if (!box.value.trim()) return;
    send.disabled = true;
    const r = await staffFetch("/staff/journeys/" + jid + "/messages", { method: "POST", body: JSON.stringify({ body: box.value }) });
    send.disabled = false;
    if (!r.ok) { say("Could not send the reply."); return; }
    say("Reply sent. The client sees it in the app's chat (and gets a push if they turned reminders on).");
    document.getElementById("personMessages").replaceWith(messagesSection(jid, (await r.json()).messages));
  });
  return el("section", { id: "personMessages" },
    el("h4", { textContent: "Messages with the client" }),
    el("p", { className: "hint", textContent: "The client writes from the app's \"talk to a person\" button. Replies go out under your name." }),
    log, el("label", { htmlFor: box.id, textContent: "Reply" }), box, send);
}

async function openClient(jid, me) {
  const container = document.getElementById("clienteDetail");
  if (!container) return;
  const [r, m] = await Promise.all([staffFetch("/staff/journeys/" + jid), staffFetch("/staff/journeys/" + jid + "/messages")]);
  if (!r.ok || !m.ok) { say("Could not open this client's file."); return; }
  const detail = await r.json();
  const thread = (await m.json()).messages;
  const canAnswer = Boolean(me && me.role === "attorney");
  const questions = detail.questions || [];
  const intake = detail.intake || [];
  const sections = [...new Set(intake.map((q) => q.section))];
  container.replaceChildren(
    el("h3", { textContent: detail.client_name }),
    el("h4", { textContent: "Intake (" + detail.datos.done + " of " + detail.datos.total + ")" }),
    ...sections.map((s) => intakeSection(s, intake.filter((q) => q.section === s))),
    el("h4", { textContent: "Questions for the attorney" }),
    questions.length ? el("ul", { className: "client-questions" }, ...questions.map((q) => questionItem(q, canAnswer)))
                     : el("p", { textContent: "No questions for the attorney." }),
  );
  if (!canAnswer) container.append(el("p", { textContent: "Only the attorney answers questions." }));
  container.append(messagesSection(jid, thread));
  container.hidden = false;
  loadClients();   // opening the thread marks the client's messages read
}

if (document.getElementById("clientes")) {
  // a staff phone alert links to admin.html?journey=<id>#clients
  const linked = new URLSearchParams(location.search).get("journey");
  loadClients().then(() => { if (linked) staffFetch("/auth/me").then((r) => r.json()).then((me) => openClient(linked, me)); });
}

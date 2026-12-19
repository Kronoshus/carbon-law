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
const DOC_LABELS = { will: "Will", trust: "Living trust", poa: "Financial power of attorney", ahcd: "Advance health care directive" };
const CONSENT_LABELS = { yes: "Yes", no: "No (declined AI and recording)" };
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

async function downloadFile(path, filename) {
  const r = await staffFetch(path);
  if (!r.ok) throw new Error("Could not download the file.");
  const url = URL.createObjectURL(await r.blob());
  const a = el("a", { href: url, download: filename });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function readBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

function say(text) {
  const msg = document.getElementById("clientesMessage");
  if (msg) msg.textContent = text;
}

/** Paid in full, or the payment plan (4 payments, one every 3 months): how many are paid, and a payment Stripe could not collect. */
function paymentLabel(p) {
  if (!p.paid) return "Not paid";
  if (!p.plan) return "Paid";
  const n = p.plan.payments.length;
  return "Plan: " + p.plan.paid + " of " + n + " paid" + (p.plan.status === "late" ? " (payment " + (p.plan.paid + 1) + " failed: call the client)" : "");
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
      el("td", { textContent: paymentLabel(r.payment), className: r.payment.plan && r.payment.plan.status === "late" ? "late" : "" }),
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

/** The no-AI path (Kevin, 2026-12-18): a client who said no to AI does the interview with a person at the office, and
 *  staff enter the family names, the answers and the documents here. The attorney drafts by hand and uploads the draft. */
function officeSection(jid, detail, me) {
  if (detail.consent !== "no") return [];
  const reopen = () => openClient(jid, me);
  async function post(path, body, method) {
    const r = await staffFetch("/staff/journeys/" + jid + path, { method: method || "POST", body: JSON.stringify(body || {}) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not save. Try again.");
    return data;
  }
  if (!detail.office_intake) {
    const start = el("button", { type: "button", className: "btn sm", textContent: "Do the intake at the office (no AI)" });
    start.addEventListener("click", () => post("/office-intake").then(() => { say("Intake at the office started."); reopen(); }, (e) => say(e.message)));
    return [el("section", { className: "client-office" },
      el("p", { className: "hint", textContent: "The client said no to AI and recording. A person at the office can do the interview by phone or in person and enter it here; nothing about this client goes to the AI." }),
      start)];
  }
  const box = el("section", { className: "client-office" }, el("h4", { textContent: "Intake at the office (no AI)" }));

  // 1. family names: the same conflict check as the client's names step
  if (detail.names_submitted) {
    box.append(el("p", { textContent: "Family names sent. Conflict check: " + (CONFLICT_LABELS[detail.conflict] || detail.conflict) }));
  } else {
    const names = el("textarea", { id: "officeNames", rows: 4 });
    const check = el("button", { type: "button", className: "btn sm", textContent: "Check the names for conflicts" });
    check.addEventListener("click", () => {
      const list = names.value.split("\n").map((n) => n.trim()).filter(Boolean);
      if (!list.length) return;
      post("/names", { names: list }).then((d) => { say("Names sent. Conflict check: " + (CONFLICT_LABELS[d.conflict] || d.conflict)); reopen(); }, (e) => say(e.message));
    });
    box.append(el("label", { htmlFor: names.id, textContent: "Family names (one full name per line)" }), names, check);
  }

  // 2. the intake answers and 3. the documents, once the conflict check is clear and until the payment
  const open = detail.conflict === "clear" && !detail.payment.paid;
  if (detail.names_submitted && !open && !detail.payment.paid) box.append(el("p", { textContent: "The answers and documents open once the conflict check is cleared." }));
  if (open) {
    const qs = el("div", { className: "office-answers" }, el("h5", { textContent: "Intake questions" }));
    for (const q of detail.intake || []) {
      const box2 = el("textarea", { id: "office-" + q.id, rows: 2, value: q.status === "answered" ? q.answer : "" });
      const save = el("button", { type: "button", className: "btn sm", textContent: "Save answer" });
      const skip = el("button", { type: "button", className: "btn secondary sm", textContent: "Skip (for the attorney)" });
      const put = (body) => post("/datos/" + q.id, body, "PUT").then(() => say("Saved: " + q.text), (e) => say(e.message));
      save.addEventListener("click", () => { if (box2.value.trim()) put({ answer: box2.value }); });
      skip.addEventListener("click", () => put({ skipped: true }));
      qs.append(el("div", { className: "office-question" },
        el("label", { htmlFor: box2.id, textContent: q.text + (q.required ? " (required)" : "") + (q.status === "skipped" ? " (skipped)" : "") }),
        box2, save, skip));
    }
    const chosen = detail.documents.confirmed.length ? detail.documents.confirmed : detail.documents.tentative;
    const checks = Object.keys(DOC_LABELS).map((code) => el("input", { type: "checkbox", id: "officeDoc-" + code, value: code, checked: chosen.includes(code) }));
    const docs = el("fieldset", { className: "office-documents" }, el("legend", { textContent: "Documents" }),
      ...checks.map((c) => el("label", { htmlFor: c.id }, c, " " + DOC_LABELS[c.value])));
    const choose = (confirmed) => {
      const codes = checks.filter((c) => c.checked).map((c) => c.value);
      if (!codes.length) { say("Choose at least one document."); return; }
      post("/documents", { codes, confirmed }).then(() => { say(confirmed ? "Documents confirmed. The attorney approves the scope next." : "Tentative choice saved."); reopen(); },
        (e) => say(e.message));
    };
    const tentative = el("button", { type: "button", className: "btn secondary sm", textContent: "Save as tentative" });
    const confirm = el("button", { type: "button", className: "btn sm", textContent: "Confirm documents" });
    tentative.addEventListener("click", () => choose(false));
    confirm.addEventListener("click", () => choose(true));
    docs.append(el("p", { textContent: detail.documents.confirmed.length ? "Confirmed." : (detail.documents.tentative.length ? "Tentative." : "Not chosen yet.") }), tentative, confirm);
    box.append(qs, docs);
  }

  // 4. after the payment the attorney drafts by hand: no AI drafting runs for this client
  if (detail.payment.paid && me && (me.role === "attorney" || me.role === "admin")) {
    const which = el("select", { id: "officeDraftCode" }, ...detail.documents.confirmed.map((code) => el("option", { value: code, textContent: DOC_LABELS[code] || code })));
    const file = el("input", { type: "file", id: "officeDraftFile", accept: ".docx" });
    const send = el("button", { type: "button", className: "btn sm", textContent: "Upload the draft (.docx)" });
    send.addEventListener("click", async () => {
      const f = file.files && file.files[0];
      if (!f) { say("Choose the .docx file first."); return; }
      send.disabled = true;
      try {
        const d = await post("/drafts", { code: which.value, filename: f.name, content_b64: await readBase64(f) });
        say(d.name + " v" + d.version + " uploaded. It waits in Review drafts.");
      } catch (e) { say(e.message); }
      send.disabled = false;
    });
    box.append(el("h5", { textContent: "Draft by hand (no AI)" }),
      el("p", { className: "hint", textContent: "Upload the attorney's Word draft of each document. It goes to Review drafts like any draft; the client sees it only after approval. No Spanish courtesy copy is made for this client (it is the AI's)." }),
      el("label", { htmlFor: which.id, textContent: "Document" }), which, el("label", { htmlFor: file.id, textContent: "Word file" }), file, send);
  }
  return [box];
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
    el("p", null, el("strong", { textContent: "AI and recording consent: " }), CONSENT_LABELS[detail.consent] || "Not answered yet"),
    ...officeSection(jid, detail, me),
    el("h4", { textContent: "Intake (" + detail.datos.done + " of " + detail.datos.total + ")" }),
    ...sections.map((s) => intakeSection(s, intake.filter((q) => q.section === s))),
    el("h4", { textContent: "Questions for the attorney" }),
    questions.length ? el("ul", { className: "client-questions" }, ...questions.map((q) => questionItem(q, canAnswer)))
                     : el("p", { textContent: "No questions for the attorney." }),
  );
  if (!canAnswer) container.append(el("p", { textContent: "Only the attorney answers questions." }));
  container.append(messagesSection(jid, thread));
  container.hidden = false;
  if (me && (me.role === "attorney" || me.role === "admin")) container.append(await documentsSection(jid));
  loadClients();   // opening the thread marks the client's messages read
}

const GEN_STATUS = { queued: "Waiting to start", running: "Writing…", done: "Ready for review", failed: "Failed" };

function flagList(flags) {
  if (!flags.length) return el("p", { textContent: "Made-up output check: nothing to verify." });
  const groups = new Map();                       // the same invented name in several passages is listed once, with a count
  for (const f of flags) {
    const key = f.kind + "\u0000" + f.text;
    if (groups.has(key)) groups.get(key).count += 1; else groups.set(key, { ...f, count: 1 });
  }
  return el("details", { className: "gen-flags", open: true },
    el("summary", { textContent: `Made-up output check: ${flags.length} item(s) to verify against the client's answers` }),
    el("ul", null, ...[...groups.values()].map((f) => el("li", null, el("strong", { textContent: f.kind + ": " }), f.text,
      f.count > 1 ? ` (${f.count} places)` : "",
      f.context ? el("div", { className: "flag-context", textContent: "“…" + f.context + "…”" }) : null))));
}

function generationItem(g) {
  const when = LA_TIME.format(new Date(g.created_at + "Z"));
  const item = el("li", { className: "generation " + g.status },
    el("p", null, el("strong", { textContent: g.name }), ` (template ${g.template_version ? "v" + g.template_version : "starter"}), ${when}: `,
      el("span", { className: "gen-status", textContent: g.replaced ? "Replaced by a newer version" : (GEN_STATUS[g.status] || g.status) })));
  if (g.error) item.append(el("p", { className: "error-message", textContent: g.error }));
  if (g.status === "done") {
    item.append(flagList(g.flags));
    const dl = el("button", { type: "button", className: "btn secondary sm", textContent: "Download .docx" });
    dl.addEventListener("click", () => downloadFile("/staff/drafts/" + g.document_id + "/docx", g.name + " DRAFT.docx").catch((e) => say(e.message)));
    item.append(el("div", { className: "draft-tools" }, dl, el("a", { href: "#review", className: "btn secondary sm", textContent: "Open in Review drafts" })));
  }
  return item;
}

async function documentsSection(jid) {
  const box = el("div", { className: "client-documents" }, el("h4", { textContent: "Documents (draft for attorney review)" }));
  let data;
  try {
    const r = await staffFetch("/staff/journeys/" + jid + "/generations");
    if (!r.ok) throw new Error(String(r.status));
    data = await r.json();
    if (!Array.isArray(data.documents)) throw new Error("unexpected answer");
  } catch (_) { box.append(el("p", { textContent: "Could not load this client's documents." })); return box; }
  if (!data.documents.length) box.append(el("p", { textContent: "The client has not chosen documents yet." }));
  if (data.conflict !== "clear") box.append(el("p", { textContent: "Generation opens once the conflict check is cleared." }));
  for (const d of data.documents) {
    const go = el("button", { type: "button", className: "btn sm", textContent: "Generate " + d.name, disabled: data.conflict !== "clear" });
    go.addEventListener("click", async () => {
      go.disabled = true;
      const res = await staffFetch("/staff/journeys/" + jid + "/generations", { method: "POST", body: JSON.stringify({ code: d.code }) });
      const body = await res.json().catch(() => ({}));
      say(res.ok ? d.name + ": generation started. It takes a minute or two." : (typeof body.detail === "string" ? body.detail : "Could not start the generation."));
      box.replaceWith(await documentsSection(jid));
    });
    box.append(el("p", { className: "gen-row" }, go, ` Template: ${d.template ? "firm v" + d.template.version + " (" + d.template.filename + ")" : "built-in starter (not adopted by the firm)"}`));
  }
  if (data.generations.length) box.append(el("ul", { className: "generations" }, ...data.generations.map(generationItem)));
  if (data.generations.some((g) => g.status === "queued" || g.status === "running")) {
    setTimeout(async () => { if (box.isConnected) box.replaceWith(await documentsSection(jid)); }, 4000);
  }
  return box;
}

if (document.getElementById("clientes")) {
  // a staff phone alert links to admin.html?journey=<id>#clients
  const linked = new URLSearchParams(location.search).get("journey");
  loadClients().then(() => { if (linked) staffFetch("/auth/me").then((r) => r.json()).then((me) => openClient(linked, me)); });
}

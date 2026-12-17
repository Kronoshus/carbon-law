const CONFLICT_LABELS = { pending: "Pending", clear: "Clear", hold: "On hold" };
const STEP_LABELS = {
  lesson_will: "Will lesson", lesson_trust: "Trust lesson", lesson_ahcd: "Health care directive lesson",
  lesson_poa: "Power of attorney lesson", pay: "Agreement and payment", attorney_review: "Attorney review",
  client_review: "Client review", changes: "Changes", signing: "Signing", final_lesson: "Final lesson",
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
    rows.replaceChildren(el("tr", { className: "empty-row" }, el("td", { colSpan: 9, textContent: "No clients yet." })));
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
    ];
    return el("tr", null, ...cells);
  }));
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

async function openClient(jid, me) {
  const container = document.getElementById("clienteDetail");
  if (!container) return;
  const r = await staffFetch("/staff/journeys/" + jid);
  if (!r.ok) { say("Could not open this client's file."); return; }
  const detail = await r.json();
  const canAnswer = Boolean(me && me.role === "attorney");
  const questions = detail.questions || [];
  container.replaceChildren(
    el("h3", { textContent: detail.client_name }),
    questions.length ? el("ul", { className: "client-questions" }, ...questions.map((q) => questionItem(q, canAnswer)))
                     : el("p", { textContent: "No questions for the attorney." }),
  );
  if (!canAnswer) container.append(el("p", { textContent: "Only the attorney answers questions." }));
  container.hidden = false;
  if (me && (me.role === "attorney" || me.role === "admin")) container.append(await documentsSection(jid));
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
  loadClients();
}

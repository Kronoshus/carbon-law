
const REVIEW_API = "https://carbon-law.onrender.com";
function reviewAuthHeaders() { const t = (window.CarbonAuth && window.CarbonAuth.getToken) ? window.CarbonAuth.getToken() : localStorage.getItem("carbon_token"); return t ? { "Authorization": "Bearer " + t, "Content-Type": "application/json" } : { "Content-Type": "application/json" }; }
async function reviewFetch(path, method="GET", body=null) {
  const opts = { method, headers: reviewAuthHeaders() };
  if (body) opts.body = JSON.stringify(body);
  let res;
  try { res = await fetch(REVIEW_API + path, opts); }
  catch (_) { throw new Error("Could not reach the server. Try again."); }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    if (res.status < 500 && typeof data.detail === "string") throw new Error(data.detail);
    throw new Error("The server had a problem. Try again in a minute.");
  }
  return res;
}
function formatReviewDate(value) {
  const date = new Date(String(value || "").slice(0, 10) + "T00:00:00");
  return Number.isNaN(date.getTime()) ? String(value || "") : date.toLocaleDateString("en-US", { dateStyle: "long" });
}
function appendInline(el, text) {
  // **bold** is the only inline markup a draft uses
  for (const piece of text.split(/(\*\*[^*]+\*\*)/g)) {
    if (!piece) continue;
    const bold = piece.match(/^\*\*([^*]+)\*\*$/);
    if (bold) { const strong = document.createElement("strong"); strong.textContent = bold[1]; el.appendChild(strong); }
    else el.appendChild(document.createTextNode(piece));
  }
}

function escapeRegExp(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }

// (1) Kevin 2026-12-18: beside each paragraph the AI wrote from the client's answers, the client's own words (often
// Spanish), so the attorney checks the translation before approving. Staff only: never in the document or the client's copy.
const plainLine = (s) => String(s || "").replace(/\*\*/g, "").replace(/\s+/g, " ").trim();

function sourceNote(link, answers) {
  const aside = el("aside", { className: "source-note" },
    el("p", { className: "source-note-title", textContent: "Client's own words (attorney only, not in the document)" }));
  for (const id of link.answer_ids) {
    const a = answers.find((x) => x.id === id);
    if (a) aside.append(el("p", { className: "source-q", textContent: a.question }), el("blockquote", { textContent: a.answer }));
  }
  return aside;
}

function allAnswers(sources) {
  const box = el("details", { className: "source-answers" },
    el("summary", { textContent: `All of the client's answers, in the client's words (${sources.answers.length}, attorney only)` }));
  const list = el("dl");
  for (const a of sources.answers) list.append(el("dt", { textContent: a.question }), el("dd", { textContent: a.answer }));
  box.append(list);
  return box;
}

function renderDraftContent(container, content, flags, sources) {
  const links = (sources && sources.links) || [];
  const placed = new Set();
  // the made-up output check's items (names, numbers, dates, places the AI wrote that are in no source) are marked in blue
  const flagged = [...new Set((flags || []).filter((f) => f.kind !== "AI failed" && f.text).map((f) => f.text))].sort((a, b) => b.length - a.length);
  const flagRe = flagged.length ? new RegExp("(" + flagged.map(escapeRegExp).join("|") + ")", "g") : null;
  container.replaceChildren();
  const draft = document.createElement("div");
  draft.className = "draft";
  const lines = String(content || "").split(/\n/);
  for (const line of lines) {
    if (line.trim() === "") continue;
    let el;
    if (line.startsWith("## ")) { el = document.createElement("h3"); }
    else if (line.startsWith("# ")) { el = document.createElement("h2"); }
    else { el = document.createElement("p"); }
    const text = line.replace(/^#{1,2}\s*/, "");
    // split markers
    // an item has text inside the brackets; the notice's bare "[ATTORNEY TO COMPLETE]" is not an item
    const parts = text.split(/(\[ATTORNEY TO (?:COMPLETE|CONFIRM)[^\]]+\])/g);
    for (const part of parts) {
      const m = part.match(/^\[ATTORNEY TO (COMPLETE|CONFIRM)/);
      if (m) {
        const mark = document.createElement("mark");
        mark.className = m[1].toLowerCase() === "complete" ? "complete" : "confirm";
        mark.textContent = part;
        el.appendChild(mark);
      } else if (part && flagRe) {
        for (const bit of part.split(flagRe)) {
          if (!bit) continue;
          if (flagged.includes(bit)) {
            const mark = document.createElement("mark");
            mark.className = "flag"; mark.title = "Not in the client's answers or the template: check it"; mark.textContent = bit;
            el.appendChild(mark);
          } else appendInline(el, bit);
        }
      } else if (part) {
        appendInline(el, part);
      }
    }
    const flat = plainLine(text);
    const mine = [];
    links.forEach((l, i) => { if (!placed.has(i) && flat.includes(plainLine(l.text))) { placed.add(i); mine.push(l); } });
    if (mine.length) {
      const row = document.createElement("div");
      row.className = "draft-row";
      row.append(el, ...mine.map((l) => sourceNote(l, sources.answers)));
      draft.appendChild(row);
    } else draft.appendChild(el);
  }
  const lost = links.filter((_, i) => !placed.has(i));
  if (lost.length) {
    const box = document.createElement("div");
    box.className = "source-lost";
    const p = document.createElement("p");
    p.textContent = "Notes for passages not found in this version (the text was changed):";
    box.appendChild(p);
    for (const l of lost) {
      const row = document.createElement("div");
      row.className = "draft-row";
      const q = document.createElement("p");
      q.textContent = "“" + l.text + "”";
      row.append(q, sourceNote(l, sources.answers));
      box.appendChild(row);
    }
    draft.appendChild(box);
  }
  container.appendChild(draft);
  return draft;
}

async function loadReviewQueue() {
  const rows = document.getElementById("reviewQueueRows");
  if (!rows) return;
  rows.replaceChildren();
  try {
    const res = await reviewFetch("/staff/review-queue");
    const data = await res.json();
    if (!data.length) {
      const tr = document.createElement("tr"); tr.className = "empty-row";
      const td = document.createElement("td"); td.colSpan = 2; td.textContent = "No drafts are waiting for review.";
      tr.appendChild(td); rows.appendChild(tr);
    }
    for (const item of data) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn secondary sm";
      btn.textContent = item.client_name;
      btn.addEventListener("click", () => openReview(item));
      td.appendChild(btn);
      if (item.drafts_ready < item.drafts_expected) {
        const span = document.createElement("span");
        span.className = "drafting-label";
        span.textContent = stillDrafting(item);
        td.appendChild(span);
      }
      if (item.late) {
        const span = document.createElement("span");
        span.className = "late-label";
        span.textContent = "Late";
        td.appendChild(span);
      }
      tr.appendChild(td);
      const td2 = document.createElement("td");
      td2.textContent = item.due ? formatReviewDate(item.due) : "";
      tr.appendChild(td2);
      rows.appendChild(tr);
    }
  } catch (e) {
    const msg = document.getElementById("reviewMessage");
    if (msg) { msg.className = "error-message"; msg.textContent = "Could not load the review queue. " + e.message; }
  }
}

// Kevin 2026-12-19 (option A): a journey is listed while its drafts are being written; it is approved only when all are ready
function stillDrafting(item) { return `Still drafting: ${item.drafts_ready} of ${item.drafts_expected} ready`; }

let currentReviewItem = null;
async function openReview(item) {
  currentReviewItem = item;
  const detail = document.getElementById("reviewDetail");
  if (!detail) return;
  detail.hidden = false;
  const title = document.getElementById("reviewTitle");
  if (title) title.textContent = item.client_name;
  detail.replaceChildren();
  // buttons container
  for (const doc of item.documents) {
    const card = document.createElement("div");
    card.className = "card";
    const h = document.createElement("h3");
    h.textContent = doc.name + " v" + doc.version;
    card.appendChild(h);
    const draftWrap = document.createElement("div");
    card.appendChild(draftWrap);
    try {
      const res = await reviewFetch("/staff/drafts/" + doc.id);
      const d = await res.json();
      if (d.flags && d.flags.length) card.insertBefore(flagList(d.flags), draftWrap);
      if (d.sources) {
        if (d.sources.linked === false) card.insertBefore(el("p", { className: "error-message",
          textContent: "The AI could not link the paragraphs to the client's answers for this draft. Compare the draft with all of the client's answers below." }), draftWrap);
        if (d.sources.answers.length) card.insertBefore(allAnswers(d.sources), draftWrap);
      }
      const draft = renderDraftContent(draftWrap, d.content, d.flags, d.sources);
      // download, on its own row under the draft
      const tools = document.createElement("div");
      tools.className = "draft-tools";
      const dl = document.createElement("button");
      dl.type = "button"; dl.className = "btn secondary sm"; dl.textContent = "Download .docx";
      dl.addEventListener("click", async () => {
        const r = await reviewFetch("/staff/drafts/" + doc.id + "/docx");
        const blob = await r.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = doc.name + ".docx"; a.click();
        URL.revokeObjectURL(url);
      });
      tools.appendChild(dl);
      // or the attorney's corrected Word file, as the next version
      const file = document.createElement("input");
      file.type = "file"; file.accept = ".docx"; file.id = "docx-" + doc.id;
      const fileLabel = document.createElement("label");
      fileLabel.htmlFor = file.id; fileLabel.textContent = "Corrected Word file";
      const up = document.createElement("button");
      up.type = "button"; up.className = "btn secondary sm"; up.textContent = "Upload corrected .docx";
      up.addEventListener("click", async () => {
        const msg = document.getElementById("reviewMessage");
        if (!file.files || !file.files[0]) { if (msg) msg.textContent = "Choose the corrected .docx first."; return; }
        try {
          await reviewFetch("/staff/drafts/" + doc.id + "/docx", "POST", { filename: file.files[0].name, content_b64: await readBase64(file.files[0]) });
        } catch (e) { if (msg) msg.textContent = String(e.message || e); return; }
        await loadReviewQueue();
        const fresh = (await (await reviewFetch("/staff/review-queue")).json()).find((r) => r.journey_id === item.journey_id);
        if (fresh) await openReview(fresh);
      });
      tools.append(fileLabel, file, up);
      card.appendChild(tools);
      // upload
      const taLabel = document.createElement("label");
      taLabel.htmlFor = "draft-" + doc.id; taLabel.textContent = "Corrected text";
      card.appendChild(taLabel);
      const ta = document.createElement("textarea");
      ta.id = "draft-" + doc.id;
      ta.value = d.content;
      card.appendChild(ta);
      const saveBtn = document.createElement("button");
      saveBtn.type = "button"; saveBtn.className = "btn sm"; saveBtn.textContent = "Upload corrected version";
      saveBtn.addEventListener("click", async () => {
        await reviewFetch("/staff/drafts/" + doc.id + "/versions", "POST", { content: ta.value });
        await openReview(item);
      });
      card.appendChild(saveBtn);
    } catch (e) { draftWrap.className = "error-message"; draftWrap.textContent = "Could not open this draft. " + e.message; }
    detail.appendChild(card);
  }
  // approve / changes controls
  const controls = document.createElement("div");
  controls.className = "card";
  const actions = document.createElement("div");
  actions.className = "review-actions";
  const noteLabel = document.createElement("label");
  noteLabel.htmlFor = "reviewDraftNote"; noteLabel.textContent = "Note when requesting changes";
  const note = document.createElement("textarea");
  note.id = "reviewDraftNote";
  const reqBtn = document.createElement("button");
  reqBtn.type = "button"; reqBtn.className = "btn secondary"; reqBtn.textContent = "Request changes";
  reqBtn.addEventListener("click", async () => {
    await reviewFetch("/staff/journeys/" + item.journey_id + "/review", "POST", { decision: "changes", note: note.value });
    await loadReviewQueue();
  });
  const apprBtn = document.createElement("button");
  apprBtn.type = "button"; apprBtn.className = "btn"; apprBtn.textContent = "Approve";

  apprBtn.addEventListener("click", async () => {
    const msg = document.getElementById("reviewMessage");
    try {
      await reviewFetch("/staff/journeys/" + item.journey_id + "/review", "POST", { decision: "approve" });
    } catch (e) {                                   // e.g. a cited section that is not on the verified list
      if (msg) msg.textContent = String(e.message || e);
      return;
    }
    if (msg) msg.textContent = "";
    await loadReviewQueue();
    detail.hidden = true;
  });
  controls.appendChild(noteLabel);
  controls.appendChild(note);
  actions.appendChild(reqBtn);
  actions.appendChild(apprBtn);
  // approval waits for every expected draft, then for every [ATTORNEY TO COMPLETE] item in them; say why when it is blocked
  const drafting = item.drafts_ready < item.drafts_expected;
  const open = detail.querySelectorAll(".draft mark.complete").length;
  apprBtn.disabled = drafting || open > 0;
  if (drafting) {
    const again = el("button", { type: "button", className: "btn secondary sm", textContent: "Check again" });
    again.addEventListener("click", async () => {
      await loadReviewQueue();
      const fresh = (await (await reviewFetch("/staff/review-queue")).json()).find((r) => r.journey_id === item.journey_id);
      if (fresh) await openReview(fresh);
    });
    actions.append(el("p", { className: "drafting-label", textContent: stillDrafting(item) }), again);
  } else if (open) {
    const why = document.createElement("p");
    why.textContent = `Complete the ${open === 1 ? "yellow [ATTORNEY TO COMPLETE] item" : `${open} yellow [ATTORNEY TO COMPLETE] items`} to approve.`;
    actions.appendChild(why);
  }
  controls.appendChild(actions);
  detail.appendChild(controls);
}

// (2) Spanish courtesy copies of approved documents, for Spanish-speaking clients. The client sees one only after the
// matter's attorney, an admin, or the reviewer the attorney names approves it here.
const COURTESY_STATUS = { queued: "Waiting to translate", running: "Translating…", ready: "Ready for review", failed: "Failed", approved: "Approved" };

function courtesyStatus(c) {
  return c.status === "approved" ? `Approved by ${c.approved_by}` : (COURTESY_STATUS[c.status] || c.status);
}

async function loadCourtesy() {
  const rows = document.getElementById("courtesyRows");
  if (!rows) return;
  rows.replaceChildren();
  try {
    const data = await (await reviewFetch("/staff/courtesy-copies")).json();
    if (!data.length) rows.append(el("tr", { className: "empty-row" }, el("td", { colSpan: 4, textContent: "No courtesy translations yet." })));
    for (const c of data) {
      const open = el("button", { type: "button", className: "btn secondary sm", textContent: c.client_name });
      open.addEventListener("click", () => openCourtesy(c.document_id));
      rows.append(el("tr", null, el("td", null, open), el("td", { textContent: `${c.name} v${c.version}` }),
        el("td", { textContent: courtesyStatus(c) + (c.flags ? ` · ${c.flags} to check` : "") }),
        el("td", { textContent: c.reviewer ? c.reviewer.name : "The attorney" })));
    }
  } catch (e) {
    const msg = document.getElementById("courtesyMessage");
    if (msg) { msg.className = "error-message"; msg.textContent = "Could not load the courtesy translations. " + e.message; }
  }
}

async function openCourtesy(docId) {
  const box = document.getElementById("courtesyDetail");
  const msg = document.getElementById("courtesyMessage");
  if (!box) return;
  box.hidden = false;
  box.replaceChildren();
  const act = async (fn) => {
    try { await fn(); if (msg) { msg.className = ""; msg.textContent = ""; } }
    catch (e) { if (msg) { msg.className = "error-message"; msg.textContent = String(e.message || e); } return; }
    await loadCourtesy();
    await openCourtesy(docId);
  };
  let c;
  try { c = await (await reviewFetch("/staff/courtesy-copies/" + docId)).json(); }
  catch (e) { box.append(el("p", { className: "error-message", textContent: "Could not open this translation. " + e.message })); return; }
  const card = el("div", { className: "card courtesy-card" },
    el("h3", { textContent: `${c.name} v${c.version} — Spanish courtesy copy for ${c.client_name}` }),
    el("p", { textContent: courtesyStatus(c) + " · Reviewer: " + (c.reviewer ? c.reviewer.name : "the matter's attorney") }),
    el("p", { textContent: "The top of the copy says, in both languages: " }),
    el("blockquote", { lang: "es", textContent: c.notice.es }), el("blockquote", { textContent: c.notice.en }));
  if (c.error) card.append(el("p", { className: "error-message", textContent: c.error }));
  if (c.flag_list.length) {
    card.append(el("details", { className: "gen-flags", open: true },
      el("summary", { textContent: `Translation check: ${c.flag_list.length} item(s) to verify (names must stay exactly as in the English, numbers as written)` }),
      el("ul", null, ...c.flag_list.map((f) => el("li", null, el("strong", { textContent: f.kind + ": " }), f.text,
        el("div", { className: "flag-context", lang: "es", textContent: "“" + f.context + "”" }))))));
  }
  if (c.units.length) {
    const table = el("table", { className: "courtesy-units" },
      el("thead", null, el("tr", null, el("th", { scope: "col", textContent: "English (controls)" }), el("th", { scope: "col", textContent: "Spanish (courtesy)" }))));
    const body = el("tbody");
    for (const u of c.units) body.append(el("tr", null, el("td", { textContent: u.en }), el("td", { lang: "es", textContent: u.es })));
    table.append(body);
    card.append(el("div", { className: "table-wrap" }, table));
  }
  const tools = el("div", { className: "review-actions" });
  if (c.status === "ready" || c.status === "approved") {
    const dl = el("button", { type: "button", className: "btn secondary sm", textContent: "Download Spanish .docx" });
    dl.addEventListener("click", () => downloadFile("/staff/courtesy-copies/" + docId + "/docx", c.name + " (Spanish courtesy copy).docx")
      .catch((e) => { if (msg) msg.textContent = e.message; }));
    tools.append(dl);
  }
  if (c.can_assign) {
    const staff = await reviewFetch("/staff").then((r) => r.json()).catch(() => []);
    const pick = el("select", { id: "courtesyReviewer" }, el("option", { value: "", textContent: "The matter's attorney" }),
      ...staff.map((s) => el("option", { value: s.id, textContent: `${s.name} · ${s.role}`, selected: !!c.reviewer && c.reviewer.id === s.id })));
    const save = el("button", { type: "button", className: "btn secondary sm", textContent: "Name reviewer" });
    save.addEventListener("click", () => act(() => reviewFetch("/staff/courtesy-copies/" + docId + "/reviewer", "PUT", { reviewer_id: pick.value || null })));
    const again = el("button", { type: "button", className: "btn secondary sm", textContent: "Translate again" });
    again.addEventListener("click", () => act(() => reviewFetch("/staff/courtesy-copies/" + docId + "/retry", "POST")));
    tools.append(el("label", { htmlFor: "courtesyReviewer", textContent: "Who reviews the translation" }), pick, save, again);
  }
  if (c.can_approve && c.status === "ready") {
    const approve = el("button", { type: "button", className: "btn", textContent: "Approve translation for the client" });
    approve.addEventListener("click", () => act(() => reviewFetch("/staff/courtesy-copies/" + docId + "/approve", "POST")));
    tools.append(approve);
  } else if (c.status === "ready") {
    tools.append(el("p", { textContent: "Only the matter's attorney, an admin, or the reviewer the attorney names can approve this translation." }));
  }
  card.append(tools);
  box.append(card);
}

function initReview() {
  loadReviewQueue();
  loadCourtesy();
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initReview);
else initReview();
window.addEventListener("hashchange", () => { if (location.hash === "#review") { loadReviewQueue(); loadCourtesy(); } });

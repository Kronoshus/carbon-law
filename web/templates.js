// Document templates (admin.html#templates): the firm's own Word templates per document type, uploaded as new versions.
// Generation (Clients screen) fills the newest version; without an upload it uses the built-in starter template.
const TPL_DATE = new Intl.DateTimeFormat("en-US", { timeZone: "America/Los_Angeles", dateStyle: "medium", timeStyle: "short" });

function templateSay(text) {
  const msg = document.getElementById("templatesMessage");
  if (msg) msg.textContent = text;
}

function templateCard(k) {
  const current = k.versions[0];
  const fileInput = el("input", { type: "file", accept: ".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document", id: "tpl-" + k.kind });
  const upload = el("button", { type: "button", className: "btn sm", textContent: current ? "Upload new version" : "Upload firm template" });
  upload.addEventListener("click", async () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) { templateSay("Choose a .docx file first."); return; }
    upload.disabled = true;
    try {
      const r = await staffFetch("/staff/doc-templates/" + k.kind, { method: "POST",
        body: JSON.stringify({ filename: file.name, content_b64: await readBase64(file) }) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) { templateSay(typeof data.detail === "string" ? data.detail : "Could not upload the template."); return; }
      const cites = (data.fields && data.fields.unverified_cites) || [];
      templateSay(`${k.name}: version ${data.version} uploaded. It fills ${data.fields.fields.length} field(s) and ${data.fields.ai} AI passage(s).`
        + (cites.length ? ` It cites section(s) ${cites.join(", ")}, which are not on the verified list: approval stays blocked until they are verified.` : ""));
      await loadTemplates();
    } finally { upload.disabled = false; }
  });
  const starter = el("button", { type: "button", className: "btn secondary sm", textContent: "Download starter template" });
  starter.addEventListener("click", () => downloadFile("/staff/doc-templates/" + k.kind + "/starter", k.kind + "-starter.docx").catch((e) => templateSay(e.message)));
  const history = k.versions.map((v) => {
    const dl = el("button", { type: "button", className: "btn secondary sm", textContent: "Download" });
    dl.addEventListener("click", () => downloadFile("/staff/doc-templates/versions/" + v.id, v.filename).catch((e) => templateSay(e.message)));
    return el("li", null, `v${v.version}${v === current ? " (in use)" : ""}: ${v.filename}, ${v.uploaded_by}, ${TPL_DATE.format(new Date(v.uploaded_at + "Z"))} `, dl);
  });
  return el("div", { className: "card template-card" },
    el("h3", { textContent: k.name }),
    el("p", { textContent: current ? `In use: version ${current.version} (${current.filename}).` : "In use: the built-in starter template (not adopted by the firm)." }),
    el("div", { className: "template-tools" }, el("label", { htmlFor: fileInput.id, textContent: "Word file (.docx)" }), fileInput, upload, starter),
    history.length ? el("ul", { className: "template-versions" }, ...history) : null);
}

async function loadTemplates() {
  const list = document.getElementById("templateCards");
  if (!list) return;
  let data;
  try {
    const r = await staffFetch("/staff/doc-templates");
    if (!r.ok) throw new Error(String(r.status));
    data = await r.json();
  } catch (_) { templateSay("Could not load the templates. Try again later."); return; }
  list.replaceChildren(...data.kinds.map(templateCard));
  const fields = document.getElementById("templateFields");
  if (fields) fields.replaceChildren(...Object.entries(data.fields).map(([id, q]) => el("li", null, el("code", { textContent: "{{" + id + "}}" }), " " + q)));
}

if (document.getElementById("templates")) {
  loadTemplates();
}

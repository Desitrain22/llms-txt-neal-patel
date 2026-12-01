// Owner editor (D3). Sends only what the owner changed, so untouched pages keep updating from the site.
(() => {
  const editor = document.getElementById("editor");
  if (!editor) return;
  const reordered = new Set(); // sections whose order the owner changed

  document.querySelectorAll(".ed-list").forEach((list) =>
    Sortable.create(list, {
      group: "sections", handle: ".handle", animation: 150,
      onEnd: (e) => { reordered.add(e.from.dataset.section); reordered.add(e.to.dataset.section); },
    }));

  function overrides() {
    const out = [];
    document.querySelectorAll(".ed-list").forEach((list) => {
      const section = list.dataset.section;
      [...list.querySelectorAll(".ed-item")].forEach((li, position) => {
        const o = { url: li.dataset.url };
        const title = li.querySelector(".ed-title").value.trim();
        const desc = li.querySelector(".ed-desc").value.trim();
        if (title !== li.dataset.genTitle) o.title = title;
        if (desc !== li.dataset.genDesc) o.description = desc;
        if (section !== li.dataset.genSection) o.section = section;
        if (li.querySelector(".ed-hide").checked) o.hidden = true;
        if (reordered.has(section)) o.position = position;
        if (Object.keys(o).length > 1) out.push(o);
      });
    });
    document.querySelectorAll(".ed-hidden .ed-item").forEach((li) => {
      if (li.querySelector(".ed-keep-hidden").checked) out.push({ url: li.dataset.url, hidden: true });
    });
    return out;
  }

  function changed(id) {
    const el = document.getElementById(id);
    return el.value.trim() === el.dataset.generated ? null : el.value.trim();
  }

  document.getElementById("save-btn").addEventListener("click", async () => {
    const status = document.getElementById("save-status");
    status.textContent = "Saving…";
    const res = await fetch(editor.dataset.save, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ overrides: overrides(), name: changed("ed-name"), summary: changed("ed-summary") }),
    });
    const body = await res.json();
    if (!res.ok) { status.textContent = body.error ? body.error.message : "Save failed"; return; }
    status.textContent = body.version ? `Saved as v${body.version}` : "No changes";
    if (body.version) setTimeout(() => window.location.reload(), 600);
  });
})();

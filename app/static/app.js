// Small progressive enhancements: tabs, copy, download. Everything works without JS except these buttons.
document.addEventListener("click", (e) => {
  const tab = e.target.closest("[data-tab]");
  if (tab) {
    const card = tab.closest(".card");
    card.querySelectorAll("[data-tab]").forEach((t) => t.classList.toggle("active", t === tab));
    card.querySelectorAll("[data-panel]").forEach((p) => (p.hidden = p.dataset.panel !== tab.dataset.tab));
  }
  const copy = e.target.closest("[data-copy]");
  if (copy) {
    navigator.clipboard.writeText(document.querySelector(copy.dataset.copy).textContent.trim());
    const label = copy.textContent;
    copy.textContent = "Copied";
    setTimeout(() => (copy.textContent = label), 1200);
  }
  const dl = e.target.closest("[data-download]");
  if (dl) {
    const blob = new Blob([document.querySelector(dl.dataset.download).textContent], { type: "text/plain" });
    const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: dl.dataset.filename });
    a.click();
    URL.revokeObjectURL(a.href);
  }
});

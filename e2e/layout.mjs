/** Runs inside the page. Lists everything that sticks out, is cut off, breaks inside a word or is too small to tap. */
export function measure() {
  const out = [];
  const wide = document.documentElement.scrollWidth - innerWidth;
  const label = (e) => `<${e.tagName.toLowerCase()} class="${String(e.className?.baseVal ?? e.className).slice(0, 30)}"> "${(e.textContent ?? "").trim().slice(0, 40)}"`;
  if (wide > 0) out.push(`scrolls sideways by ${wide}px`);
  for (const e of document.querySelectorAll("body *")) {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    if (s.visibility === "hidden" || !r.width || !r.height || e.closest(".sr, .skip, svg, option, .lightbox")) continue;
    if (r.right > innerWidth + 1) out.push(`beyond the right edge: ${label(e)}`);
    if (["hidden", "clip"].includes(s.overflowX) && e.scrollWidth > e.clientWidth + 1 && !e.matches(".compare, .bar, .report-card, .gate-art, .name, .shot, .marker")) out.push(`cut off: ${label(e)}`);
    if (e.matches("a.btn, button, .tabs-bottom a, .icon-btn") && r.height < 36) out.push(`small button (${Math.round(r.height)}px): ${label(e)}`);
    const own = [...e.childNodes].filter((n) => n.nodeType === 3 && n.data.trim());
    if (!own.length) continue;
    const box = e.closest(".card, .receipt, .note, .tile, .filters button, .btn, .badge");
    for (const text of own) {
      const range = document.createRange();
      range.selectNodeContents(text);
      const words = range.getBoundingClientRect();
      if (box && words.right > box.getBoundingClientRect().right - parseFloat(getComputedStyle(box).paddingRight) / 2 + 1) out.push(`text runs over the edge of its box: ${label(e)}`);
      // a short word that needs two lines was broken in the middle
      for (const m of text.data.matchAll(/[\p{L}\d₹,.-]+/gu)) {
        if (m[0].length > 22) continue;
        range.setStart(text, m.index);
        range.setEnd(text, m.index + m[0].length);
        const lines = new Set([...range.getClientRects()].filter((q) => q.width > 0.5).map((q) => Math.round(q.top)));
        if (lines.size > 1 && !e.matches(".mono, .mono *")) out.push(`word broken over two lines, "${m[0]}": ${label(e)}`);
      }
    }
  }
  return [...new Set(out)];
}

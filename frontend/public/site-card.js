// Export only the public prompt. Never use the selected chapter, search or account.
(function () {
  const button = document.querySelector("[data-card]");
  if (!button || !document.createElement("canvas").getContext) return;
  button.hidden = false;
  button.onclick = function () {
    const canvas = document.createElement("canvas");
    canvas.width = 1080;
    canvas.height = 1350;
    const ctx = canvas.getContext("2d");
    if (!ctx) { button.hidden = true; return; }
    const { card, book, prompt } = button.dataset;
    // Shrink each block to its allotted area, including long titles and author credits.
    function block(value, y, height, size, family, color) {
      let lines;
      do {
        ctx.font = size + "px " + family;
        lines = [""];
        for (const word of value.split(/\s+/)) {
          const next = (lines.at(-1) + " " + word).trim();
          if (lines.at(-1) && ctx.measureText(next).width > 880) lines.push(word);
          else lines[lines.length - 1] = next;
        }
        if (lines.length * size * 1.18 <= height && lines.every(line => ctx.measureText(line).width <= 880)) break;
        size -= 2;
      } while (size > 12);
      ctx.fillStyle = color;
      lines.forEach((line, i) => ctx.fillText(line, 540, y + (i - (lines.length - 1) / 2) * size * 1.18, 880));
    }
    const ink = "#33273b", plum = "#723456";
    ctx.fillStyle = "#fdf4e2";
    ctx.fillRect(0, 0, 1080, 1350);
    ctx.strokeStyle = "#aa7567";
    ctx.lineWidth = 2;
    ctx.strokeRect(44, 44, 992, 1262);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    block("✦   BOOK CLUB   ✦", 134, 60, 32, "Arial", plum);
    block(card, 312, 230, 84, "Georgia, serif", ink);
    block(book, 505, 130, 38, "Arial", plum);
    ctx.fillStyle = "#aa7567";
    ctx.fillRect(450, 604, 180, 3);
    block(prompt, 885, 464, 64, "Georgia, serif", ink);
    block("mothli.com", 1214, 86, 52, "Georgia, serif", plum);
    const save = document.createElement("a");
    save.download = "mothli-" + location.pathname.split("/").pop() + ".png";
    save.href = canvas.toDataURL("image/png");
    save.click();
  };
})();

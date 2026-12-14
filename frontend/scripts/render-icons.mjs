// Run from frontend/ with librsvg and ImageMagick. The square is the native app icon
// (mothli-mobile/scripts/moth-assets.mjs): 62% of the canvas for the 76-unit drawing.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const icon = readFileSync("public/mothli-icon.svg", "utf8");
function render(svg, size, file) {
  execFileSync("rsvg-convert", ["-w", String(size), "-o", file], { input: svg });
}
for (const size of [180, 192, 512]) render(icon, size, `public/mothli-icon-${size}.png`);

// In tiny tabs the app icon's normal stroke would be a third of a pixel.
const dir = mkdtempSync(join(tmpdir(), "mothli-tab-"));
try {
  const files = [16, 32, 48].map((size) => {
    const file = join(dir, `${size}.png`);
    const tab = icon.replace('viewBox="0 0 1024 1024"', 'viewBox="142 142 740 740"')
      .replace('stroke-width="2.6"', `stroke-width="${size === 16 ? 5 : 3.6}"`);
    render(tab, size, file);
    return file;
  });
  execFileSync("magick", [...files, "public/favicon.ico"]);
} finally {
  rmSync(dir, { recursive: true, force: true });
}

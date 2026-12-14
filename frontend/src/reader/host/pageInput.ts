// Keyboard and trackpad fallback for a focused WebView. Native shortcuts can take
// priority, but the book also lives inside an iframe with its own event targets.
export function pageDirection(event: KeyboardEvent): -1 | 0 | 1 {
  if (event.defaultPrevented || event.isComposing || event.metaKey || event.altKey || event.ctrlKey) return 0;
  if (event.key === " ") return event.shiftKey ? -1 : 1;
  if (event.shiftKey) return 0;
  switch (event.key) {
    case "ArrowRight": case "PageDown": return 1;
    case "ArrowLeft": case "PageUp": return -1;
    default: return 0;
  }
}

/** Scroll deltas include a long inertial tail on trackpads. One turn per gesture. */
export function horizontalTurns() {
  let last = -Infinity;
  let distance = 0;
  let turned = false;
  return (event: WheelEvent) => {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey
      || Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return 0;
    event.preventDefault();
    if (event.timeStamp - last > 160) {
      distance = 0;
      turned = false;
    }
    last = event.timeStamp;
    if (turned) return 0;
    distance += event.deltaX * (event.deltaMode === 2 ? 60 : event.deltaMode === 1 ? 16 : 1);
    if (Math.abs(distance) < 48) return 0;
    turned = true;
    return Math.sign(distance);
  };
}

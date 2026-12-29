/**
 * Lightweight passive scroll-activity tracker.
 * Stamps `data-sf-scrolling="true"` on any actively scrolling container and clears it
 * ~720ms after scrolling settles. Throttles timer resets so rapid 120Hz wheel ticks
 * do near-zero main-thread work.
 */

let installed = false;

export function installScrollActivityTracker(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;

  const timers = new WeakMap<Element, number>();
  const lastTouch = new WeakMap<Element, number>();

  const onScroll = (event: Event) => {
    const raw = event.target;
    const el =
      raw instanceof Element
        ? raw
        : raw === document
          ? document.scrollingElement
          : null;
    if (!el || !(el instanceof HTMLElement)) return;

    // Ignore non-scrollable containers
    if (el.scrollHeight <= el.clientHeight && el.scrollWidth <= el.clientWidth) return;

    const now = performance.now();
    const alreadyActive = el.dataset.sfScrolling === "true";
    if (!alreadyActive) {
      el.dataset.sfScrolling = "true";
    } else if (now - (lastTouch.get(el) ?? 0) < 120) {
      return;
    }
    lastTouch.set(el, now);

    const prev = timers.get(el);
    if (prev !== undefined) window.clearTimeout(prev);

    const next = window.setTimeout(() => {
      delete el.dataset.sfScrolling;
      timers.delete(el);
      lastTouch.delete(el);
    }, 720);
    timers.set(el, next);
  };

  window.addEventListener("scroll", onScroll, { capture: true, passive: true });
}

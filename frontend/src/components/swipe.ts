/** Which way a finger went: 1 for a swipe to the left (onwards), -1 to the right (back), 0 for none. */
export function swipeDirection(dx: number, dy: number): -1 | 0 | 1 {
  // far enough, and clearly sideways: scrolling the page up or down is no swipe
  if (Math.abs(dx) < 60 || Math.abs(dx) < 2 * Math.abs(dy)) return 0;
  return dx < 0 ? 1 : -1;
}

/**
 * Swiping left or right with one finger:
 *
 *   @touchstart=${swipe.start} @touchend=${(e) => move(swipe.end(e))} @touchcancel=${swipe.cancel}
 */
export class Swipe {
  private from?: { x: number; y: number };

  start = (e: TouchEvent) => {
    const touch = e.touches[0];
    // two fingers zoom
    this.from = e.touches.length === 1 && touch ? { x: touch.clientX, y: touch.clientY } : undefined;
  };

  end = (e: TouchEvent): -1 | 0 | 1 => {
    const from = this.from;
    const touch = e.changedTouches[0];
    this.from = undefined;
    if (!from || !touch) return 0;
    return swipeDirection(touch.clientX - from.x, touch.clientY - from.y);
  };

  cancel = () => {
    this.from = undefined;
  };
}

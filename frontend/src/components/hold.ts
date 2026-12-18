/**
 * Holding a finger on something for a moment (to change it), as on the ESP32
 * display; a short tap stays a tap. Use one per element type:
 *
 *   @pointerdown=${(e) => hold.down(e, () => edit(x))}
 *   @pointermove=${hold.move} @pointerup=${hold.cancel} @pointercancel=${hold.cancel}
 *   @click=${() => hold.consumed() || tap(x)}
 *   @contextmenu=${hold.noMenu}
 */
export class Hold {
  private timer?: ReturnType<typeof setTimeout>;
  private fired = false;
  private x = 0;
  private y = 0;

  constructor(private readonly ms = 550) {}

  down = (e: PointerEvent, onHold: () => void) => {
    this.fired = false;
    this.x = e.clientX;
    this.y = e.clientY;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      this.fired = true;
      onHold();
    }, this.ms);
  };

  /** moving the finger (scrolling) is no hold */
  move = (e: PointerEvent) => {
    if (Math.hypot(e.clientX - this.x, e.clientY - this.y) > 10) clearTimeout(this.timer);
  };

  cancel = () => clearTimeout(this.timer);

  /** In the click handler: true when the click ends a hold (so it is no tap). */
  consumed = () => {
    const fired = this.fired;
    this.fired = false;
    return fired;
  };

  /** Touch screens open a menu on a long press; not here. */
  noMenu = (e: Event) => e.preventDefault();
}

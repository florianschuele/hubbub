import { html, nothing } from "lit";

/**
 * How an emoji is drawn here. The stored pictures leave out the variation selector (the
 * display's font has one form only), so some ("🗑", "🛏", "🍽") would come out as
 * black-and-white symbols in a browser; this asks for the colored emoji.
 */
export const shown = (icon: string) => ([...icon].length === 1 ? `${icon}\ufe0f` : icon);

/** A task's or reward's picture next to its title (the title says what it is). */
export const picture = (icon: string | null | undefined) =>
  icon ? html`<span class="picture" aria-hidden="true">${shown(icon)}</span>` : nothing;

export interface PictureGrid {
  /** what to offer (see pictureChoices) */
  pictures: readonly string[];
  current: string | null | undefined;
  /** the label of the first choice, no chosen picture ("Automatic", "None") */
  none: string;
  /** explains that choice */
  noneTitle?: string;
  /** what the grid is for, for screen readers */
  label: string;
  /** the chosen emoji, or null */
  pick: (icon: string | null) => void;
}

/** A compact grid of pictures to tap, one of them marked as chosen. */
export function pictureGrid({ pictures, current, none, noneTitle, label, pick }: PictureGrid) {
  const choice = (icon: string | null, text: string, title?: string) =>
    html`<button type="button" role="radio" class=${icon ? "" : "none"}
      aria-checked=${(current || null) === icon ? "true" : "false"} title=${title ?? ""}
      @click=${() => pick(icon)}>${text}</button>`;
  return html`<div class="picture-grid" role="radiogroup" aria-label=${label}>
    ${choice(null, none, noneTitle)}
    ${pictures.map((icon) => choice(icon, shown(icon)))}
  </div>`;
}

import { html } from "lit";
import { styleMap } from "lit/directives/style-map.js";

import { initials } from "../data/chores";
import type { Member } from "../data/types";

export const avatar = (member: Member | undefined, size: "" | "large" = "") =>
  html`<span class="avatar ${size}" title=${member?.name ?? ""}
    style=${styleMap({ "--avatar-color": member?.color ?? "#9e9e9e" })}
    aria-hidden="true">${initials(member?.name ?? "?")}</span>`;

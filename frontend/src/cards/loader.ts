/**
 * Lovelace cards, the light part: Home Assistant loads this file on every
 * page, so it has no dependencies. It lists the cards in the card picker and
 * loads the real cards (hubbub-cards.js) only once one is actually shown.
 */

interface CardConfig {
  type: string;
  [key: string]: unknown;
}

type Inner = HTMLElement & { setConfig(config: CardConfig): void; hass?: unknown };

const MEMBER = { name: "member", selector: { text: {} } };
const TITLE = { name: "title", selector: { text: {} } };

const CARDS: [type: string, name: string, description: string, schema: object[]][] = [
  ["hubbub-today-card", "Hubbub: Today", "Weather, today's schedule and what is due.", [TITLE, MEMBER]],
  [
    "hubbub-agenda-card",
    "Hubbub: Agenda",
    "The coming days of the family calendar.",
    [TITLE, MEMBER, { name: "days", selector: { number: { min: 1, max: 31, mode: "box" } } }],
  ],
  [
    "hubbub-tasks-card",
    "Hubbub: Tasks",
    "Tasks due today, to check off.",
    [TITLE, MEMBER, { name: "upcoming", selector: { boolean: {} } }],
  ],
  ["hubbub-points-card", "Hubbub: Points", "Everyone's points.", [TITLE]],
  [
    "hubbub-meals-card",
    "Hubbub: Meals",
    "What there is to eat in the next days.",
    [TITLE, { name: "days", selector: { number: { min: 1, max: 14, mode: "box" } } }],
  ],
  [
    "hubbub-shopping-card",
    "Hubbub: Shopping list",
    "A shopping list to check off and add to.",
    [TITLE, { name: "list", selector: { text: {} } }],
  ],
];

// next to this file, with the same ?v= so both change together
const cardsUrl = import.meta.url.replace(/hubbub-cards-loader\.js/, "hubbub-cards.js");
let loading: Promise<unknown> | undefined;
const load = () => (loading ??= import(/* @vite-ignore */ cardsUrl));

for (const [type, , , schema] of CARDS) {
  class Card extends HTMLElement {
    private inner?: Inner;
    private config?: CardConfig;
    private state?: unknown;

    static getConfigForm() {
      return { schema };
    }

    static getStubConfig() {
      return {};
    }

    setConfig(config: CardConfig) {
      if (!config || typeof config !== "object") throw new Error("Invalid configuration");
      this.config = config;
      this.inner?.setConfig(config);
      void this.mount();
    }

    set hass(hass: unknown) {
      this.state = hass;
      if (this.inner) this.inner.hass = hass;
    }

    getCardSize() {
      return type === "hubbub-points-card" ? 2 : 4;
    }

    private async mount() {
      if (this.inner) return;
      await load();
      if (this.inner) return;
      const inner = document.createElement(`${type}-impl`) as Inner;
      inner.setConfig(this.config!);
      if (this.state) inner.hass = this.state;
      this.inner = inner;
      this.append(inner);
    }
  }
  if (!customElements.get(type)) customElements.define(type, Card);
}

const registry = ((window as unknown as { customCards?: object[] }).customCards ??= []);
for (const [type, name, description] of CARDS) {
  if (!registry.some((c) => (c as { type: string }).type === type)) {
    registry.push({
      type,
      name,
      description,
      preview: true,
      documentationURL: "https://github.com/florianschuele/hubbub",
    });
  }
}

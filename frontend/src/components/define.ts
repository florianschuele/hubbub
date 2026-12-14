/**
 * Define a custom element once. After Hubbub is updated, Home Assistant may load
 * the new bundle into a page that still runs the old one; defining a name twice
 * throws, so the old element stays until the page reloads.
 */
export function define(name: string, element: CustomElementConstructor): void {
  if (!customElements.get(name)) customElements.define(name, element);
}

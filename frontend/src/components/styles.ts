import { css } from "lit";

/** Look and feel shared by all views; follows the HA theme through its CSS variables. */
export const sharedStyles = css`
  :host {
    display: block;
    color: var(--primary-text-color, #212121);
    font-family: var(--ha-font-family-body, Roboto, system-ui, sans-serif);
  }
  .card {
    background: var(--ha-card-background, var(--card-background-color, #fff));
    border-radius: var(--ha-card-border-radius, 12px);
    border: 1px solid var(--ha-card-border-color, var(--divider-color, #e0e0e0));
    padding: 16px;
    margin-bottom: 16px;
  }
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }
  h2 {
    margin: 0;
    font-size: 1.25rem;
    font-weight: 500;
  }
  .actions {
    display: flex;
    gap: 4px;
  }
  .empty {
    color: var(--secondary-text-color, #727272);
    padding: 8px 0;
  }
  input,
  select {
    font: inherit;
    color: inherit;
    background: var(--secondary-background-color, #f5f5f5);
    border: 1px solid var(--divider-color, #e0e0e0);
    border-radius: 8px;
    padding: 8px 10px;
    min-height: 20px;
  }
  input:focus-visible,
  select:focus-visible,
  button:focus-visible {
    outline: 2px solid var(--primary-color, #03a9f4);
    outline-offset: 1px;
  }
  button {
    font: inherit;
    cursor: pointer;
    border-radius: 8px;
    border: none;
    min-height: 36px;
    padding: 0 12px;
    background: none;
    color: inherit;
  }
  button.primary {
    background: var(--primary-color, #03a9f4);
    color: var(--text-primary-color, #fff);
    min-width: 44px;
  }
  button.text {
    color: var(--primary-color, #03a9f4);
  }
  button.danger {
    color: var(--error-color, #db4437);
  }
  button.icon {
    min-width: 36px;
    font-size: 1.3em;
    color: var(--secondary-text-color, #727272);
  }
  button.chip {
    border: 1px solid var(--divider-color, #e0e0e0);
    border-radius: 18px;
    background: var(--card-background-color, #fff);
  }
  button.chip.active {
    background: var(--primary-color, #03a9f4);
    border-color: var(--primary-color, #03a9f4);
    color: var(--text-primary-color, #fff);
  }
`;

/** A task's or reward's picture, and the grid to choose one (components/pictures.ts). */
export const pictureStyles = css`
  .picture {
    flex: none;
    width: 1.4em;
    font-size: 1.4em;
    line-height: 1;
    text-align: center;
  }
  .picture-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .picture-grid button {
    min-width: 40px;
    height: 40px;
    min-height: 40px;
    padding: 0;
    font-size: 1.35em;
    line-height: 1;
    border: 1px solid var(--divider-color, #e0e0e0);
    background: var(--card-background-color, #fff);
  }
  .picture-grid button.none {
    padding: 0 12px;
    font-size: 0.9em;
  }
  .picture-grid button[aria-checked="true"] {
    border-color: var(--primary-color, #03a9f4);
    box-shadow: inset 0 0 0 1px var(--primary-color, #03a9f4);
  }
  button.picture-slot {
    flex: none;
    width: 40px;
    height: 40px;
    min-height: 40px;
    padding: 0;
    font-size: 1.4em;
    line-height: 1;
  }
  button.picture-slot.empty {
    border: 1px dashed var(--divider-color, #bdbdbd);
    color: var(--secondary-text-color, #727272);
    font-size: 1.1em;
  }
`;

/** Round member badge with initials in the member's color. */
export const avatarStyles = css`
  .avatar {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex: none;
    width: 28px;
    height: 28px;
    border-radius: 50%;
    font-size: 12px;
    font-weight: 600;
    color: #fff;
    background: var(--avatar-color, #9e9e9e);
  }
  .avatar.large {
    width: 72px;
    height: 72px;
    font-size: 28px;
  }
  .points {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    padding: 0 8px;
    border-radius: 10px;
    font-size: 0.85em;
    background: var(--amber-color, #ffc107);
    color: #3e2c00;
    white-space: nowrap;
  }
`;

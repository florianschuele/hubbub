/** Settings of one wall tablet (kept on the tablet) and the night-mode rules. */

import { localDay } from "./agenda";

export interface WallSettings {
  night: boolean;
  /** "HH:MM", local time; the range may wrap over midnight */
  from: string;
  to: string;
  /** reload the page once a night, while dimmed */
  reload: boolean;
  /** the shopping list shown, or the first one */
  list: string | null;
}

export const DEFAULT_WALL_SETTINGS: WallSettings = {
  night: true,
  from: "22:00",
  to: "06:30",
  reload: true,
  list: null,
};

const KEY = "hubbub.wall.settings";
const RELOADED_KEY = "hubbub.wall.reloaded";
export const RELOAD_HOUR = 3;

export function loadWallSettings(storage: Storage = localStorage): WallSettings {
  try {
    return { ...DEFAULT_WALL_SETTINGS, ...JSON.parse(storage.getItem(KEY) ?? "{}") };
  } catch {
    return { ...DEFAULT_WALL_SETTINGS };
  }
}

export function saveWallSettings(settings: WallSettings, storage: Storage = localStorage): void {
  storage.setItem(KEY, JSON.stringify(settings));
}

const minutes = (hhmm: string) => {
  const [h, m] = hhmm.split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
};

/** Whether night mode applies at this time. */
export function isNight(now: Date, settings: WallSettings): boolean {
  if (!settings.night) return false;
  const current = now.getHours() * 60 + now.getMinutes();
  const from = minutes(settings.from);
  const to = minutes(settings.to);
  if (from === to) return false;
  return from < to ? current >= from && current < to : current >= from || current < to;
}

/** Whether to reload now: once a night, at 3 o'clock, while dimmed. */
export function shouldReload(
  now: Date,
  settings: WallSettings,
  dimmed: boolean,
  storage: Storage = localStorage,
): boolean {
  if (!settings.reload || !dimmed || now.getHours() !== RELOAD_HOUR) return false;
  const today = localDay(now);
  if (storage.getItem(RELOADED_KEY) === today) return false;
  storage.setItem(RELOADED_KEY, today);
  return true;
}

/** Move the night clock a little every minute so nothing burns in. */
export function burnInOffset(now: Date): { x: number; y: number } {
  const step = now.getHours() * 60 + now.getMinutes();
  return { x: ((step * 37) % 81) - 40, y: ((step * 53) % 61) - 30 };
}

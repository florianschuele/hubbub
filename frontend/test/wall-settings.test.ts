import { describe, expect, it } from "vitest";

import { burnInOffset, DEFAULT_WALL_SETTINGS, isNight, loadWallSettings, shouldReload } from "../src/data/wall-settings";

class MemoryStorage implements Storage {
  private data = new Map<string, string>();
  get length() { return this.data.size; }
  clear() { this.data.clear(); }
  getItem(key: string) { return this.data.get(key) ?? null; }
  key(i: number) { return [...this.data.keys()][i] ?? null; }
  removeItem(key: string) { this.data.delete(key); }
  setItem(key: string, value: string) { this.data.set(key, value); }
}

const at = (h: number, m = 0, day = 15) => new Date(2026, 11, day, h, m);

describe("wall night mode", () => {
  it("wraps over midnight", () => {
    const s = DEFAULT_WALL_SETTINGS;
    expect([at(21, 59), at(22), at(2), at(6, 29), at(6, 30), at(12)].map((d) => isNight(d, s))).toEqual([
      false, true, true, true, false, false,
    ]);
    expect(isNight(at(13), { ...s, from: "12:00", to: "14:00" })).toBe(true);
    expect(isNight(at(23), { ...s, night: false })).toBe(false);
  });

  it("reloads once a night, at three, only while dimmed", () => {
    const storage = new MemoryStorage();
    const s = DEFAULT_WALL_SETTINGS;
    expect(shouldReload(at(3, 1), s, false, storage)).toBe(false);
    expect(shouldReload(at(2, 59), s, true, storage)).toBe(false);
    expect(shouldReload(at(3, 1), s, true, storage)).toBe(true);
    expect(shouldReload(at(3, 2), s, true, storage)).toBe(false);
    expect(shouldReload(at(3, 1, 16), s, true, storage)).toBe(true);
    expect(shouldReload(at(3, 1, 17), { ...s, reload: false }, true, storage)).toBe(false);
  });

  it("keeps settings on the tablet and survives garbage", () => {
    const storage = new MemoryStorage();
    storage.setItem("hubbub.wall.settings", "{not json");
    expect(loadWallSettings(storage)).toEqual(DEFAULT_WALL_SETTINGS);
    storage.setItem("hubbub.wall.settings", JSON.stringify({ from: "21:00" }));
    expect(loadWallSettings(storage).from).toBe("21:00");
    expect(loadWallSettings(storage).to).toBe("06:30");
  });

  it("moves the night clock within a small box", () => {
    for (let m = 0; m < 24 * 60; m += 7) {
      const { x, y } = burnInOffset(new Date(2026, 11, 15, 0, m));
      expect(Math.abs(x)).toBeLessThanOrEqual(40);
      expect(Math.abs(y)).toBeLessThanOrEqual(30);
    }
    expect(burnInOffset(at(1, 0))).not.toEqual(burnInOffset(at(1, 1)));
  });
});

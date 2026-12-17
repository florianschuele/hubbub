/**
 * External calendars hidden on this device. Each phone, tablet and browser
 * decides for itself (school holidays on the parents' phones, but not on the
 * wall, for example); admins add the calendars once for the household.
 */

const KEY = "hubbub.calendars.hidden";

export function hiddenCalendars(storage: Storage | undefined = globalThis.localStorage): Set<string> {
  try {
    const value: unknown = JSON.parse(storage?.getItem(KEY) ?? "[]");
    return new Set(Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

export function setCalendarHidden(
  id: string,
  hidden: boolean,
  storage: Storage = globalThis.localStorage,
): Set<string> {
  const ids = hiddenCalendars(storage);
  if (hidden) ids.add(id);
  else ids.delete(id);
  storage.setItem(KEY, JSON.stringify([...ids]));
  return ids;
}

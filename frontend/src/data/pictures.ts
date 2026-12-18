/**
 * Pictures to choose for a task or a reward. The ESP32 display shows them to children who
 * cannot read yet, and it can only draw the emoji in its icon font, so these are the same
 * lists, in the same order, as TASK_PICTURES and REWARD_PICTURES in
 * custom_components/hubbub/domain/display.py (tests/domain/test_display.py compares them).
 * One code point each: no joined or skin-toned emoji, no variation selectors.
 */

/** Chores: teeth, trash, laundry, bed, table, school bag, homework, music, pets, … */
export const TASK_PICTURES: readonly string[] = [
  "🪥", "🗑", "🧺", "🛏", "🍽", "🎒", "📚", "🎵", "🐶", "🐱", "🐰", "🐟",
  "🌱", "🧹", "🧸", "🚿", "🛁", "🧼", "👕", "👟", "💊", "📬", "🛒", "🍳",
];

/** Rewards: treats, screen time, games, toys, outings, staying up later, pocket money, … */
export const REWARD_PICTURES: readonly string[] = [
  "🍦", "🍭", "🍕", "🍔", "🧁", "📺", "🎮", "🍿", "🎲", "🧸", "📖", "🎧",
  "🎨", "⚽", "🎡", "🦁", "🏊", "🚲", "⛺", "🌙", "💰", "🎁", "🏆",
];

/**
 * What a chooser offers: the list, and in front of it a picture the record already has
 * that is not in the list (set elsewhere), so saving without touching it keeps it.
 */
export function pictureChoices(pictures: readonly string[], current: string | null | undefined): string[] {
  return current && !pictures.includes(current) ? [current, ...pictures] : [...pictures];
}

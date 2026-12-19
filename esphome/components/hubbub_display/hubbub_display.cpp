#include "hubbub_display.h"

#include <algorithm>
#include <cstdio>

#include "esphome/components/json/json_util.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"
#if defined(USE_ESP32) && defined(CONFIG_SPIRAM)
#include "esp_heap_caps.h"
#endif
#ifdef USE_API
#include "esphome/components/api/api_server.h"
#endif

namespace esphome::hubbub_display {

static const char *const TAG = "hubbub_display";

static const int FORMAT = 1;
static const int KIND_TASK = 0;
static const int KIND_ITEM = 1;
static const int KIND_PICK = 2;     // a member chip on the tasks tab
static const int KIND_MEMBER = 3;   // a member on the today tab
static const int KIND_ADD_OPEN = 4;   // the "+" on the shopping tab
static const int KIND_ADD_CLOSE = 5;
static const int KIND_ADD_LIST = 6;   // a list on the add sheet
static const int KIND_ADD_MODE = 7;   // pictures or keyboard
static const int KIND_QUICK = 8;      // a picture on the add sheet
static const int KIND_FORM_OPEN = 9;  // a "+" for a note, task or event (index: FORM_*)
static const int KIND_CHOICE = 10;    // a chip on the sheet (index: CHOICE_* * CHOICE_STRIDE + n)
static const int KIND_SEND = 11;      // the big check mark under the choices
static const int KIND_MEAL = 12;      // a meal with ingredients (index: day * MEAL_STRIDE + n)
static const int KIND_REWARD = 13;    // a reward on the tasks tab (index into rewards_)
static const int KIND_WISHES = 14;    // "Wishes" for an adult on the tasks tab
static const int KIND_NOTE = 15;      // a note on the today tab (held to change it)
static const int KIND_EVENT = 16;     // an event (index: day * EVENT_STRIDE + n), held to change it
static const int KIND_DELETE = 17;    // the trash on a sheet that changes something
static const int KIND_HOME = 18;      // on the home tab (index: thing * HOME_STRIDE + HOME_*)
static const int KIND_VIEW = 19;      // List, Day or Week on the calendar tab (index: VIEW_*)
static const int KIND_DAY_STEP = 20;  // the arrows over the day view (index: 0 back, 1 on)
static const int KIND_OPEN_DAY = 21;  // a day's name or event in the week view (index: day)
static const int KIND_ADD_WHO = 22;   // a face on the add sheet (index: member, or ASK_AGAIN)
static const size_t ASK_AGAIN = SIZE_MAX;  // the chosen face at the top: back to "Who are you?"
static const int VIEW_LIST = 0;
static const int VIEW_DAY = 1;
static const int VIEW_WEEK = 2;
static const int GRID_HOUR = 40;          // pixels an hour takes on the time grid
static const int GRID_MIN_BLOCK = 24;     // the smallest event on it, so its title shows
static const size_t GRID_MAX_BLOCKS = 64; // per view, to keep the objects few
static const uint32_t NOW_RED = 0xff453a;
static const uint32_t BIRTHDAY = 0xff6f91;
static const size_t HOME_STRIDE = 4;
static const int HOME_SWITCH = 0;
static const int HOME_DOWN = 1;
static const int HOME_UP = 2;
static const float HOME_STEP = 0.5f;          // degrees per tap on - or +
static const uint32_t HOME_SEND_MS = 1200;    // after the last tap on - or +
static const uint32_t YELLOW = 0xf6c945;      // a light that is on
static const uint32_t WARM = 0xf28c38;        // a thermostat that heats
static const int FORM_SHOP = 0;
static const int FORM_NOTE = 1;
static const int FORM_TASK = 2;
static const int FORM_EVENT = 3;
static const int FORM_MEAL = 4;    // a meal's ingredients to a shopping list
static const int FORM_DECIDE = 5;  // an adult grants or declines wishes
static const int FORM_ITEM = 6;    // a shopping item renamed or deleted
static const int FORM_PLAN = 7;    // a meal planned, changed or deleted (with an adult's PIN)
static const int STEP_PIN = 0;
static const int STEP_TEXT = 1;
static const int STEP_DETAILS = 2;
static const size_t CHOICE_STRIDE = 100;
static const size_t CHOICE_MEMBER = 0;
static const size_t CHOICE_DAY = 1;   // n = 0: no date (tasks), n > 0: week day n - 1
static const size_t CHOICE_HOUR = 2;  // n = 0: all day, else the hour FIRST_HOUR + n - 1
static const size_t CHOICE_MINUTE = 3;
static const size_t CHOICE_COLOR = 4;
static const size_t CHOICE_ADULT = 5;
static const size_t CHOICE_EVERYONE = 6;  // nobody in particular
static const size_t CHOICE_LIST = 7;      // the list for a meal's ingredients
static const size_t CHOICE_YES = 8;       // grant wish n
static const size_t CHOICE_NO = 9;        // decline wish n
static const size_t CHOICE_SLOT = 10;     // which meal of the day: MEAL_SLOTS[n]
static const size_t CHOICE_COOK = 11;     // who cooks: n = 0 nobody, else member n - 1
static const size_t CHOICE_FORM = 12;     // what a "+" adds: a note or an event, or a meal (n: FORM_*)
static const char *const MEAL_SLOTS[] = {"breakfast", "lunch", "dinner", "snack"};
static const size_t MEAL_SLOT_COUNT = 4;
static const size_t MEAL_DINNER = 2;
static const size_t MEAL_STRIDE = 16;     // meal rows: day * stride + meal
static const size_t TODAY_MEALS = 15;     // the "day" of the today tab's meals
static const size_t EVENT_STRIDE = 16;    // event rows: day * stride + event
static const size_t TODAY_EVENTS = 15;    // the "day" of the today tab's events
static const size_t KEEP_DAY_CHOICE = CHOICE_STRIDE - 1;  // a task's day outside the week, kept
static const int KEEP_DAY = -2;                           // form_day_ for it
static const uint32_t HOLD_MS = 700;  // a finger this long on a row changes it instead of a tap
static const int FIRST_HOUR = 6, LAST_HOUR = 22;
static const size_t MAX_NOTE_TEXT = 120;
static const size_t MAX_TITLE = 60;
static const uint32_t UNLOCKED_MS = 100000;  // Hubbub keeps the PIN two minutes; stop a bit sooner
static const uint32_t PIN_SLICE_MS = 25;     // of PBKDF2 per loop(): the screen only shows "Checking ..."
static const uint32_t FEEDBACK_MS = 3000;  // a tapped row shows "done" at least this long
static const uint32_t PENDING_MS = 10000;  // and waits at most this long for Home Assistant
static const uint32_t GREEN = 0x44af69;
static const uint32_t RED = 0xe94f37;
static const size_t ITEM_STRIDE = 1000;  // shopping rows: list * stride + item
static const uint8_t DIRTY_HEADER = 1;
static const uint8_t DIRTY_TODAY = 2;
static const uint8_t DIRTY_TASKS = 4;
static const uint8_t DIRTY_SHOPPING = 8;
static const uint8_t DIRTY_ADD = 16;
static const uint8_t DIRTY_WEEK = 32;
static const uint8_t DIRTY_LIGHTS = 64;
static const uint8_t DIRTY_HEATING = 128;
static const uint8_t DIRTY_TABS = DIRTY_TODAY | DIRTY_WEEK | DIRTY_TASKS | DIRTY_SHOPPING | DIRTY_LIGHTS | DIRTY_HEATING;
static const uint8_t DIRTY_ALL = 255;
static const int TAB_TODAY = 0;
static const int TAB_WEEK = 1;
static const int TAB_TASKS = 2;
static const int TAB_SHOPPING = 3;
// Lights and heating come after these; their buttons show only with things on them.
static const int TAB_LIGHTS = 4;
static const int TAB_HEATING = 5;
static const int TABS = 6;

static int tab_of(int kind) {
  switch (kind) {
    case KIND_MEMBER:
      return TAB_TODAY;
    case KIND_ITEM:
      return TAB_SHOPPING;
    default:
      return TAB_TASKS;
  }
}

static const uint32_t NOTE_YELLOW = 0xfff3b0;  // the app's default note color

// Symbols from Material Symbols, which the package adds to the large font. A
// device with its own fonts may lack them, so each has a plain replacement.
static const char *const SYMBOL_ADD = "\xEE\x85\x85";        // U+E145
static const char *const SYMBOL_CLOSE = "\xEE\x97\x8D";      // U+E5CD
static const char *const SYMBOL_CHECK = "\xEE\x97\x8A";      // U+E5CA
static const char *const SYMBOL_BACKSPACE = "\xEE\x85\x8A";  // U+E14A
static const char *const SYMBOL_KEYBOARD = "\xEE\x8C\x92";   // U+E312
static const char *const SYMBOL_SHIFT = "\xEE\x97\x98";      // U+E5D8
static const char *const SYMBOL_PICTURES = "\xEE\x97\x83";   // U+E5C3
static const char *const SYMBOL_HOME = "\xEE\xA2\x8A";       // U+E88A
static const char *const SYMBOL_WEEK = "\xEE\xAF\x8C";       // U+EBCC
static const char *const SYMBOL_TASKS = "\xEE\x8B\xA6";      // U+E2E6
static const char *const SYMBOL_CART = "\xEE\xA3\x8C";       // U+E8CC
static const char *const SYMBOL_BULB = "\xEE\x83\xB0";       // U+E0F0
static const char *const SYMBOL_PLUG = "\xEE\x98\xBC";       // U+E63C
static const char *const SYMBOL_THERMOSTAT = "\xEE\x87\xBF"; // U+E1FF
static const char *const SYMBOL_REMOVE = "\xEE\x85\x9B";     // U+E15B
static const char *const SYMBOL_LIST = "\xEE\xA3\xAF";       // U+E8EF
static const char *const SYMBOL_DAY = "\xEE\xA3\xAD";        // U+E8ED
static const char *const SYMBOL_WEEK_VIEW = "\xEE\xA3\xB3";  // U+E8F3
static const char *const SYMBOL_LEFT = "\xEE\x97\x8B";       // U+E5CB
static const char *const SYMBOL_RIGHT = "\xEE\x97\x8C";      // U+E5CC
static const char *const SYMBOL_CAKE = "\xEE\x9F\xA9";       // U+E7E9
static const char *const SYMBOL_MEAL = "\xEE\x95\xAC";       // U+E56C

// The keyboard. \x01 is shift, \x02 backspace, \x03 "put it on the list".
static const int KB_LOWER = 0;
static const int KB_UPPER = 1;
static const int KB_NUMBERS = 2;
static const size_t MAX_ITEM_NAME = 60;
static const char *const KEYS_DE[] = {"q", "w", "e", "r", "t", "z", "u", "i", "o", "p", "ü", "\n",
                                      "a", "s", "d", "f", "g", "h", "j", "k", "l", "ö", "ä", "\n",
                                      "\x01", "y", "x", "c", "v", "b", "n", "m", "ß", "\x02", "\n",
                                      "123", " ", "\x03", ""};
static const char *const KEYS_DE_UPPER[] = {"Q", "W", "E", "R", "T", "Z", "U", "I", "O", "P", "Ü", "\n",
                                            "A", "S", "D", "F", "G", "H", "J", "K", "L", "Ö", "Ä", "\n",
                                            "\x01", "Y", "X", "C", "V", "B", "N", "M", "ß", "\x02", "\n",
                                            "123", " ", "\x03", ""};
static const char *const KEYS_EN[] = {"q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "\n",
                                      "a", "s", "d", "f", "g", "h", "j", "k", "l", "\n",
                                      "\x01", "z", "x", "c", "v", "b", "n", "m", "\x02", "\n",
                                      "123", " ", "\x03", ""};
static const char *const KEYS_EN_UPPER[] = {"Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "\n",
                                            "A", "S", "D", "F", "G", "H", "J", "K", "L", "\n",
                                            "\x01", "Z", "X", "C", "V", "B", "N", "M", "\x02", "\n",
                                            "123", " ", "\x03", ""};
static const char *const KEYS_NUMBERS[] = {"1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "\n",
                                           "-", "/", ",", ".", "(", ")", "&", "+", "%", "\n",
                                           "!", "?", "'", ":", "*", "=", "\x02", "\n",
                                           "abc", " ", "\x03", ""};

static uint32_t first_codepoint(const char *text) {
  const auto *s = reinterpret_cast<const uint8_t *>(text);
  if (s[0] < 0x80)
    return s[0];
  if ((s[0] & 0xe0) == 0xc0 && s[1])
    return ((s[0] & 0x1f) << 6) | (s[1] & 0x3f);
  if ((s[0] & 0xf0) == 0xe0 && s[1] && s[2])
    return ((s[0] & 0x0f) << 12) | ((s[1] & 0x3f) << 6) | (s[2] & 0x3f);
  if ((s[0] & 0xf8) == 0xf0 && s[1] && s[2] && s[3])
    return ((s[0] & 0x07) << 18) | ((s[1] & 0x3f) << 12) | ((s[2] & 0x3f) << 6) | (s[3] & 0x3f);
  return 0;
}

/// Whether the font can draw the first character of the text.
static bool has_glyph(const lv_font_t *font, const char *text) {
  if (font == nullptr || text == nullptr || text[0] == '\0')
    return false;
  lv_font_glyph_dsc_t dsc;
  return lv_font_get_glyph_dsc(font, &dsc, first_codepoint(text), 0) && !dsc.is_placeholder;
}

static uint32_t parse_color(const char *text, uint32_t fallback) {
  if (text == nullptr || text[0] != '#' || strlen(text) != 7)
    return fallback;
  char *end = nullptr;
  unsigned long value = strtoul(text + 1, &end, 16);
  return (end != nullptr && *end == '\0') ? static_cast<uint32_t>(value) : fallback;
}

static void on_click(lv_event_t *e) {
  auto *row = static_cast<Row *>(lv_event_get_user_data(e));
  row->parent->tapped(row);
}

static void on_hold(lv_event_t *e) {
  auto *row = static_cast<Row *>(lv_event_get_user_data(e));
  row->parent->held(row);
}

static void on_pin_key(lv_event_t *e) {
  auto *display = static_cast<HubbubDisplay *>(lv_event_get_user_data(e));
  auto *keys = static_cast<lv_obj_t *>(lv_event_get_target(e));
  uint32_t button = lv_buttonmatrix_get_selected_button(keys);
  if (button != LV_BUTTONMATRIX_BUTTON_NONE)
    display->pin_key(lv_buttonmatrix_get_button_text(keys, button));
}

static void on_key(lv_event_t *e) {
  auto *display = static_cast<HubbubDisplay *>(lv_event_get_user_data(e));
  auto *keys = static_cast<lv_obj_t *>(lv_event_get_target(e));
  uint32_t button = lv_buttonmatrix_get_selected_button(keys);
  if (button != LV_BUTTONMATRIX_BUTTON_NONE)
    display->key(lv_buttonmatrix_get_button_text(keys, button));
}

// "16:30", "4:30 PM": minutes after midnight, or -1
static int clock_minutes(const std::string &text) {
  int hour = 0, minute = 0;
  char half[3] = {0};
  if (sscanf(text.c_str(), "%d:%d %2s", &hour, &minute, half) < 2 || hour > 23 || minute > 59)
    return -1;
  if ((half[0] == 'P' || half[0] == 'p') && hour < 12)
    hour += 12;
  else if ((half[0] == 'A' || half[0] == 'a') && hour == 12)
    hour = 0;
  return hour * 60 + minute;
}

// Where an event sits on the time grid. A Hubbub before 1.5 sends no "g": an event
// with a start time then takes an hour from it.
static void read_span(JsonObject e, Event &event) {
  JsonArray span = e["g"];
  if (span.size() == 2) {
    event.from = std::max(0, std::min(1440, span[0].as<int>()));
    event.to = std::max(event.from, std::min(1440, span[1].as<int>()));
    return;
  }
  int start = clock_minutes(event.at.empty() ? event.time : event.at);
  if (start >= 0) {
    event.from = start;
    event.to = std::min(1440, start + 60);
  }
}

// White or dark writing, whichever reads better on the color
static uint32_t ink_on(uint32_t color) {
  uint32_t r = (color >> 16) & 0xff, g = (color >> 8) & 0xff, b = color & 0xff;
  return (r * 299 + g * 587 + b * 114) / 1000 > 165 ? 0x1b1f23 : 0xffffff;
}

static void plain(lv_obj_t *obj) {
  lv_obj_set_style_bg_opa(obj, LV_OPA_TRANSP, 0);
  lv_obj_set_style_border_width(obj, 0, 0);
  lv_obj_set_style_pad_all(obj, 0, 0);
  lv_obj_set_style_radius(obj, 0, 0);
  lv_obj_set_clickable(obj, false);
}

void HubbubDisplay::setup() {
#if defined(USE_ESP32) && defined(CONFIG_SPIRAM)
  // ESPHome lets malloc() use only the internal RAM, of which an S3 with Wi-Fi and a
  // 7" screen has about 20 KB left. Hubbub's data alone needs more than that when a
  // family is busy, and running out aborts. From here on, allocations from 64 bytes
  // up go to the PSRAM, and either kind falls back to the other when its own is full
  // (what CONFIG_SPIRAM_USE_MALLOC does). Wi-Fi, DMA and task stacks ask for
  // internal RAM explicitly and are not affected.
  heap_caps_malloc_extmem_enable(64);
#endif
  this->source_->add_on_state_callback([this](const std::string &state) { this->pending_json_ = state; });
  if (!this->source_->state.empty())
    this->pending_json_ = this->source_->state;
  // Lights and heating: Hubbub sends what was picked in its panel, with their states.
  if (this->home_source_ != nullptr) {
    this->home_source_->add_on_state_callback(
        [this](const std::string &state) { this->pending_home_json_ = state; });
    if (!this->home_source_->state.empty())
      this->pending_home_json_ = this->home_source_->state;
  }
}

void HubbubDisplay::dump_config() {
  ESP_LOGCONFIG(TAG, "Hubbub display:");
  ESP_LOGCONFIG(TAG, "  Dark: %s", YESNO(this->dark_));
  ESP_LOGCONFIG(TAG, "  Reset after: %" PRIu32 " ms", this->reset_after_);
}

void HubbubDisplay::loop() {
  if (!this->built_) {
    this->build_();
    this->built_ = true;
    this->dirty_ = DIRTY_ALL;
  }
  if (!this->pending_json_.empty()) {
    std::string json;
    json.swap(this->pending_json_);
    this->parse_(json);
  }
  if (!this->pending_home_json_.empty()) {
    std::string json;
    json.swap(this->pending_home_json_);
    this->parse_home_(json);
  }
  this->expire_taps_();
  this->home_loop_();
  this->pin_loop_();
  if (this->toast_shown_ && millis() - this->toast_at_ >= FEEDBACK_MS) {
    this->toast_shown_ = false;
    lv_obj_set_hidden(this->add_toast_, true);
    // sent (ingredients, a change): back to where it was opened
    if (this->add_open_ && this->close_after_toast_)
      this->close_sheet_();
  }
  // A tab whose button is hidden (no week from an older Hubbub, no lights or no heating
  // picked) still has its page, and a swipe gets there. Carry on in the same direction,
  // or back if there is nothing beyond; a tab emptied while shown goes the same way.
  int active = this->active_tab_();
  if (this->tab_hidden_(active)) {
    int direction = active > this->last_tab_ ? 1 : -1;
    int next = active;
    while (next >= 0 && next < TABS && this->tab_hidden_(next))
      next += direction;
    if (next < 0 || next >= TABS) {
      next = active;
      while (next >= 0 && next < TABS && this->tab_hidden_(next))
        next -= direction;
    }
    active = next >= 0 && next < TABS ? next : TAB_TODAY;
    // at once: an animation here would run into the tab view's own snapping
    lv_tabview_set_active(this->tabview_, active, LV_ANIM_OFF);
  }
  this->last_tab_ = active;
  if (this->add_open_ && this->lvgl_ != nullptr &&
      lv_display_get_inactive_time(this->lvgl_->get_disp()) > this->reset_after_)
    this->close_sheet_();
  if (this->selected_ >= 0 && this->lvgl_ != nullptr &&
      lv_display_get_inactive_time(this->lvgl_->get_disp()) > this->reset_after_) {
    // Someone walked away: the next person starts at "Who are you?".
    this->selected_ = -1;
    this->selected_id_.clear();
    lv_tabview_set_active(this->tabview_, TAB_TODAY, LV_ANIM_OFF);
    this->dirty_ |= DIRTY_TASKS;
  }
  this->update_header_();
  this->render_next_();
}

// ------------------------------------------------------------------ data

void HubbubDisplay::expire_taps_() {
  uint32_t now = millis();
  for (auto it = this->added_.begin(); it != this->added_.end();) {
    if (now - it->second >= PENDING_MS) {
      // Home Assistant did not put it on the list: the picture is free again.
      it = this->added_.erase(it);
      this->dirty_ |= DIRTY_ADD;
    } else {
      ++it;
    }
  }
  if (this->done_.empty())
    return;
  auto age = [this, now](const std::string &id) {
    auto it = this->done_.find(id);
    return it == this->done_.end() ? UINT32_MAX : now - it->second;
  };
  size_t tasks = this->tasks_.size();
  this->tasks_.erase(std::remove_if(this->tasks_.begin(), this->tasks_.end(),
                                    [&](const Task &t) { return t.ghost && age(t.id) >= FEEDBACK_MS; }),
                     this->tasks_.end());
  bool changed = tasks != this->tasks_.size();
  for (auto &list : this->lists_) {
    size_t items = list.items.size();
    list.items.erase(std::remove_if(list.items.begin(), list.items.end(),
                                    [&](const Item &i) { return i.ghost && age(i.id) >= FEEDBACK_MS; }),
                     list.items.end());
    changed |= items != list.items.size();
  }
  for (auto it = this->done_.begin(); it != this->done_.end();) {
    if (now - it->second >= PENDING_MS) {
      // Still there after all this time: Home Assistant said no (or is away). Show it as open again.
      it = this->done_.erase(it);
      changed = true;
    } else {
      ++it;
    }
  }
  if (changed)
    this->dirty_ |= DIRTY_TASKS | DIRTY_SHOPPING;
}

void HubbubDisplay::parse_(const std::string &text) {
  JsonDocument doc = json::parse_json(text);
  if (doc.isNull() || doc["v"].as<int>() != FORMAT) {
    ESP_LOGW(TAG, "Unexpected data from sensor.hubbub_today (update Hubbub and this display together)");
    return;
  }
  // Choices on the sheet point at members by place; the places may change now.
  std::string chosen_adult;
  if (this->pin_adult_ < this->pin_adults_.size() &&
      static_cast<size_t>(this->pin_adults_[this->pin_adult_].member) < this->members_.size())
    chosen_adult = this->members_[this->pin_adults_[this->pin_adult_].member].id;
  std::set<std::string> chosen_members;
  for (size_t i = 0; i < this->form_members_.size() && i < this->members_.size(); i++) {
    if (this->form_members_[i])
      chosen_members.insert(this->members_[i].id);
  }
  this->date_ = doc["date"] | "";
  this->day_ = doc["day"] | "";
  this->h12_ = doc["h12"] | false;
  this->labels_.clear();
  for (JsonPair pair : doc["l"].as<JsonObject>())
    this->labels_[pair.key().c_str()] = pair.value().as<std::string>();

  this->members_.clear();
  for (JsonObject m : doc["m"].as<JsonArray>()) {
    Member member;
    member.id = m["id"] | "";
    member.name = m["n"] | "";
    member.color = parse_color(m["c"] | "", this->accent_);
    member.adult = m["a"] | false;
    member.points = m["p"] | 0;
    member.open = m["o"] | 0;
    member.reserved = m["q"] | 0;
    this->members_.push_back(std::move(member));
  }
  this->events_.clear();
  for (JsonObject e : doc["e"].as<JsonArray>()) {
    Event event;
    event.time = e["t"] | "";
    event.title = e["s"] | "";
    const char *color = e["c"] | "";
    event.has_color = color[0] != '\0';
    event.color = parse_color(color, this->accent_);
    event.id = e["id"] | "";
    event.at = e["at"] | "";
    for (JsonVariant w : e["w"].as<JsonArray>())
      event.who.push_back(w.as<int>());
    read_span(e, event);
    this->events_.push_back(std::move(event));
  }
  this->more_events_ = doc["more"] | 0;
  this->birthdays_.clear();
  for (JsonVariant b : doc["b"].as<JsonArray>())
    this->birthdays_.push_back(b.as<std::string>());
  this->meals_.clear();
  for (JsonObject m : doc["ml"].as<JsonArray>())
    this->meals_.push_back(Meal{m["id"] | "", m["s"] | "", m["t"] | "", m["c"] | -1, m["z"] | 0});
  this->notes_.clear();
  for (JsonObject n : doc["n"].as<JsonArray>())
    this->notes_.push_back(Note{n["t"] | "", parse_color(n["c"] | "", NOTE_YELLOW), n["id"] | ""});
  this->week_.clear();
  JsonArray week = doc["w"];
  this->has_week_ = !week.isNull();
  for (JsonObject d : week) {
    Day day;
    day.label = d["l"] | "";
    day.date = d["d"] | "";
    day.more = d["more"] | 0;
    for (JsonObject e : d["e"].as<JsonArray>()) {
      Event event;
      event.time = e["t"] | "";
      event.title = e["s"] | "";
      const char *color = e["c"] | "";
      event.has_color = color[0] != '\0';
      event.color = parse_color(color, this->accent_);
      event.id = e["id"] | "";
      event.at = e["at"] | "";
      for (JsonVariant w : e["w"].as<JsonArray>())
        event.who.push_back(w.as<int>());
      read_span(e, event);
      day.events.push_back(std::move(event));
    }
    for (JsonVariant b : d["b"].as<JsonArray>())
      day.birthdays.push_back(b.as<std::string>());
    for (JsonObject m : d["ml"].as<JsonArray>())
      day.meals.push_back(Meal{m["id"] | "", m["s"] | "", m["t"] | "", m["c"] | -1, m["z"] | 0});
    this->week_.push_back(std::move(day));
  }
  this->rewards_.clear();
  for (JsonObject r : doc["rw"].as<JsonArray>()) {
    Reward reward{r["id"] | "", r["t"] | "", r["e"] | ""};
    reward.color = parse_color(r["k"] | "", this->accent_);
    reward.cost = r["c"] | 0;
    this->rewards_.push_back(std::move(reward));
  }
  this->wishes_.clear();
  std::set<std::string> waiting;
  for (JsonObject w : doc["rq"].as<JsonArray>()) {
    Wish wish{w["id"] | "", w["r"] | "", w["t"] | "", w["e"] | ""};
    wish.color = parse_color(w["k"] | "", this->accent_);
    wish.member = w["m"] | -1;
    wish.cost = w["c"] | 0;
    waiting.insert(wish.id);
    this->wishes_.push_back(std::move(wish));
  }
  // decided here and gone from Hubbub's list: nothing to remember
  for (auto it = this->decided_.begin(); it != this->decided_.end();)
    it = waiting.count(*it) ? std::next(it) : this->decided_.erase(it);
  // Rows tapped a moment ago that Home Assistant already removed stay as "done" for a bit.
  uint32_t now = millis();
  std::vector<std::pair<size_t, Task>> task_ghosts;
  for (size_t i = 0; i < this->tasks_.size(); i++) {
    auto it = this->done_.find(this->tasks_[i].id);
    if (it != this->done_.end() && now - it->second < FEEDBACK_MS) {
      task_ghosts.emplace_back(i, this->tasks_[i]);
      task_ghosts.back().second.ghost = true;
    }
  }
  std::map<std::string, std::vector<std::pair<size_t, Item>>> item_ghosts;
  for (const auto &list : this->lists_) {
    for (size_t i = 0; i < list.items.size(); i++) {
      auto it = this->done_.find(list.items[i].id);
      if (it != this->done_.end() && now - it->second < FEEDBACK_MS) {
        item_ghosts[list.name].emplace_back(i, list.items[i]);
        item_ghosts[list.name].back().second.ghost = true;
      }
    }
  }
  this->tasks_.clear();
  for (JsonObject t : doc["t"].as<JsonArray>()) {
    Task task;
    task.id = t["id"] | "";
    task.title = t["s"] | "";
    task.due = t["d"] | "";
    task.points = t["p"] | 0;
    task.approval = (t["r"] | 0) != 0;
    task.overdue = (t["o"] | 0) != 0;
    task.icon = t["e"] | "";
    task.icon_color = parse_color(t["k"] | "", this->accent_);
    JsonArray open_for = t["f"];
    for (JsonVariant f : open_for)
      task.open_for.push_back(f.as<int>());
    JsonArray assignees = t["x"];
    task.editable = !assignees.isNull();
    for (JsonVariant a : assignees)
      task.assignees.push_back(a.as<int>());
    task.due_label = t["dl"] | "";
    this->tasks_.push_back(std::move(task));
  }
  auto has_task = [this](const std::string &id) {
    return std::any_of(this->tasks_.begin(), this->tasks_.end(), [&](const Task &t) { return t.id == id; });
  };
  for (auto &ghost : task_ghosts) {
    if (!has_task(ghost.second.id))
      this->tasks_.insert(this->tasks_.begin() + std::min(ghost.first, this->tasks_.size()), ghost.second);
  }
  this->lists_.clear();
  for (JsonObject l : doc["sl"].as<JsonArray>()) {
    ShoppingList list;
    list.name = l["n"] | "";
    list.id = l["id"] | "";
    JsonArray items = l["i"];
    for (JsonObject i : items) {
      Item item{i["id"] | "", i["s"] | "", i["q"] | ""};
      item.icon = i["e"] | "";
      // who put it on the list (Hubbub 1.8 and later), as an index into the members
      int by = i["b"] | -1;
      if (by >= 0 && static_cast<size_t>(by) < this->members_.size())
        item.by = this->members_[by].id;
      item.aisle = i["g"] | -1;
      list.items.push_back(std::move(item));
    }
    this->lists_.push_back(std::move(list));
  }
  // the groups the items come in (Hubbub sends them in the order of the shop)
  this->aisles_.clear();
  for (JsonVariant name : doc["ai"].as<JsonArray>())
    this->aisles_.push_back(name.as<std::string>());
  // Where this display may add items, and the pictures to tap (not sent by Hubbub before 1.2).
  this->add_lists_.clear();
  this->quick_.clear();
  JsonObject add = doc["add"];
  if (!add.isNull()) {
    for (JsonObject l : add["l"].as<JsonArray>())
      this->add_lists_.push_back(AddList{l["id"] | "", l["n"] | ""});
    for (JsonArray q : add["q"].as<JsonArray>()) {
      Quick quick;
      quick.icon = q[0] | "";
      quick.name = q[1] | "";
      quick.color = parse_color(q[2] | "", this->accent_);
      if (!quick.name.empty())
        this->quick_.push_back(std::move(quick));
    }
    this->keyboard_ = add["kb"] | "en";
  }
  // Notes, tasks and events (Hubbub 1.3 and later), and what an adult's PIN needs.
  if (!doc["kb"].isNull())
    this->keyboard_ = doc["kb"] | "en";
  this->can_add_what_.clear();
  for (JsonVariant c : doc["can"].as<JsonArray>())
    this->can_add_what_.push_back(c.as<std::string>());
  this->note_colors_.clear();
  for (JsonVariant c : doc["nc"].as<JsonArray>())
    this->note_colors_.push_back(c.as<std::string>());
  if (this->note_color_ >= this->note_colors_.size())
    this->note_color_ = 0;
  JsonObject pin = doc["pin"];
  this->pin_nonce_ = pin["n"] | "";
  this->pin_adults_.clear();
  for (JsonObject a : pin["a"].as<JsonArray>()) {
    PinAdult adult;
    adult.member = a["m"] | -1;
    adult.salt = crypto::from_hex(a["s"] | "");
    adult.rounds = a["i"] | 0;
    if (adult.member >= 0 && static_cast<size_t>(adult.member) < this->members_.size() && !adult.salt.empty() &&
        adult.rounds > 0 && adult.rounds <= 1000000)
      this->pin_adults_.push_back(std::move(adult));
  }
  // the members are new, so pick the same adult again by ID
  this->pin_adult_ = 0;
  for (size_t i = 0; i < this->pin_adults_.size(); i++) {
    if (this->members_[this->pin_adults_[i].member].id == chosen_adult)
      this->pin_adult_ = i;
  }
  if (!this->pin_tag_.empty()) {
    const char *result = pin["r"][this->pin_tag_] | "";
    if (result[0] != '\0')
      this->pin_result_(result);
  } else if (!this->session_tag_.empty() && this->counter_ > this->answered_) {
    // how the last task or event went: "<number>:ok", ":error" or ":locked"
    std::string result = pin["r"][this->session_tag_] | "";
    std::string number = std::to_string(this->counter_) + ":";
    if (result.rfind(number, 0) == 0) {
      this->answered_ = this->counter_;
      std::string what = result.substr(number.size());
      if (what != "ok") {
        // a refused decision: its wish is still waiting, show it again (those that
        // went through are already gone from Hubbub's list)
        this->decided_.clear();
      }
      if (what == "locked") {
        // Hubbub forgot the PIN (two minutes, a restart, a new PIN): ask again
        this->end_session_();
        if (this->add_open_)
          this->toast_(this->label_text_("pin_again"), RED);
      } else if (what != "ok" && this->add_open_) {
        this->toast_(this->label_text_("not_added"), RED);
      }
    }
  }
  if (std::none_of(this->add_lists_.begin(), this->add_lists_.end(),
                   [this](const AddList &l) { return l.id == this->add_list_id_; }))
    this->add_list_id_ = this->add_lists_.empty() ? "" : this->add_lists_[0].id;
  if (this->add_open_ && !(this->form_ == FORM_SHOP ? this->can_add_()
                           : this->form_ == FORM_PLAN
                               ? (this->edit_id_.empty() ? this->can_("meal") : this->can_edit_("meal"))
                               : this->can_(this->form_ == FORM_NOTE   ? "note"
                                            : this->form_ == FORM_TASK ? "task"
                                                                       : "event")))
    this->close_sheet_();
  this->form_members_.assign(this->members_.size(), false);
  for (size_t i = 0; i < this->members_.size(); i++)
    this->form_members_[i] = chosen_members.count(this->members_[i].id) > 0;
  for (auto &entry : item_ghosts) {
    auto list = std::find_if(this->lists_.begin(), this->lists_.end(),
                             [&](const ShoppingList &l) { return l.name == entry.first; });
    if (list == this->lists_.end()) {
      // the last item of a list was ticked off: the list is gone from the data
      this->lists_.push_back(ShoppingList{entry.first, {}});
      list = this->lists_.end() - 1;
    }
    for (auto &ghost : entry.second) {
      auto &items = list->items;
      if (std::none_of(items.begin(), items.end(), [&](const Item &i) { return i.id == ghost.second.id; }))
        items.insert(items.begin() + std::min(ghost.first, items.size()), ghost.second);
    }
  }

  // Keep the chosen member across updates, by ID.
  this->selected_ = -1;
  for (size_t i = 0; i < this->members_.size(); i++) {
    if (this->members_[i].id == this->selected_id_)
      this->selected_ = static_cast<int>(i);
  }
  if (this->selected_ < 0)
    this->selected_id_.clear();
  this->has_data_ = true;
  this->dirty_ = DIRTY_ALL;
  ESP_LOGD(TAG, "%zu members, %zu events, %zu tasks, %zu lists", this->members_.size(), this->events_.size(),
           this->tasks_.size(), this->lists_.size());
}

std::string HubbubDisplay::label_text_(const char *key, int n) const {
  auto it = this->labels_.find(key);
  std::string text = it == this->labels_.end() ? std::string(key) : it->second;
  if (n >= 0) {
    size_t at = text.find("{n}");
    if (at != std::string::npos)
      text.replace(at, 3, std::to_string(n));
  }
  return text;
}

// ------------------------------------------------------------------ taps

void HubbubDisplay::select_member(int index) {
  if (index < 0 || index >= static_cast<int>(this->members_.size())) {
    this->selected_ = -1;
    this->selected_id_.clear();
  } else {
    this->selected_ = index;
    this->selected_id_ = this->members_[index].id;
  }
  this->dirty_ |= DIRTY_TASKS;
}

void HubbubDisplay::tapped(Row *row) {
  switch (row->kind) {
    case KIND_PICK:
      this->select_member(static_cast<int>(row->index));
      return;
    case KIND_MEMBER:
      this->select_member(static_cast<int>(row->index));
      lv_tabview_set_active(this->tabview_, TAB_TASKS, LV_ANIM_OFF);
      return;
    case KIND_ADD_OPEN:
      this->open_form_(FORM_SHOP);
      return;
    case KIND_FORM_OPEN:
      this->open_form_(static_cast<int>(row->index));
      return;
    case KIND_WISHES:
      this->open_form_(FORM_DECIDE);
      return;
    case KIND_DELETE:
      this->delete_();
      return;
    case KIND_HOME:
      this->home_tapped_(row->index / HOME_STRIDE, static_cast<int>(row->index % HOME_STRIDE));
      return;
    case KIND_VIEW:
      if (this->cal_view_ != static_cast<int>(row->index)) {
        this->cal_view_ = static_cast<int>(row->index);
        this->grid_fresh_ = true;
        this->dirty_ |= DIRTY_WEEK;
      }
      return;
    case KIND_DAY_STEP: {
      size_t day = row->index ? this->cal_day_ + 1 : this->cal_day_ - 1;
      if ((row->index || this->cal_day_ > 0) && day < this->week_.size()) {
        this->cal_day_ = day;
        this->grid_fresh_ = true;
        this->dirty_ |= DIRTY_WEEK;
      }
      return;
    }
    case KIND_OPEN_DAY:
      this->cal_view_ = VIEW_DAY;
      this->cal_day_ = row->index;
      this->grid_fresh_ = true;
      this->dirty_ |= DIRTY_WEEK;
      return;
    case KIND_MEAL: {
      size_t day = row->index / MEAL_STRIDE, n = row->index % MEAL_STRIDE;
      const std::vector<Meal> *meals = day == TODAY_MEALS          ? &this->meals_
                                       : day < this->week_.size() ? &this->week_[day].meals
                                                                   : nullptr;
      if (meals != nullptr && n < meals->size())
        this->open_meal_((*meals)[n]);
      return;
    }
    case KIND_REWARD: {
      if (this->selected_ < 0 || static_cast<size_t>(this->selected_) >= this->members_.size() ||
          row->index >= this->rewards_.size())
        return;
      const Reward &reward = this->rewards_[row->index];
      const Member &member = this->members_[this->selected_];
      std::string key = "w:" + member.id + ":" + reward.id;
      if (this->done_.count(key) || member.points - member.reserved < reward.cost)
        return;
      ESP_LOGI(TAG, "Wish: %s (%s)", reward.title.c_str(), member.name.c_str());
      this->done_[key] = millis();
      for (auto *trigger : this->on_wish_)
        trigger->trigger(reward.id, member.id);
      break;
    }
    case KIND_ADD_CLOSE:
      this->close_sheet_();
      return;
    case KIND_SEND:
      this->send_form_();
      return;
    case KIND_CHOICE: {
      size_t group = row->index / CHOICE_STRIDE, n = row->index % CHOICE_STRIDE;
      if (group == CHOICE_MEMBER && n < this->form_members_.size()) {
        this->form_members_[n] = !this->form_members_[n];
      } else if (group == CHOICE_DAY) {
        this->form_day_ = n == KEEP_DAY_CHOICE ? KEEP_DAY : static_cast<int>(n) - 1;
      } else if (group == CHOICE_HOUR) {
        this->form_hour_ = n == 0 ? -1 : FIRST_HOUR + static_cast<int>(n) - 1;
      } else if (group == CHOICE_MINUTE) {
        this->form_minute_ = static_cast<int>(n) * 15;
      } else if (group == CHOICE_EVERYONE) {
        std::fill(this->form_members_.begin(), this->form_members_.end(), false);
      } else if (group == CHOICE_COLOR) {
        this->note_color_ = n;
      } else if (group == CHOICE_LIST && n < this->add_lists_.size()) {
        this->add_list_id_ = this->add_lists_[n].id;
      } else if ((group == CHOICE_YES || group == CHOICE_NO) && n < this->wishes_.size()) {
        this->decide_(n, group == CHOICE_YES);
      } else if (group == CHOICE_SLOT && n < MEAL_SLOT_COUNT) {
        this->form_slot_ = n;
      } else if (group == CHOICE_COOK) {
        this->form_cook_ = n == 0 || n > this->members_.size() ? "" : this->members_[n - 1].id;
      } else if (group == CHOICE_FORM) {
        this->switch_form_(static_cast<int>(n));
      } else if (group == CHOICE_ADULT && n < this->pin_adults_.size() && !this->pin_running_) {
        this->pin_adult_ = n;
        this->pin_digits_.clear();
        this->pin_status_.clear();
      }
      this->dirty_ |= DIRTY_ADD;
      return;
    }
    case KIND_ADD_MODE:
      this->typing_ = !this->typing_;
      this->dirty_ |= DIRTY_ADD;
      return;
    case KIND_ADD_WHO:
      // a face on the add sheet; the chosen one, tapped, asks again
      this->select_member(row->index < this->members_.size() ? static_cast<int>(row->index) : -1);
      this->dirty_ |= DIRTY_ADD;
      return;
    case KIND_ADD_LIST:
      if (row->index < this->add_lists_.size())
        this->add_list_id_ = this->add_lists_[row->index].id;
      this->dirty_ |= DIRTY_ADD;
      return;
    case KIND_QUICK: {
      if (row->index >= this->quick_.size())
        return;
      const Quick &quick = this->quick_[row->index];
      if (this->on_list_(quick) || this->asks_who_())
        return;
      this->added_[this->add_list_id_ + '\n' + quick.name] = millis();
      this->add_item_(quick.name);
      // Mark it right here: the picture stays where it is, nothing jumps.
      lv_obj_add_state(row->obj, LV_STATE_CHECKED);
      lv_obj_set_hidden(lv_obj_get_child(row->obj, -1), false);
      this->toast_(quick.name + " · " + this->label_text_("on_list"));
      return;
    }
    case KIND_TASK: {
      if (this->selected_ < 0 || row->index >= this->tasks_.size())
        return;
      const Task &task = this->tasks_[row->index];
      if (this->done_.count(task.id) || task.ghost)
        return;
      ESP_LOGI(TAG, "Done: %s (%s)", task.title.c_str(), this->members_[this->selected_].name.c_str());
      this->done_[task.id] = millis();
      for (auto *trigger : this->on_complete_)
        trigger->trigger(task.id, this->members_[this->selected_].id, task.due);
      break;
    }
    case KIND_ITEM: {
      size_t list = row->index / ITEM_STRIDE, index = row->index % ITEM_STRIDE;
      if (list >= this->lists_.size() || index >= this->lists_[list].items.size())
        return;
      const Item &item = this->lists_[list].items[index];
      if (this->done_.count(item.id) || item.ghost)
        return;
      ESP_LOGI(TAG, "Bought: %s", item.name.c_str());
      this->done_[item.id] = millis();
      for (auto *trigger : this->on_check_)
        trigger->trigger(item.id);
      break;
    }
    default:
      return;
  }
  // Re-render from loop(): the tapped row cannot be deleted inside its own event.
  this->dirty_ |= row->kind == KIND_ITEM ? DIRTY_SHOPPING : DIRTY_TASKS;
}

// ------------------------------------------------------------------ widgets

lv_obj_t *HubbubDisplay::label_(lv_obj_t *parent, const std::string &text, const lv_font_t *font, uint32_t color) {
  lv_obj_t *label = lv_label_create(parent);
  lv_label_set_text(label, text.c_str());
  lv_obj_set_style_text_font(label, font, 0);
  lv_obj_set_style_text_color(label, lv_color_hex(color), 0);
  return label;
}

lv_obj_t *HubbubDisplay::dot_(lv_obj_t *parent, int size, uint32_t color) {
  lv_obj_t *dot = lv_obj_create(parent);
  plain(dot);
  lv_obj_set_size(dot, size, size);
  lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
  lv_obj_set_style_bg_opa(dot, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(dot, lv_color_hex(color), 0);
  lv_obj_set_scrollable(dot, false);
  return dot;
}

lv_obj_t *HubbubDisplay::card_(lv_obj_t *parent) {
  lv_obj_t *card = lv_obj_create(parent);
  plain(card);
  lv_obj_set_style_bg_opa(card, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(card, lv_color_hex(this->color_(0xffffff, 0x1c1f23)), 0);
  lv_obj_set_style_radius(card, 16, 0);
  lv_obj_set_style_border_width(card, 1, 0);
  lv_obj_set_style_border_color(card, lv_color_hex(this->line_color_()), 0);
  lv_obj_set_style_pad_all(card, 14, 0);
  lv_obj_set_style_pad_row(card, 10, 0);
  lv_obj_set_flex_flow(card, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_height(card, LV_SIZE_CONTENT);
  lv_obj_set_scrollable(card, false);
  return card;
}

static const lv_point_precise_t CHECK_POINTS[] = {{7, 15}, {12, 20}, {22, 9}};
static const lv_point_precise_t PLUS_ACROSS[] = {{20, 38}, {56, 38}};  // in a 76 pixel circle
static const lv_point_precise_t PLUS_DOWN[] = {{38, 20}, {38, 56}};

lv_obj_t *HubbubDisplay::check_row_(lv_obj_t *parent, int kind, size_t index, bool done) {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  lv_obj_t *row = lv_obj_create(parent);
  plain(row);
  lv_obj_set_clickable(row, true);
  lv_obj_set_scrollable(row, false);
  lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
  lv_obj_set_style_min_height(row, 64, 0);
  lv_obj_set_style_bg_opa(row, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(row, lv_color_hex(this->color_(0xffffff, 0x1c1f23)), 0);
  lv_obj_set_style_bg_color(row, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)), LV_STATE_PRESSED);
  lv_obj_set_style_radius(row, 14, 0);
  lv_obj_set_style_border_width(row, 1, 0);
  lv_obj_set_style_border_color(row, lv_color_hex(this->line_color_()), 0);
  lv_obj_set_style_pad_hor(row, 14, 0);
  lv_obj_set_style_pad_ver(row, 10, 0);
  lv_obj_set_style_pad_column(row, 14, 0);
  lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);

  uint32_t ring = this->accent_;
  if (kind == KIND_TASK && this->selected_ >= 0)
    ring = this->members_[this->selected_].color;
  lv_obj_t *circle = lv_obj_create(row);
  plain(circle);
  lv_obj_set_scrollable(circle, false);
  lv_obj_set_size(circle, 36, 36);
  lv_obj_set_style_radius(circle, LV_RADIUS_CIRCLE, 0);
  lv_obj_set_style_border_width(circle, 3, 0);
  lv_obj_set_style_border_color(circle, lv_color_hex(done ? GREEN : ring), 0);
  if (done) {
    lv_obj_set_style_bg_opa(circle, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(circle, lv_color_hex(GREEN), 0);
    lv_obj_t *check = lv_line_create(circle);
    lv_line_set_points(check, CHECK_POINTS, 3);
    lv_obj_set_style_line_width(check, 4, 0);
    lv_obj_set_style_line_color(check, lv_color_hex(0xffffff), 0);
    lv_obj_set_style_line_rounded(check, true, 0);
  }

  if (this->font_icons_ != nullptr) {
    // a picture next to the name, for whoever cannot read it yet
    const lv_font_t *icons = this->font_icons_->get_lv_font();
    if (kind == KIND_ITEM) {
      const Item &item = this->lists_[index / ITEM_STRIDE].items[index % ITEM_STRIDE];
      if (has_glyph(icons, item.icon.c_str()))
        this->label_(row, item.icon, icons, this->picture_color_(this->icon_color_(item.icon)));
    } else if (kind == KIND_TASK) {
      const Task &task = this->tasks_[index];
      if (has_glyph(icons, task.icon.c_str()))
        this->label_(row, task.icon, icons, this->picture_color_(task.icon_color));
    }
  }

  lv_obj_t *column = lv_obj_create(row);
  plain(column);
  lv_obj_set_scrollable(column, false);
  lv_obj_set_flex_grow(column, 1);
  lv_obj_set_height(column, LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(column, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_style_pad_row(column, 2, 0);

  std::string title, meta, right;
  const Member *by = nullptr;  // who put a shopping item on the list
  uint32_t meta_color = this->color_(0x6b7280, 0x9aa0a6);
  if (kind == KIND_TASK) {
    const Task &task = this->tasks_[index];
    title = task.title;
    std::vector<std::string> parts;
    if (done) {
      parts.push_back(this->label_text_(task.approval ? "sent_for_approval" : "done"));
      meta_color = GREEN;
    } else {
      if (task.points > 0)
        parts.push_back("+" + std::to_string(task.points) + " " + this->label_text_("points"));
      if (task.overdue) {
        parts.push_back(this->label_text_("overdue"));
        meta_color = RED;
      }
      if (task.approval)
        parts.push_back(this->label_text_("approval"));
    }
    for (size_t i = 0; i < parts.size(); i++)
      meta += (i ? " · " : "") + parts[i];
  } else {
    const Item &item = this->lists_[index / ITEM_STRIDE].items[index % ITEM_STRIDE];
    title = item.name;
    right = item.quantity;
    for (const Member &member : this->members_) {
      if (!item.by.empty() && member.id == item.by)
        by = &member;
    }
    if (done) {
      meta = this->label_text_("done");
      meta_color = GREEN;
    } else if (by != nullptr) {
      meta = by->name;
    }
  }
  lv_obj_t *title_label = this->label_(column, title, this->font_body_->get_lv_font(), text);
  lv_obj_set_width(title_label, LV_PCT(100));
  lv_label_set_long_mode(title_label, LV_LABEL_LONG_WRAP);
  if (done)
    lv_obj_set_style_text_decor(title_label, LV_TEXT_DECOR_STRIKETHROUGH, 0);
  if (!meta.empty())
    this->label_(column, meta, this->font_small_->get_lv_font(), meta_color);
  if (!right.empty())
    this->label_(row, right, this->font_body_->get_lv_font(), this->color_(0x6b7280, 0x9aa0a6));
  // their face at the end, for whoever cannot read the name
  if (by != nullptr)
    this->avatar_(row, *by, 36, this->font_body_->get_lv_font());

  if (done) {
    lv_obj_set_style_opa(row, LV_OPA_70, 0);
  } else {
    auto &rows = this->rows_[tab_of(kind)];
    rows.push_back(std::unique_ptr<Row>(new Row{this, kind, index, row}));
    bool hold = kind == KIND_ITEM ? this->can_edit_("item")
                                  : kind == KIND_TASK && this->tasks_[index].editable && this->can_edit_("task");
    // held: changed; then the release must not also tick it off (only a short click does)
    lv_obj_add_event_cb(row, on_click, hold ? LV_EVENT_SHORT_CLICKED : LV_EVENT_CLICKED, rows.back().get());
    if (hold)
      lv_obj_add_event_cb(row, on_hold, LV_EVENT_LONG_PRESSED, rows.back().get());
  }
  return row;
}

void HubbubDisplay::build_() {
  // Holding a row changes it. LVGL counts 400 ms as holding; a child pressing a
  // little long would open the sheet instead of ticking it off.
  for (lv_indev_t *indev = lv_indev_get_next(nullptr); indev != nullptr; indev = lv_indev_get_next(indev))
    lv_indev_set_long_press_time(indev, HOLD_MS);
  uint32_t background = this->color_(0xf4f5f7, 0x111315);
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  const lv_font_t *body = this->font_body_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();

  lv_obj_t *screen = lv_screen_active();
  lv_obj_set_style_bg_color(screen, lv_color_hex(background), 0);
  lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
  lv_obj_t *root = lv_obj_create(screen);
  plain(root);
  lv_obj_set_size(root, LV_PCT(100), LV_PCT(100));
  lv_obj_set_scrollable(root, false);
  lv_obj_set_flex_flow(root, LV_FLEX_FLOW_COLUMN);

  lv_obj_t *header = lv_obj_create(root);
  plain(header);
  lv_obj_set_scrollable(header, false);
  lv_obj_set_size(header, LV_PCT(100), 60);
  lv_obj_set_style_pad_hor(header, 18, 0);
  lv_obj_set_flex_flow(header, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(header, LV_FLEX_ALIGN_SPACE_BETWEEN, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  this->day_label_ = this->label_(header, "Hubbub", large, text);
  lv_obj_t *right = lv_obj_create(header);
  plain(right);
  lv_obj_set_scrollable(right, false);
  lv_obj_set_size(right, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(right, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(right, LV_FLEX_ALIGN_END, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_set_style_pad_column(right, 12, 0);
  this->offline_dot_ = this->dot_(right, 14, RED);
  lv_obj_set_hidden(this->offline_dot_, true);
  this->clock_label_ = this->label_(right, "", large, text);

  this->tabview_ = lv_tabview_create(root);
  lv_obj_set_width(this->tabview_, LV_PCT(100));
  lv_obj_set_flex_grow(this->tabview_, 1);
  lv_obj_set_style_bg_color(this->tabview_, lv_color_hex(background), 0);
  lv_tabview_set_tab_bar_position(this->tabview_, LV_DIR_BOTTOM);
  lv_tabview_set_tab_bar_size(this->tabview_, 72);
  lv_obj_t *bar = lv_tabview_get_tab_bar(this->tabview_);
  // A symbol on every tab if the large font has them (the package's does); on a
  // narrow screen there is room for the symbol only.
  // (layout_tabs_ decides, as lights and heating come and go)
  this->core_symbols_ = has_glyph(large, SYMBOL_HOME) && has_glyph(large, SYMBOL_WEEK) &&
                        has_glyph(large, SYMBOL_TASKS) && has_glyph(large, SYMBOL_CART);
  this->home_symbols_ = has_glyph(large, SYMBOL_BULB) && has_glyph(large, SYMBOL_THERMOSTAT);
  lv_obj_set_style_text_font(bar, body, 0);
  lv_obj_set_style_bg_color(bar, lv_color_hex(this->color_(0xffffff, 0x1c1f23)), 0);
  lv_obj_set_style_border_side(bar, LV_BORDER_SIDE_TOP, 0);
  lv_obj_set_style_border_width(bar, 1, 0);
  lv_obj_set_style_border_color(bar, lv_color_hex(this->line_color_()), 0);
  lv_obj_set_style_pad_all(bar, 8, 0);
  lv_obj_set_style_pad_column(bar, 8, 0);
  this->today_tab_ = lv_tabview_add_tab(this->tabview_, "Today");
  this->week_tab_ = lv_tabview_add_tab(this->tabview_, "Week");
  this->tasks_tab_ = lv_tabview_add_tab(this->tabview_, "Tasks");
  this->shopping_tab_ = lv_tabview_add_tab(this->tabview_, "Shopping");
  for (int heating = 0; heating < 2; heating++) {
    // always there; their buttons show while Hubbub sends things for them
    lv_obj_t *tab = lv_tabview_add_tab(this->tabview_, heating ? "Heating" : "Lights");
    lv_obj_set_flex_flow(tab, LV_FLEX_FLOW_ROW_WRAP);
    lv_obj_set_scrollbar_mode(tab, LV_SCROLLBAR_MODE_ACTIVE);
    this->home_tabs_[heating] = tab;
  }
  uint32_t count = lv_obj_get_child_count(bar);
  for (uint32_t i = 0; i < count; i++) {
    lv_obj_t *button = lv_obj_get_child(bar, i);
    lv_obj_set_style_text_color(button, lv_color_hex(this->color_(0x6b7280, 0x9aa0a6)), 0);
    lv_obj_set_style_text_color(button, lv_color_hex(this->accent_), LV_STATE_CHECKED);
    lv_obj_set_style_radius(button, 14, 0);
    lv_obj_set_style_pad_hor(button, 0, 0);  // "Einkaufen" with its symbol needs the whole width
    lv_obj_set_style_border_width(button, 0, 0);
    lv_obj_set_style_border_width(button, 0, LV_STATE_CHECKED);
    lv_obj_set_style_bg_color(button, lv_color_hex(this->accent_), LV_STATE_CHECKED);
    lv_obj_set_style_bg_opa(button, LV_OPA_20, LV_STATE_CHECKED);
    lv_obj_set_style_bg_color(button, lv_color_hex(this->accent_), LV_STATE_PRESSED);
    lv_obj_set_style_bg_opa(button, LV_OPA_10, LV_STATE_PRESSED);
  }
  for (lv_obj_t *tab : {this->today_tab_, this->week_tab_, this->tasks_tab_, this->shopping_tab_, this->home_tabs_[0],
                        this->home_tabs_[1]}) {
    if (tab == nullptr)
      continue;
    lv_obj_set_style_pad_all(tab, 12, 0);
    lv_obj_set_style_pad_row(tab, 10, 0);
    lv_obj_set_style_pad_column(tab, 12, 0);
  }
  for (lv_obj_t *tab : {this->today_tab_, this->week_tab_, this->shopping_tab_})
    lv_obj_set_scrollbar_mode(tab, LV_SCROLLBAR_MODE_ACTIVE);
  lv_obj_set_flex_flow(this->today_tab_, LV_FLEX_FLOW_ROW_WRAP);
  lv_obj_set_flex_flow(this->week_tab_, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_flex_flow(this->shopping_tab_, LV_FLEX_FLOW_COLUMN);

  // tasks: who (chips), then their list
  lv_obj_set_flex_flow(this->tasks_tab_, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_scrollable(this->tasks_tab_, false);
  this->picker_ = lv_obj_create(this->tasks_tab_);
  plain(this->picker_);
  lv_obj_set_size(this->picker_, LV_PCT(100), LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(this->picker_, LV_FLEX_FLOW_ROW);
  lv_obj_set_style_pad_column(this->picker_, 10, 0);
  lv_obj_set_style_pad_bottom(this->picker_, 4, 0);
  lv_obj_set_scroll_dir(this->picker_, LV_DIR_HOR);
  lv_obj_set_scrollbar_mode(this->picker_, LV_SCROLLBAR_MODE_OFF);
  this->task_list_ = lv_obj_create(this->tasks_tab_);
  plain(this->task_list_);
  lv_obj_set_width(this->task_list_, LV_PCT(100));
  lv_obj_set_flex_grow(this->task_list_, 1);
  lv_obj_set_flex_flow(this->task_list_, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_style_pad_row(this->task_list_, 10, 0);
  lv_obj_set_scroll_dir(this->task_list_, LV_DIR_VER);
  lv_obj_set_scrollbar_mode(this->task_list_, LV_SCROLLBAR_MODE_ACTIVE);

  this->build_add_();
  // made after the list, so it is on top; the sheet keeps its row
  this->tasks_plus_ = this->plus_(this->tasks_tab_, KIND_FORM_OPEN, this->sheet_rows_);
  this->sheet_rows_.back()->index = FORM_TASK;
  lv_obj_set_hidden(this->tasks_plus_, true);
}

void HubbubDisplay::update_header_() {
  if (!this->built_)
    return;
#ifdef USE_API
  bool connected = api::global_api_server != nullptr && api::global_api_server->is_connected();
  if (connected != this->was_connected_) {
    this->was_connected_ = connected;
    if (connected) {
      lv_obj_set_hidden(this->offline_dot_, true);
    } else {
      lv_obj_set_hidden(this->offline_dot_, false);
    }
  }
#endif
#ifdef USE_TIME
  if (this->time_ == nullptr)
    return;
  ESPTime now = this->time_->now();
  if (!now.is_valid() || now.minute == this->last_minute_)
    return;
  this->last_minute_ = now.minute;
  std::string text = now.strftime(this->h12_ ? "%I:%M %p" : "%H:%M");
  if (this->h12_ && text[0] == '0')
    text.erase(0, 1);
  lv_label_set_text(this->clock_label_, text.c_str());
  this->place_now_line_();
#endif
}

// ------------------------------------------------------------------ render

void HubbubDisplay::render_next_() {
  if (!this->built_ || !this->has_data_ || this->dirty_ == 0)
    return;
  if (this->dirty_ & DIRTY_HEADER) {
    this->dirty_ &= ~DIRTY_HEADER;
    this->render_header_();
    return;
  }
  if (this->dirty_ & DIRTY_ADD) {
    // Drawn while it is open only; opening it asks for a fresh one.
    this->dirty_ &= ~DIRTY_ADD;
    if (this->add_open_) {
      this->render_add_();
      return;
    }
  }
  if ((this->dirty_ & DIRTY_TABS) == 0)
    return;
  // The tab on screen first; the others in the next passes.
  static const uint8_t BITS[TABS] = {DIRTY_TODAY, DIRTY_WEEK, DIRTY_TASKS, DIRTY_SHOPPING, DIRTY_LIGHTS, DIRTY_HEATING};
  int active = this->active_tab_();
  int tab = (active < TABS && (this->dirty_ & BITS[active])) ? active : -1;
  for (int i = 0; tab < 0 && i < TABS; i++) {
    if (this->dirty_ & BITS[i])
      tab = i;
  }
  this->dirty_ &= ~BITS[tab];
  this->rows_[tab].clear();
  switch (tab) {
    case TAB_TODAY:
      lv_obj_clean(this->today_tab_);
      this->render_today_();
      break;
    case TAB_WEEK: {
      int32_t scroll = lv_obj_get_scroll_y(this->week_tab_);
      // the time grid keeps its place too, unless another view or day was chosen
      this->grid_scroll_ = this->grid_ != nullptr && !this->grid_fresh_ ? lv_obj_get_scroll_y(this->grid_) : -1;
      this->grid_fresh_ = false;
      this->grid_ = nullptr;
      this->now_line_ = nullptr;
      lv_obj_clean(this->week_tab_);
      this->render_week_();
      lv_obj_update_layout(this->week_tab_);
      lv_obj_scroll_to_y(this->week_tab_, scroll, LV_ANIM_OFF);
      break;
    }
    case TAB_TASKS: {
      int32_t scroll = lv_obj_get_scroll_y(this->task_list_);
      lv_obj_clean(this->picker_);
      lv_obj_clean(this->task_list_);
      this->render_tasks_();
      lv_obj_update_layout(this->task_list_);
      lv_obj_scroll_to_y(this->task_list_, scroll, LV_ANIM_OFF);
      break;
    }
    case TAB_LIGHTS:
    case TAB_HEATING: {
      lv_obj_t *page = this->home_tabs_[tab - TAB_LIGHTS];
      int32_t scroll = lv_obj_get_scroll_y(page);
      lv_obj_clean(page);
      this->render_home_(tab == TAB_HEATING);
      lv_obj_update_layout(page);
      lv_obj_scroll_to_y(page, scroll, LV_ANIM_OFF);
      break;
    }
    default: {
      int32_t scroll = lv_obj_get_scroll_y(this->shopping_tab_);
      lv_obj_clean(this->shopping_tab_);
      this->render_shopping_();
      lv_obj_update_layout(this->shopping_tab_);
      lv_obj_scroll_to_y(this->shopping_tab_, scroll, LV_ANIM_OFF);
      break;
    }
  }
}

// The tab on screen, as TAB_*.
int HubbubDisplay::active_tab_() const {
  int index = static_cast<int>(lv_tabview_get_tab_active(this->tabview_));
  return index < TABS ? index : TAB_TODAY;
}

bool HubbubDisplay::tab_hidden_(int tab) const {
  if (tab == TAB_WEEK)
    return !this->has_week_;  // an older Hubbub sends no week
  if (tab == TAB_LIGHTS || tab == TAB_HEATING)
    return !this->home_shown_[tab - TAB_LIGHTS];
  return false;
}

void HubbubDisplay::layout_tabs_() {
  bool home = this->home_shown_[0] || this->home_shown_[1];
  int32_t width =
      this->lvgl_ != nullptr ? lv_display_get_horizontal_resolution(this->lvgl_->get_disp()) : INT32_MAX;
  // A symbol on every tab if the large font has them (the package's does); five or six
  // tabs leave no room for the words next to them on a 7" screen, a narrow one never.
  this->tab_symbols_ = this->core_symbols_ && (!home || this->home_symbols_);
  this->tab_symbols_only_ = width < 700 || (home && width < 1000);
  lv_obj_t *bar = lv_tabview_get_tab_bar(this->tabview_);
  lv_obj_set_style_text_font(
      bar, this->tab_symbols_ ? this->font_large_->get_lv_font() : this->font_body_->get_lv_font(), 0);
  for (int tab = 0; tab < TABS; tab++)
    lv_obj_set_hidden(lv_obj_get_child(bar, tab), this->tab_hidden_(tab));
}

void HubbubDisplay::render_header_() {
  this->layout_tabs_();
  lv_label_set_text(this->day_label_, this->day_.c_str());
  lv_tabview_set_tab_text(this->tabview_, TAB_TODAY, this->tab_text_(SYMBOL_HOME, "today").c_str());
  lv_tabview_set_tab_text(this->tabview_, TAB_WEEK, this->tab_text_(SYMBOL_WEEK, "week").c_str());
  lv_tabview_set_tab_text(this->tabview_, TAB_TASKS, this->tab_text_(SYMBOL_TASKS, "tasks").c_str());
  lv_tabview_set_tab_text(this->tabview_, TAB_SHOPPING, this->tab_text_(SYMBOL_CART, "shopping").c_str());
  for (int heating = 0; heating < 2; heating++) {
    const char *symbol = heating ? SYMBOL_THERMOSTAT : SYMBOL_BULB;
    std::string word = heating ? this->label_or_("heating", "Heating") : this->label_or_("lights", "Lights");
    std::string text = this->tab_symbols_only_ ? std::string(symbol)
                       : this->tab_symbols_    ? std::string(symbol) + " " + word
                                               : word;
    lv_tabview_set_tab_text(this->tabview_, TAB_LIGHTS + heating, text.c_str());
  }
  this->last_minute_ = -1;  // the clock format may have changed
}

void HubbubDisplay::render_today_() {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *small = this->font_small_->get_lv_font();
  const lv_font_t *body = this->font_body_->get_lv_font();

  lv_obj_t *events = this->card_(this->today_tab_);
  lv_obj_set_flex_grow(events, 3);
  lv_obj_set_style_min_width(events, 280, 0);
  for (const auto &birthday : this->birthdays_)
    this->label_(events, birthday, body, this->accent_);
  if (this->events_.empty() && this->birthdays_.empty() && this->meals_.empty() && this->notes_.empty())
    this->label_(events, this->label_text_("no_events"), body, muted);
  for (size_t i = 0; i < this->events_.size() && i < EVENT_STRIDE; i++) {
    const Event &event = this->events_[i];
    lv_obj_t *row = this->event_row_(events, event.has_color ? event.color : muted,
                                     event.time.empty() ? this->label_text_("all_day") : event.time, event.title);
    if (!event.id.empty() && this->can_edit_("event"))
      this->holdable_(row, TAB_TODAY, KIND_EVENT, TODAY_EVENTS * EVENT_STRIDE + i);
  }
  if (this->more_events_ > 0)
    this->label_(events, this->label_text_("more", this->more_events_), small, muted);
  for (size_t i = 0; i < this->meals_.size() && i < MEAL_STRIDE; i++)
    this->meal_row_(events, this->meals_[i], TAB_TODAY, TODAY_MEALS * MEAL_STRIDE + i);
  for (size_t i = 0; i < this->notes_.size(); i++) {
    const Note &note = this->notes_[i];
    // paper colors are light in both themes, so the text stays dark
    lv_obj_t *paper = lv_obj_create(events);
    plain(paper);
    lv_obj_set_scrollable(paper, false);
    lv_obj_set_size(paper, LV_PCT(100), LV_SIZE_CONTENT);
    lv_obj_set_style_bg_opa(paper, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(paper, lv_color_hex(note.color), 0);
    lv_obj_set_style_radius(paper, 6, 0);
    lv_obj_set_style_pad_all(paper, 10, 0);
    lv_obj_t *label = this->label_(paper, note.text, body, 0x2b2b2b);
    lv_obj_set_width(label, LV_PCT(100));
    lv_label_set_long_mode(label, LV_LABEL_LONG_WRAP);
    if (!note.id.empty() && this->can_edit_("note"))
      this->holdable_(paper, TAB_TODAY, KIND_NOTE, i);
  }

  lv_obj_t *members = this->card_(this->today_tab_);
  lv_obj_set_flex_grow(members, 2);
  lv_obj_set_style_min_width(members, 200, 0);
  for (size_t i = 0; i < this->members_.size(); i++) {
    const Member &member = this->members_[i];
    lv_obj_t *row = lv_obj_create(members);
    plain(row);
    lv_obj_set_clickable(row, true);
    lv_obj_set_scrollable(row, false);
    lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(row, 12, 0);
    this->avatar_(row, member, 40, body);
    lv_obj_t *column = lv_obj_create(row);
    plain(column);
    lv_obj_set_scrollable(column, false);
    lv_obj_set_flex_grow(column, 1);
    lv_obj_set_height(column, LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(column, LV_FLEX_FLOW_COLUMN);
    this->label_(column, member.name, body, text);
    std::string info = std::to_string(member.points) + " " + this->label_text_("points");
    if (member.open > 0)
      info += " · " + this->label_text_("todo", member.open);
    this->label_(column, info, small, muted);
    auto &rows = this->rows_[TAB_TODAY];
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_MEMBER, i, row}));
    lv_obj_add_event_cb(row, on_click, LV_EVENT_CLICKED, rows.back().get());
  }
  // "+" pins a note, or plans a meal (switched on the sheet)
  if (this->can_("note") || this->can_("meal")) {
    this->room_for_plus_(this->today_tab_);
    this->plus_(this->today_tab_, KIND_FORM_OPEN, this->rows_[TAB_TODAY]);
    this->rows_[TAB_TODAY].back()->index = this->can_("note") ? FORM_NOTE : FORM_PLAN;
  }
}

lv_obj_t *HubbubDisplay::avatar_(lv_obj_t *parent, const Member &member, int size, const lv_font_t *font) {
  lv_obj_t *avatar = this->dot_(parent, size, member.color);
  // the first letter; a multi-byte one as its whole UTF-8 sequence
  size_t len = member.name.empty() ? 0 : 1;
  while (len > 0 && len < member.name.size() && (member.name[len] & 0xc0) == 0x80)
    len++;
  lv_obj_t *initial = this->label_(avatar, member.name.substr(0, len), font, 0xffffff);
  lv_obj_center(initial);
  return avatar;
}

lv_obj_t *HubbubDisplay::event_row_(lv_obj_t *parent, uint32_t color, const std::string &when,
                                    const std::string &title) {
  lv_obj_t *row = lv_obj_create(parent);
  plain(row);
  lv_obj_set_scrollable(row, false);
  lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_set_style_pad_column(row, 10, 0);
  lv_obj_t *bar = this->dot_(row, 6, color);
  lv_obj_set_height(bar, 28);
  lv_obj_set_style_radius(bar, 3, 0);
  lv_obj_t *time = this->label_(row, when, this->font_small_->get_lv_font(), this->color_(0x6b7280, 0x9aa0a6));
  lv_obj_set_width(time, 96);
  lv_obj_t *label = this->label_(row, title, this->font_body_->get_lv_font(), this->color_(0x1b1f23, 0xe8eaed));
  lv_obj_set_flex_grow(label, 1);
  lv_label_set_long_mode(label, LV_LABEL_LONG_DOT);
  return row;
}

void HubbubDisplay::meal_row_(lv_obj_t *parent, const Meal &meal, int tab, size_t index) {
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  bool has_cook = meal.cook >= 0 && static_cast<size_t>(meal.cook) < this->members_.size();
  lv_obj_t *row = this->event_row_(parent, has_cook ? this->members_[meal.cook].color : muted,
                                   this->label_text_(meal.slot.c_str()), meal.title);
  bool cart = meal.ingredients > 0 && !meal.id.empty() && !this->on_add_ingredients_.empty() &&
              !this->add_lists_.empty();
  bool hold = !meal.id.empty() && this->can_edit_("meal");
  if (!cart && !hold)
    return;
  lv_obj_set_clickable(row, true);
  lv_obj_set_style_radius(row, 8, 0);
  auto &rows = this->rows_[tab];
  rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_MEAL, index, row}));
  if (cart) {
    // a cart at the end: one tap, and the ingredients go on a shopping list
    this->label_(row, this->symbol_(SYMBOL_CART, "+"), this->font_large_->get_lv_font(), this->accent_);
    lv_obj_set_style_bg_opa(row, LV_OPA_COVER, LV_STATE_PRESSED);
    lv_obj_set_style_bg_color(row, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)), LV_STATE_PRESSED);
    // held: changed; then the release must not also open the cart (only a short click does)
    lv_obj_add_event_cb(row, on_click, hold ? LV_EVENT_SHORT_CLICKED : LV_EVENT_CLICKED, rows.back().get());
  }
  if (hold) {
    lv_obj_set_style_border_width(row, 2, LV_STATE_PRESSED);
    lv_obj_set_style_border_color(row, lv_color_hex(this->accent_), LV_STATE_PRESSED);
    lv_obj_add_event_cb(row, on_hold, LV_EVENT_LONG_PRESSED, rows.back().get());
  }
}

void HubbubDisplay::render_rewards_() {
  if (this->selected_ < 0 || static_cast<size_t>(this->selected_) >= this->members_.size())
    return;
  const Member &member = this->members_[this->selected_];
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *small = this->font_small_->get_lv_font();
  const lv_font_t *body = this->font_body_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();
  const lv_font_t *icons = this->font_icons_ != nullptr ? this->font_icons_->get_lv_font() : nullptr;
  auto &rows = this->rows_[TAB_TASKS];

  // An adult sees the wishes that wait for a decision; deciding takes their PIN.
  size_t waiting = 0;
  for (const auto &wish : this->wishes_)
    waiting += this->decided_.count(wish.id) == 0;
  if (member.adult && waiting > 0 && !this->on_decide_.empty() && !this->on_unlock_.empty()) {
    lv_obj_t *card = this->card_(this->task_list_);
    lv_obj_set_width(card, LV_PCT(100));
    lv_obj_set_flex_flow(card, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(card, LV_FLEX_ALIGN_SPACE_BETWEEN, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_clickable(card, true);
    lv_obj_set_style_bg_color(card, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)), LV_STATE_PRESSED);
    lv_obj_set_style_border_color(card, lv_color_hex(this->accent_), 0);
    lv_obj_set_style_border_width(card, 2, 0);
    this->label_(card, this->label_text_("wishes"), large, text);
    this->label_(card, std::to_string(waiting), large, this->accent_);
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_WISHES, 0, card}));
    lv_obj_add_event_cb(card, on_click, LV_EVENT_CLICKED, rows.back().get());
  }
  if (this->rewards_.empty() || this->on_wish_.empty())
    return;

  // The rewards as tiles: the picture, and how far there is still to go. One that is
  // within reach is tapped to wish for it.
  int left = std::max(0, member.points - member.reserved);
  lv_obj_t *heading = this->label_(this->task_list_,
                                   this->label_text_("rewards") + " · " + std::to_string(left) + " " +
                                       this->label_text_("points"),
                                   body, muted);
  lv_obj_set_width(heading, LV_PCT(100));
  lv_obj_set_style_pad_top(heading, 16, 0);
  for (size_t i = 0; i < this->rewards_.size(); i++) {
    const Reward &reward = this->rewards_[i];
    bool asked = this->done_.count("w:" + member.id + ":" + reward.id) > 0;
    for (const auto &wish : this->wishes_)
      asked |= wish.member == this->selected_ && wish.reward == reward.id;
    bool enough = left >= reward.cost;
    lv_obj_t *tile = this->card_(this->task_list_);
    lv_obj_set_size(tile, 176, LV_SIZE_CONTENT);
    lv_obj_set_style_pad_ver(tile, 12, 0);
    lv_obj_set_style_pad_row(tile, 6, 0);
    lv_obj_set_flex_align(tile, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    if (icons != nullptr && !reward.icon.empty() && has_glyph(icons, reward.icon.c_str())) {
      this->label_(tile, reward.icon, icons, this->picture_color_(reward.color));
    } else {
      // no picture: the first letter, big, in the reward's color
      lv_obj_t *circle = this->dot_(tile, 64, reward.color);
      size_t len = reward.title.empty() ? 0 : 1;  // the whole first character, also an "Ü"
      while (len < reward.title.size() && (reward.title[len] & 0xc0) == 0x80)
        len++;
      lv_obj_center(this->label_(circle, reward.title.substr(0, len), large, 0xffffff));
    }
    lv_obj_t *name = this->label_(tile, reward.title, body, text);
    lv_obj_set_width(name, LV_PCT(100));
    lv_obj_set_style_text_align(name, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);
    lv_obj_t *bar = lv_bar_create(tile);
    lv_obj_set_size(bar, LV_PCT(100), 10);
    lv_bar_set_range(bar, 0, std::max(1, reward.cost));
    lv_bar_set_value(bar, std::min(left, reward.cost), LV_ANIM_OFF);
    lv_obj_set_style_bg_color(bar, lv_color_hex(this->line_color_()), LV_PART_MAIN);
    lv_obj_set_style_bg_color(bar, lv_color_hex(enough ? GREEN : this->accent_), LV_PART_INDICATOR);
    std::string state = asked    ? this->label_text_("sent_for_approval")
                        : enough ? this->label_text_("wish")
                                 : this->label_text_("to_go", reward.cost - left);
    this->label_(tile, state, small, asked ? GREEN : enough ? this->accent_ : muted);
    if (asked || !enough)
      continue;  // (not faded with opacity: that makes scrolling slow)
    lv_obj_set_clickable(tile, true);
    lv_obj_set_style_border_color(tile, lv_color_hex(GREEN), 0);
    lv_obj_set_style_border_width(tile, 2, 0);
    lv_obj_set_style_bg_color(tile, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)), LV_STATE_PRESSED);
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_REWARD, i, tile}));
    lv_obj_add_event_cb(tile, on_click, LV_EVENT_CLICKED, rows.back().get());
  }
}

void HubbubDisplay::open_meal_(const Meal &meal) {
  if (this->add_lists_.empty())
    return;
  this->open_form_(FORM_MEAL);
  this->form_title_ = meal.title;
  this->form_meal_id_ = meal.id;
  this->form_count_ = meal.ingredients;
  this->step_ = STEP_DETAILS;
  bool known = false;
  for (const auto &list : this->add_lists_)
    known |= list.id == this->add_list_id_;
  if (!known)
    this->add_list_id_ = this->add_lists_[0].id;
}

void HubbubDisplay::decide_(size_t index, bool yes) {
  if (!this->unlocked_()) {
    this->step_ = STEP_PIN;
    this->pin_status_.clear();
    this->dirty_ |= DIRTY_ADD;
    return;
  }
  const Wish &wish = this->wishes_[index];
  if (this->decided_.count(wish.id))
    return;
  std::string answer = yes ? "approved" : "rejected";
  ESP_LOGI(TAG, "Wish %s: %s", wish.title.c_str(), answer.c_str());
  std::string auth = this->sign_("decide", {&wish.id, &answer});
  for (auto *trigger : this->on_decide_)
    trigger->trigger(wish.id, answer, auth);
  this->decided_.insert(wish.id);
  this->unlocked_at_ = millis();
  this->toast_(this->label_text_(yes ? "granted" : "declined"), yes ? GREEN : RED);
  this->dirty_ |= DIRTY_ADD | DIRTY_TASKS;
}

// ------------------------------------------------------------------ the home tab

static float number_or_nan(JsonVariantConst value) { return value.is<float>() ? value.as<float>() : NAN; }

void HubbubDisplay::parse_home_(const std::string &text) {
  JsonDocument doc = json::parse_json(text);
  if (doc.isNull() || doc["v"].as<int>() != 1) {
    ESP_LOGW(TAG, "Unexpected data from sensor.hubbub_home (update Hubbub and this display together)");
    return;
  }
  std::vector<HomeThing> things;
  for (JsonObject h : doc["h"].as<JsonArray>()) {
    HomeThing thing;
    thing.id = h["i"] | "";
    if (thing.id.empty())
      continue;
    thing.name = h["n"] | "";
    thing.section = h["s"] | "";
    std::string kind = h["k"] | "s";
    thing.climate = kind == "c";
    thing.light = kind == "l";
    thing.heating = (h["h"] | 0) != 0;
    thing.reachable = (h["r"] | 0) != 0;
    thing.on = (h["o"] | 0) != 0;
    thing.warming = (h["w"] | 0) != 0;
    thing.current = number_or_nan(h["c"]);
    thing.target = number_or_nan(h["t"]);
    thing.min = number_or_nan(h["lo"]);
    thing.max = number_or_nan(h["hi"]);
    thing.step = number_or_nan(h["st"]);
    // What was tapped here shows until Home Assistant agrees (or the wait is over).
    for (const auto &old : this->home_) {
      if (old.id != thing.id)
        continue;
      if (old.switched >= 0 && thing.on != (old.switched == 1)) {
        thing.switched = old.switched;
        thing.switched_at = old.switched_at;
      }
      bool arrived = old.wanted_sent && !std::isnan(thing.target) && std::fabs(thing.target - old.wanted) < 0.05f;
      if (!std::isnan(old.wanted) && !arrived) {
        thing.wanted = old.wanted;
        thing.wanted_at = old.wanted_at;
        thing.wanted_sent = old.wanted_sent;
      }
      break;
    }
    things.push_back(std::move(thing));
  }
  this->home_.swap(things);
  bool shown[2] = {false, false};
  for (const auto &thing : this->home_)
    shown[thing.heating ? 1 : 0] = true;
  if (shown[0] != this->home_shown_[0] || shown[1] != this->home_shown_[1]) {
    ESP_LOGI(TAG, "Lights tab %s, heating tab %s", shown[0] ? "shown" : "hidden", shown[1] ? "shown" : "hidden");
    this->home_shown_[0] = shown[0];
    this->home_shown_[1] = shown[1];
    this->dirty_ |= DIRTY_HEADER;
  }
  this->dirty_ |= DIRTY_LIGHTS | DIRTY_HEATING;
}

bool HubbubDisplay::home_on_(const HomeThing &thing) const {
  return thing.switched >= 0 ? thing.switched == 1 : thing.on;
}

float HubbubDisplay::home_target_(const HomeThing &thing) const {
  return std::isnan(thing.wanted) ? thing.target : thing.wanted;
}

std::string HubbubDisplay::label_or_(const char *key, const char *fallback) const {
  // an older Hubbub does not have the home tab's words
  return this->labels_.count(key) ? this->label_text_(key) : std::string(fallback);
}

std::string HubbubDisplay::degrees_(float value) const {
  if (std::isnan(value))
    return "–";
  char text[16];
  snprintf(text, sizeof(text), "%.1f", value);
  std::string shown = text;
  std::string point = this->label_or_("decimal", ".");
  size_t at = shown.find('.');
  if (at != std::string::npos && point != ".")
    shown.replace(at, 1, point);
  return shown + "°";
}

void HubbubDisplay::home_tapped_(size_t index, int what) {
  if (index >= this->home_.size())
    return;
  HomeThing &thing = this->home_[index];
  if (what == HOME_SWITCH) {
    bool on = !this->home_on_(thing);
    ESP_LOGI(TAG, "Home: %s %s", thing.name.c_str(), on ? "on" : "off");
    thing.switched = on ? 1 : 0;
    thing.switched_at = millis();
    for (auto *trigger : this->on_home_switch_)
      trigger->trigger(thing.id, on ? "on" : "off");
  } else {
    float target = this->home_target_(thing);
    if (std::isnan(target))
      return;
    // on the thermostat's steps, but half a degree at least (as in the app); within what
    // every one of a group takes (Hubbub sends the narrowest limits)
    float step = std::max(std::isnan(thing.step) ? HOME_STEP : thing.step, HOME_STEP);
    target = std::round(target / step) * step + (what == HOME_UP ? step : -step);
    if (!std::isnan(thing.min))
      target = std::max(target, thing.min);
    if (!std::isnan(thing.max))
      target = std::min(target, thing.max);
    thing.wanted = target;
    thing.wanted_at = millis();
    thing.wanted_sent = false;
  }
  this->dirty_ |= thing.heating ? DIRTY_HEATING : DIRTY_LIGHTS;
}

void HubbubDisplay::home_loop_() {
  uint32_t now = millis();
  for (auto &thing : this->home_) {
    if (thing.switched >= 0 && now - thing.switched_at >= PENDING_MS) {
      thing.switched = -1;  // Home Assistant did not follow: show what it says
      this->dirty_ |= thing.heating ? DIRTY_HEATING : DIRTY_LIGHTS;
    }
    if (std::isnan(thing.wanted))
      continue;
    if (!thing.wanted_sent && now - thing.wanted_at >= HOME_SEND_MS) {
      char value[12];
      snprintf(value, sizeof(value), "%.1f", thing.wanted);
      ESP_LOGI(TAG, "Home: %s to %s", thing.name.c_str(), value);
      for (auto *trigger : this->on_home_temperature_)
        trigger->trigger(thing.id, value);
      thing.wanted_sent = true;
      thing.wanted_at = now;
    } else if (thing.wanted_sent && now - thing.wanted_at >= PENDING_MS) {
      thing.wanted = NAN;
      this->dirty_ |= thing.heating ? DIRTY_HEATING : DIRTY_LIGHTS;
    }
  }
}

void HubbubDisplay::render_home_(bool heating) {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *small = this->font_small_->get_lv_font();
  const lv_font_t *body = this->font_body_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();
  lv_obj_t *page = this->home_tabs_[heating ? 1 : 0];
  auto &rows = this->rows_[heating ? TAB_HEATING : TAB_LIGHTS];
  // as many tiles in a row as fit; a thermostat takes two
  int32_t width = lv_obj_get_content_width(page);
  int32_t columns = std::max<int32_t>(2, (width + 12) / 180);
  int32_t tile = (width - (columns - 1) * 12) / columns;
  auto clickable = [&](lv_obj_t *obj, size_t index, int what) {
    lv_obj_set_clickable(obj, true);
    lv_obj_set_style_bg_color(obj, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)), LV_STATE_PRESSED);
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_HOME, index * HOME_STRIDE + what, obj}));
    lv_obj_add_event_cb(obj, on_click, LV_EVENT_CLICKED, rows.back().get());
  };
  auto round = [&](lv_obj_t *parent, const char *symbol, const char *fallback, size_t index, int what) {
    lv_obj_t *button = this->dot_(parent, 56, this->color_(0xe3e7ec, 0x2a2f35));
    lv_obj_center(this->label_(button, this->symbol_(symbol, fallback), large, text));
    clickable(button, index, what);
  };

  std::string section = "\x01";
  bool first = true;
  for (size_t i = 0; i < this->home_.size(); i++) {
    const HomeThing &thing = this->home_[i];
    if (thing.heating != heating)
      continue;
    if (thing.section != section) {
      section = thing.section;
      if (!section.empty()) {
        lv_obj_t *heading = this->label_(page, section, body, muted);
        lv_obj_set_width(heading, LV_PCT(100));
        if (!first)
          lv_obj_set_style_pad_top(heading, 8, 0);
      }
    }
    first = false;
    bool reachable = thing.reachable;
    lv_obj_t *box = this->card_(page);
    lv_obj_set_style_pad_all(box, 10, 0);
    if (!thing.climate) {
      // a light or a switch: the whole tile switches it
      bool on = this->home_on_(thing);
      bool light = thing.light;
      lv_obj_set_size(box, tile, LV_SIZE_CONTENT);
      lv_obj_set_style_pad_row(box, 4, 0);
      lv_obj_set_flex_align(box, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
      uint32_t glow = light ? YELLOW : GREEN;
      if (on) {
        lv_obj_set_style_border_color(box, lv_color_hex(glow), 0);
        lv_obj_set_style_border_width(box, 2, 0);
      }
      this->label_(box, this->symbol_(light ? SYMBOL_BULB : SYMBOL_PLUG, light ? "*" : "o"), large,
                   on ? glow : muted);
      lv_obj_t *name = this->label_(box, thing.name, body, reachable ? text : muted);
      lv_obj_set_size(name, LV_PCT(100), lv_font_get_line_height(body));  // one line, then "…"
      lv_obj_set_style_text_align(name, LV_TEXT_ALIGN_CENTER, 0);
      lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);
      this->label_(box,
                   !reachable ? this->label_or_("unavailable", "Not reachable")
                   : on       ? this->label_or_("on", "On")
                              : this->label_or_("off", "Off"),
                   small, on ? glow : muted);
      if (reachable && !this->on_home_switch_.empty())
        clickable(box, i, HOME_SWITCH);
      continue;
    }
    // a thermostat: how warm it is, and the temperature it aims for between - and +
    float current = thing.current;
    bool warming = thing.warming;
    float target = this->home_target_(thing);
    lv_obj_set_size(box, std::min(width, 2 * tile + 12), LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(box, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(box, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(box, 10, 0);
    lv_obj_t *column = lv_obj_create(box);
    plain(column);
    lv_obj_set_scrollable(column, false);
    lv_obj_set_flex_grow(column, 1);
    lv_obj_set_height(column, LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(column, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(column, 2, 0);
    lv_obj_t *name = this->label_(column, thing.name, body, reachable ? text : muted);
    lv_obj_set_width(name, LV_PCT(100));
    lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);
    std::string now = reachable ? this->symbol_(SYMBOL_THERMOSTAT, "") + std::string(" ") + this->degrees_(current)
                                : this->label_or_("unavailable", "Not reachable");
    this->label_(column, now, reachable ? large : small, reachable && warming ? WARM : muted);
    if (!reachable || std::isnan(target) || this->on_home_temperature_.empty())
      continue;
    round(box, SYMBOL_REMOVE, "-", i, HOME_DOWN);
    lv_obj_t *aim = this->label_(box, this->degrees_(target), large, std::isnan(thing.wanted) ? text : this->accent_);
    lv_obj_set_width(aim, 76);
    lv_obj_set_style_text_align(aim, LV_TEXT_ALIGN_CENTER, 0);
    round(box, SYMBOL_ADD, "+", i, HOME_UP);
  }
}

// ------------------------------------------------------------------ changing what is there

bool HubbubDisplay::can_edit_(const char *what) const {
  if (std::find(this->can_add_what_.begin(), this->can_add_what_.end(), "edit") == this->can_add_what_.end())
    return false;
  if (strcmp(what, "item") == 0)
    return !this->on_edit_item_.empty();
  if (strcmp(what, "note") == 0)
    return !this->on_edit_note_.empty() && !this->note_colors_.empty();
  if (this->on_unlock_.empty())
    return false;
  if (strcmp(what, "task") == 0)
    return !this->on_edit_task_.empty();
  if (strcmp(what, "meal") == 0) {
    // an older Hubbub can change events but not meals
    return !this->on_edit_meal_.empty() && !this->week_.empty() &&
           std::find(this->can_add_what_.begin(), this->can_add_what_.end(), "meal") != this->can_add_what_.end();
  }
  return !this->on_edit_event_.empty();
}

void HubbubDisplay::holdable_(lv_obj_t *obj, int tab, int kind, size_t index) {
  lv_obj_set_clickable(obj, true);
  // a frame while the finger is on it
  lv_obj_set_style_border_width(obj, 2, LV_STATE_PRESSED);
  lv_obj_set_style_border_color(obj, lv_color_hex(this->accent_), LV_STATE_PRESSED);
  auto &rows = this->rows_[tab];
  rows.push_back(std::unique_ptr<Row>(new Row{this, kind, index, obj}));
  lv_obj_add_event_cb(obj, on_hold, LV_EVENT_LONG_PRESSED, rows.back().get());
}

void HubbubDisplay::edit_text_(int form, const std::string &id, const std::string &text) {
  this->open_form_(form);
  this->edit_id_ = id;
  // the text to change; the keyboard goes on in small letters
  lv_textarea_set_text(this->input_, text.c_str());
  this->set_keyboard_(KB_LOWER);
}

void HubbubDisplay::held(Row *row) {
  if (this->add_open_)
    return;
  ESP_LOGD(TAG, "Held: kind %d, %u", row->kind, static_cast<unsigned>(row->index));
  switch (row->kind) {
    case KIND_ITEM: {
      size_t list = row->index / ITEM_STRIDE, index = row->index % ITEM_STRIDE;
      if (list >= this->lists_.size() || index >= this->lists_[list].items.size())
        return;
      const Item &item = this->lists_[list].items[index];
      if (item.ghost || this->done_.count(item.id))
        return;
      this->edit_text_(FORM_ITEM, item.id, item.name);
      return;
    }
    case KIND_NOTE: {
      if (row->index >= this->notes_.size())
        return;
      const Note &note = this->notes_[row->index];
      this->edit_text_(FORM_NOTE, note.id, note.text);
      this->note_color_ = 0;
      for (size_t i = 0; i < this->note_colors_.size(); i++) {
        if (parse_color(this->note_colors_[i].c_str(), NOTE_YELLOW) == note.color)
          this->note_color_ = i;
      }
      return;
    }
    case KIND_TASK: {
      if (row->index >= this->tasks_.size())
        return;
      const Task &task = this->tasks_[row->index];
      if (!task.editable || task.ghost || this->done_.count(task.id))
        return;
      this->edit_text_(FORM_TASK, task.id, task.title);
      for (int a : task.assignees) {
        if (a >= 0 && static_cast<size_t>(a) < this->form_members_.size())
          this->form_members_[a] = true;
      }
      this->form_day_ = -1;
      if (!task.due.empty()) {
        this->form_day_ = KEEP_DAY;
        for (size_t i = 0; i < this->week_.size(); i++) {
          if (this->week_[i].date == task.due)
            this->form_day_ = static_cast<int>(i);
        }
        if (this->form_day_ == KEEP_DAY) {
          // overdue, or later than the week: offered as it is
          this->edit_due_ = task.due;
          this->edit_due_label_ = task.due_label.empty() ? task.due : task.due_label;
        }
      }
      return;
    }
    case KIND_MEAL: {
      size_t day = row->index / MEAL_STRIDE, n = row->index % MEAL_STRIDE;
      const std::vector<Meal> *meals = day == TODAY_MEALS          ? &this->meals_
                                       : day < this->week_.size() ? &this->week_[day].meals
                                                                   : nullptr;
      if (meals == nullptr || n >= meals->size() || (*meals)[n].id.empty() || !this->can_edit_("meal"))
        return;
      const Meal meal = (*meals)[n];
      this->edit_text_(FORM_PLAN, meal.id, meal.title);
      this->form_day_ = day == TODAY_MEALS ? 0 : static_cast<int>(day);
      for (size_t k = 0; k < MEAL_SLOT_COUNT; k++) {
        if (meal.slot == MEAL_SLOTS[k])
          this->form_slot_ = k;
      }
      bool has_cook = meal.cook >= 0 && static_cast<size_t>(meal.cook) < this->members_.size();
      this->form_cook_ = has_cook ? this->members_[meal.cook].id : "";
      return;
    }
    case KIND_EVENT: {
      size_t day = row->index / EVENT_STRIDE, n = row->index % EVENT_STRIDE;
      const std::vector<Event> *events = day == TODAY_EVENTS          ? &this->events_
                                         : day < this->week_.size() ? &this->week_[day].events
                                                                     : nullptr;
      if (events == nullptr || n >= events->size() || this->week_.empty())
        return;
      const Event &event = (*events)[n];
      this->edit_text_(FORM_EVENT, event.id, event.title);
      this->form_day_ = day == TODAY_EVENTS ? 0 : static_cast<int>(day);
      for (int w : event.who) {
        if (w >= 0 && static_cast<size_t>(w) < this->form_members_.size())
          this->form_members_[w] = true;
      }
      this->form_hour_ = -1;
      if (event.at.size() == 5) {
        this->form_hour_ = atoi(event.at.substr(0, 2).c_str());
        this->form_minute_ = atoi(event.at.substr(3, 2).c_str());
      }
      return;
    }
    default:
      return;
  }
}

void HubbubDisplay::delete_() {
  if (this->edit_id_.empty() || this->close_after_toast_)
    return;
  if (!this->delete_armed_) {
    this->delete_armed_ = true;
    this->dirty_ |= DIRTY_ADD;
    return;
  }
  bool signed_ = this->form_ == FORM_TASK || this->form_ == FORM_EVENT || this->form_ == FORM_PLAN;
  if (signed_ && !this->unlocked_()) {
    this->step_ = STEP_PIN;
    this->pin_status_.clear();
    this->dirty_ |= DIRTY_ADD;
    return;
  }
  ESP_LOGI(TAG, "Deleted: %s", this->edit_id_.c_str());
  const std::string none;
  if (this->form_ == FORM_ITEM) {
    for (auto *trigger : this->on_edit_item_)
      trigger->trigger(this->edit_id_, none);
  } else if (this->form_ == FORM_NOTE) {
    for (auto *trigger : this->on_edit_note_)
      trigger->trigger(this->edit_id_, none, none);
  } else if (this->form_ == FORM_TASK) {
    std::string auth = this->sign_("edit_task", {&this->edit_id_, &none, &none, &none});
    for (auto *trigger : this->on_edit_task_)
      trigger->trigger(this->edit_id_, none, none, none, auth);
  } else if (this->form_ == FORM_EVENT) {
    std::string auth = this->sign_("edit_event", {&this->edit_id_, &none, &none, &none, &none});
    for (auto *trigger : this->on_edit_event_)
      trigger->trigger(this->edit_id_, none, none, none, none, auth);
  } else if (this->form_ == FORM_PLAN) {
    std::string auth = this->sign_("edit_meal", {&this->edit_id_, &none, &none, &none, &none});
    for (auto *trigger : this->on_edit_meal_)
      trigger->trigger(this->edit_id_, none, none, none, none, auth);
  }
  if (signed_)
    this->unlocked_at_ = millis();
  this->toast_(this->label_text_("deleted"), RED);
  this->close_after_toast_ = true;
  this->dirty_ |= DIRTY_ADD;
}

std::string HubbubDisplay::tab_text_(const char *symbol, const char *key) const {
  if (!this->tab_symbols_)
    return this->label_text_(key);
  if (this->tab_symbols_only_)
    return symbol;
  return std::string(symbol) + " " + this->label_text_(key);
}

void HubbubDisplay::render_week_() {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *small = this->font_small_->get_lv_font();
  const lv_font_t *body = this->font_body_->get_lv_font();
  if (this->cal_day_ >= this->week_.size())
    this->cal_day_ = 0;
  bool grid = this->cal_view_ != VIEW_LIST && !this->week_.empty();
  // a grid scrolls itself under the switch and its headings; the list scrolls as a whole
  lv_obj_set_scrollable(this->week_tab_, !grid);
  lv_obj_set_style_pad_row(this->week_tab_, grid ? 6 : 10, 0);
  this->render_views_();
  if (grid) {
    if (this->cal_view_ == VIEW_DAY)
      this->render_day_grid_();
    else
      this->render_week_grid_();
    return;
  }
  for (size_t i = 0; i < this->week_.size(); i++) {
    const Day &day = this->week_[i];
    // the day on the left, what happens on it on the right
    lv_obj_t *card = this->card_(this->week_tab_);
    lv_obj_set_width(card, LV_PCT(100));
    lv_obj_set_flex_flow(card, LV_FLEX_FLOW_ROW);
    lv_obj_set_style_pad_column(card, 12, 0);
    lv_obj_t *name = this->label_(card, day.label, body, i == 0 ? this->accent_ : text);
    lv_obj_set_width(name, 128);
    lv_obj_t *column = lv_obj_create(card);
    plain(column);
    lv_obj_set_scrollable(column, false);
    lv_obj_set_flex_grow(column, 1);
    lv_obj_set_height(column, LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(column, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(column, 8, 0);
    for (const auto &birthday : day.birthdays)
      this->label_(column, birthday, body, this->accent_);
    for (size_t j = 0; j < day.events.size() && j < EVENT_STRIDE; j++) {
      const Event &event = day.events[j];
      lv_obj_t *row = this->event_row_(column, event.has_color ? event.color : muted,
                                       event.time.empty() ? this->label_text_("all_day") : event.time, event.title);
      if (!event.id.empty() && this->can_edit_("event") && !day.date.empty())
        this->holdable_(row, TAB_WEEK, KIND_EVENT, i * EVENT_STRIDE + j);
    }
    if (day.more > 0)
      this->label_(column, this->label_text_("more", day.more), small, muted);
    for (size_t j = 0; j < day.meals.size() && j < MEAL_STRIDE; j++)
      this->meal_row_(column, day.meals[j], TAB_WEEK, i * MEAL_STRIDE + j);
    if (day.events.empty() && day.birthdays.empty() && day.meals.empty())
      this->label_(column, this->label_text_("free"), body, muted);
  }
  // "+" adds an event, or plans a meal (switched on the sheet)
  if (this->can_("event") || this->can_("meal")) {
    this->room_for_plus_(this->week_tab_);
    this->plus_(this->week_tab_, KIND_FORM_OPEN, this->rows_[TAB_WEEK]);
    this->rows_[TAB_WEEK].back()->index = this->can_("event") ? FORM_EVENT : FORM_PLAN;
  }
}

// ------------------------------------------------------------------ the calendar on a time grid

// Events side by side where they overlap: each one's lane, and how many lanes its group
// has. ``events`` are sorted by start.
static void lanes_of(const std::vector<const Event *> &events, std::vector<int> &lane, std::vector<int> &count) {
  static const int MIN_MINUTES = GRID_MIN_BLOCK * 60 / GRID_HOUR;  // as tall as it is drawn
  size_t n = events.size();
  lane.assign(n, 0);
  count.assign(n, 1);
  std::vector<int> ends;  // per lane, when its last event ends
  size_t group = 0;
  int group_end = -1;
  for (size_t i = 0; i < n; i++) {
    int from = events[i]->from, to = std::max(events[i]->to, from + MIN_MINUTES);
    if (from >= group_end) {
      for (size_t j = group; j < i; j++)
        count[j] = static_cast<int>(ends.size());
      ends.clear();
      group = i;
    }
    size_t k = 0;
    while (k < ends.size() && ends[k] > from)
      k++;
    if (k == ends.size())
      ends.push_back(to);
    else
      ends[k] = to;
    lane[i] = static_cast<int>(k);
    group_end = std::max(group_end, to);
  }
  for (size_t j = group; j < n; j++)
    count[j] = static_cast<int>(ends.size());
}

static bool by_start(const Event *a, const Event *b) { return a->from < b->from; }

const std::vector<Event> &HubbubDisplay::events_on_(size_t day) const {
  // today's own list holds more than the week's first day
  if (day == 0 && !this->events_.empty())
    return this->events_;
  return this->week_[day].events;
}

void HubbubDisplay::render_views_() {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  const lv_font_t *body = this->font_body_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();
  auto &rows = this->rows_[TAB_WEEK];
  lv_obj_t *bar = lv_obj_create(this->week_tab_);
  plain(bar);
  lv_obj_set_scrollable(bar, false);
  lv_obj_set_size(bar, LV_PCT(100), LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(bar, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(bar, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_set_style_pad_column(bar, 8, 0);
  if (this->week_.empty())
    return;
  // List, Day, Week: a picture each, for those who do not read yet
  static const char *const SYMBOLS[] = {SYMBOL_LIST, SYMBOL_DAY, SYMBOL_WEEK_VIEW};
  const std::string words[] = {this->label_or_("list", "List"), this->label_or_("day", "Day"),
                               this->label_text_("week")};
  bool symbols = has_glyph(large, SYMBOL_DAY) && has_glyph(large, SYMBOL_WEEK_VIEW);
  // a small screen has room for the pictures only, next to the day and its arrows
  bool narrow = lv_obj_get_content_width(this->week_tab_) < 700;
  for (int view = VIEW_LIST; view <= VIEW_WEEK; view++) {
    bool chosen = view == this->cal_view_;
    lv_obj_t *pill = lv_obj_create(bar);
    plain(pill);
    lv_obj_set_scrollable(pill, false);
    lv_obj_set_clickable(pill, true);
    lv_obj_set_size(pill, LV_SIZE_CONTENT, 44);
    lv_obj_set_style_pad_hor(pill, 14, 0);
    lv_obj_set_style_pad_column(pill, 6, 0);
    lv_obj_set_style_radius(pill, 22, 0);
    lv_obj_set_style_border_width(pill, chosen ? 0 : 1, 0);
    lv_obj_set_style_border_color(pill, lv_color_hex(this->line_color_()), 0);
    lv_obj_set_style_bg_color(pill, lv_color_hex(this->accent_), 0);
    lv_obj_set_style_bg_opa(pill, chosen ? LV_OPA_20 : LV_OPA_TRANSP, 0);
    lv_obj_set_style_bg_opa(pill, LV_OPA_10, LV_STATE_PRESSED);
    lv_obj_set_flex_flow(pill, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(pill, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    uint32_t ink = chosen ? this->accent_ : text;
    if (symbols)
      this->label_(pill, SYMBOLS[view], large, ink);
    if (!symbols || !narrow)
      this->label_(pill, words[view], body, ink);
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_VIEW, static_cast<size_t>(view), pill}));
    lv_obj_add_event_cb(pill, on_click, LV_EVENT_CLICKED, rows.back().get());
  }
  if (this->cal_view_ == VIEW_LIST)
    return;
  lv_obj_t *space = lv_obj_create(bar);
  plain(space);
  lv_obj_set_size(space, 1, 1);
  lv_obj_set_flex_grow(space, 1);
  // the day shown, with arrows to the one before and the one after
  for (int step = 0; step < 2 && this->cal_view_ == VIEW_DAY; step++) {
    bool can = step ? this->cal_day_ + 1 < this->week_.size() : this->cal_day_ > 0;
    if (step == 1) {
      lv_obj_t *name = this->label_(bar, this->week_[this->cal_day_].label, body,
                                    this->cal_day_ == 0 ? this->accent_ : text);
      lv_obj_set_width(name, narrow ? 96 : 132);
      lv_obj_set_style_text_align(name, LV_TEXT_ALIGN_CENTER, 0);
      lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);
    }
    lv_obj_t *arrow = this->dot_(bar, 44, this->color_(0xe3e7ec, 0x2a2f35));
    lv_obj_center(this->label_(arrow, this->symbol_(step ? SYMBOL_RIGHT : SYMBOL_LEFT, step ? ">" : "<"), large,
                               text));
    if (!can) {
      lv_obj_set_style_opa(arrow, LV_OPA_30, 0);
      continue;
    }
    lv_obj_set_clickable(arrow, true);
    lv_obj_set_style_bg_color(arrow, lv_color_hex(this->accent_), LV_STATE_PRESSED);
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_DAY_STEP, static_cast<size_t>(step), arrow}));
    lv_obj_add_event_cb(arrow, on_click, LV_EVENT_CLICKED, rows.back().get());
  }
  // "+" up here: in the corner it would cover the last column's events
  if (this->can_("event") || this->can_("meal")) {
    lv_obj_t *add = this->dot_(bar, 44, this->accent_);
    lv_obj_center(this->label_(add, this->symbol_(SYMBOL_ADD, "+"), large, 0xffffff));
    lv_obj_set_clickable(add, true);
    lv_obj_set_style_bg_opa(add, LV_OPA_70, LV_STATE_PRESSED);
    size_t form = static_cast<size_t>(this->can_("event") ? FORM_EVENT : FORM_PLAN);
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_FORM_OPEN, form, add}));
    lv_obj_add_event_cb(add, on_click, LV_EVENT_CLICKED, rows.back().get());
  }
}

lv_obj_t *HubbubDisplay::time_grid_(int from, int to) {
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *small = this->font_small_->get_lv_font();
  lv_obj_t *grid = lv_obj_create(this->week_tab_);
  plain(grid);
  lv_obj_set_width(grid, LV_PCT(100));
  lv_obj_set_flex_grow(grid, 1);
  lv_obj_set_scroll_dir(grid, LV_DIR_VER);
  lv_obj_set_scrollbar_mode(grid, LV_SCROLLBAR_MODE_ACTIVE);
  // a finger on it, or on an event that cannot be held, scrolls the hours
  lv_obj_set_clickable(grid, true);
  int32_t width = lv_obj_get_content_width(this->week_tab_);
  // an hour: its line across, its name on the left
  for (int hour = from; hour < to; hour++) {
    char name[8];
    if (this->h12_)
      snprintf(name, sizeof(name), "%d %s", hour % 12 == 0 ? 12 : hour % 12, hour < 12 ? "AM" : "PM");
    else
      snprintf(name, sizeof(name), "%02d", hour);
    lv_obj_t *line = this->label_(grid, name, small, muted);
    lv_obj_set_pos(line, 0, (hour - from) * GRID_HOUR);
    lv_obj_set_size(line, width, GRID_HOUR);
    lv_obj_set_style_border_side(line, LV_BORDER_SIDE_TOP, 0);
    lv_obj_set_style_border_width(line, 1, 0);
    lv_obj_set_style_border_color(line, lv_color_hex(this->line_color_()), 0);
    lv_obj_set_style_pad_top(line, 2, 0);
  }
  this->grid_ = grid;
  this->grid_from_ = from;
  this->grid_to_ = to;
  return grid;
}

lv_obj_t *HubbubDisplay::grid_block_(const Event &event, int32_t x, int32_t width, uint32_t color,
                                     const std::vector<uint32_t> &more, bool with_time) {
  const lv_font_t *small = this->font_small_->get_lv_font();
  int32_t line = lv_font_get_line_height(small);
  int32_t y = (event.from - this->grid_from_ * 60) * GRID_HOUR / 60 + 1;
  int32_t height = std::max<int32_t>(GRID_MIN_BLOCK, (event.to - event.from) * GRID_HOUR / 60 - 2);
  lv_obj_t *block = lv_obj_create(this->grid_);
  plain(block);
  lv_obj_set_scrollable(block, false);
  lv_obj_set_pos(block, x, y);
  lv_obj_set_size(block, width, height);
  lv_obj_set_style_radius(block, 6, 0);
  lv_obj_set_style_bg_opa(block, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(block, lv_color_hex(color), 0);
  // the others taking part: a narrow bar each in their color, at the right
  int32_t bars = 0;
  for (uint32_t other : more) {
    if (bars == 3 || width < 40 + (bars + 1) * 7)
      break;
    lv_obj_t *bar = this->dot_(block, 6, other);
    lv_obj_set_style_radius(bar, 3, 0);
    lv_obj_set_pos(bar, width - 3 - (bars + 1) * 7, 3);
    lv_obj_set_height(bar, height - 6);
    bars++;
  }
  std::string text = event.title;
  if (with_time && !event.time.empty() && height >= 2 * line + 4)
    text = event.time + "\n" + text;
  lv_obj_t *label = this->label_(block, text, small, ink_on(color));
  lv_obj_set_pos(label, 5, 2);
  lv_obj_set_size(label, std::max<int32_t>(8, width - 10 - bars * 7), std::max<int32_t>(line, height - 4));
  lv_label_set_long_mode(label, LV_LABEL_LONG_DOT);
  return block;
}

lv_obj_t *HubbubDisplay::all_day_chip_(lv_obj_t *parent, const std::string &text, uint32_t color, bool birthday,
                                       bool narrow, const char *symbol) {
  lv_obj_t *chip = lv_obj_create(parent);
  plain(chip);
  lv_obj_set_scrollable(chip, false);
  // an event filled with its color; a birthday framed, so it is not taken for someone's event
  uint32_t ink = birthday ? this->color_(0x1b1f23, 0xe8eaed) : ink_on(color);
  lv_obj_set_style_bg_opa(chip, birthday ? LV_OPA_TRANSP : LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(chip, lv_color_hex(color), 0);
  lv_obj_set_style_border_width(chip, birthday ? 2 : 0, 0);
  lv_obj_set_style_border_color(chip, lv_color_hex(color), 0);
  lv_obj_set_style_radius(chip, 8, 0);
  lv_obj_set_style_pad_hor(chip, narrow ? 4 : 8, 0);
  lv_obj_set_style_pad_ver(chip, 2, 0);
  lv_obj_set_style_pad_column(chip, 4, 0);
  lv_obj_set_flex_flow(chip, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(chip, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_set_size(chip, narrow ? LV_PCT(100) : LV_SIZE_CONTENT, LV_SIZE_CONTENT);
  lv_obj_set_style_max_width(chip, LV_PCT(100), 0);
  // a cake for a birthday, where there is room for it (or another picture: a meal's)
  if (birthday && !narrow)
    this->label_(chip, this->symbol_(SYMBOL_CAKE, ""), this->font_large_->get_lv_font(), color);
  else if (symbol != nullptr && !narrow && has_glyph(this->font_large_->get_lv_font(), symbol))
    this->label_(chip, symbol, this->font_large_->get_lv_font(), ink);
  lv_obj_t *label = this->label_(chip, text, this->font_small_->get_lv_font(), ink);
  if (narrow) {
    lv_obj_set_flex_grow(label, 1);
    lv_obj_set_height(label, lv_font_get_line_height(this->font_small_->get_lv_font()));
    lv_label_set_long_mode(label, LV_LABEL_LONG_DOT);
  }
  return chip;
}

void HubbubDisplay::grid_scroll_to_(int first, bool today) {
  lv_obj_update_layout(this->grid_);
  if (this->grid_scroll_ >= 0) {
    lv_obj_scroll_to_y(this->grid_, this->grid_scroll_, LV_ANIM_OFF);
    return;
  }
  // a little before the first event; today, an hour before now
  int minute = first >= 0 ? first - 30 : 8 * 60;
#ifdef USE_TIME
  ESPTime now = this->time_ != nullptr ? this->time_->now() : ESPTime{};
  if (today && now.is_valid() && now.strftime("%Y-%m-%d") == this->date_)
    minute = now.hour * 60 + now.minute - 60;
#endif
  minute = std::max(0, minute - this->grid_from_ * 60);
  lv_obj_scroll_to_y(this->grid_, minute * GRID_HOUR / 60, LV_ANIM_OFF);
}

// The hour now, if the data is today's; -1 otherwise.
int HubbubDisplay::now_hour_() const {
#ifdef USE_TIME
  if (this->time_ != nullptr) {
    ESPTime now = this->time_->now();
    if (now.is_valid() && now.strftime("%Y-%m-%d") == this->date_)
      return now.hour;
  }
#endif
  return -1;
}

void HubbubDisplay::place_now_line_() {
#ifdef USE_TIME
  if (this->now_line_ == nullptr || this->time_ == nullptr)
    return;
  ESPTime now = this->time_->now();
  int minute = now.hour * 60 + now.minute - this->grid_from_ * 60;
  bool shown = now.is_valid() && now.strftime("%Y-%m-%d") == this->date_ && minute >= 0 &&
               minute < (this->grid_to_ - this->grid_from_) * 60;
  lv_obj_set_hidden(this->now_line_, !shown);
  if (shown)
    lv_obj_set_y(this->now_line_, minute * GRID_HOUR / 60 - 1);
#endif
}

void HubbubDisplay::render_day_grid_() {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  uint32_t neutral = this->color_(0xd5dae0, 0x3a4048);
  const lv_font_t *small = this->font_small_->get_lv_font();
  size_t day = this->cal_day_;
  const Day &shown = this->week_[day];
  const std::vector<Event> &events = this->events_on_(day);
  size_t base = day == 0 && !this->events_.empty() ? TODAY_EVENTS : day;
  int members = static_cast<int>(this->members_.size());
  // the first member taking part, or -1
  auto member_of = [members](const Event &event) {
    for (int w : event.who) {
      if (w >= 0 && w < members)
        return w;
    }
    return -1;
  };
  auto for_member = [&](const Event &event) { return member_of(event) >= 0; };
  // a column per member, and one before them for what is for nobody in particular
  bool everyone = members == 0 || std::any_of(events.begin(), events.end(), [&](const Event &event) {
                    return event.from >= 0 && !for_member(event);
                  });
  int columns = members + (everyone ? 1 : 0);
  int32_t axis = this->h12_ ? 56 : 34;
  int32_t width = lv_obj_get_content_width(this->week_tab_);
  int32_t column = (width - axis) / columns;

  lv_obj_t *heads = lv_obj_create(this->week_tab_);
  plain(heads);
  lv_obj_set_scrollable(heads, false);
  lv_obj_set_size(heads, LV_PCT(100), LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(heads, LV_FLEX_FLOW_ROW);
  lv_obj_set_style_pad_left(heads, axis + 3, 0);
  lv_obj_set_style_pad_column(heads, 6, 0);
  for (int c = 0; c < columns; c++) {
    int m = everyone ? c - 1 : c;
    uint32_t color = m < 0 ? neutral : this->members_[m].color;
    lv_obj_t *head = this->label_(heads, m < 0 ? this->label_text_("everyone") : this->members_[m].name, small,
                                  m < 0 ? text : ink_on(color));
    lv_obj_set_size(head, column - 6, lv_font_get_line_height(small) + 6);
    lv_obj_set_style_bg_opa(head, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(head, lv_color_hex(color), 0);
    lv_obj_set_style_radius(head, 14, 0);
    lv_obj_set_style_pad_top(head, 3, 0);
    lv_obj_set_style_text_align(head, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_long_mode(head, LV_LABEL_LONG_DOT);
  }

  // birthdays and what takes all day, above the hours, and the day's meals
  size_t all_day = shown.birthdays.size() + shown.meals.size();
  for (const auto &event : events)
    all_day += event.from < 0 ? 1 : 0;
  if (all_day > 0) {
    lv_obj_t *strip = lv_obj_create(this->week_tab_);
    plain(strip);
    lv_obj_set_scrollable(strip, false);
    lv_obj_set_size(strip, LV_PCT(100), LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(strip, LV_FLEX_FLOW_ROW_WRAP);
    lv_obj_set_flex_align(strip, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_left(strip, axis + 3, 0);
    lv_obj_set_style_pad_column(strip, 6, 0);
    lv_obj_set_style_pad_row(strip, 4, 0);
    size_t chips = 0;
    for (const auto &birthday : shown.birthdays) {
      if (chips++ < 4)
        this->all_day_chip_(strip, birthday, BIRTHDAY, true, false);
    }
    for (const auto &event : events) {
      if (event.from >= 0 || chips++ >= 4)
        continue;
      uint32_t color = for_member(event) ? this->members_[member_of(event)].color
                       : event.has_color ? event.color
                                         : neutral;
      this->all_day_chip_(strip, event.title, color, false, false);
    }
    if (chips > 4)
      this->label_(strip, this->label_text_("more", static_cast<int>(chips - 4)), small, muted);
    // the meals in their cook's color, held to change them
    for (size_t j = 0; j < shown.meals.size() && j < MEAL_STRIDE; j++) {
      const Meal &meal = shown.meals[j];
      bool has_cook = meal.cook >= 0 && meal.cook < members;
      lv_obj_t *chip = this->all_day_chip_(strip, this->label_text_(meal.slot.c_str()) + ": " + meal.title,
                                           has_cook ? this->members_[meal.cook].color : neutral, false, false,
                                           SYMBOL_MEAL);
      if (!meal.id.empty() && this->can_edit_("meal"))
        this->holdable_(chip, TAB_WEEK, KIND_MEAL, day * MEAL_STRIDE + j);
    }
  }

  int first = -1, last = 0;
  for (const auto &event : events) {
    if (event.from < 0)
      continue;
    first = first < 0 ? event.from : std::min(first, event.from);
    last = std::max(last, event.to);
  }
  int from = first < 0 ? 7 : std::min(7, first / 60);
  int to = std::min(24, std::max({21, (last + 59) / 60, day == 0 ? this->now_hour_() + 2 : 0}));
  this->time_grid_(from, to);

  size_t blocks = 0;
  bool hold = this->can_edit_("event") && !shown.date.empty();
  for (int c = 0; c < columns && blocks < GRID_MAX_BLOCKS; c++) {
    int m = everyone ? c - 1 : c;
    std::vector<const Event *> mine;
    for (const auto &event : events) {
      if (event.from < 0)
        continue;
      bool here = m < 0 ? !for_member(event) : std::find(event.who.begin(), event.who.end(), m) != event.who.end();
      if (here)
        mine.push_back(&event);
    }
    std::stable_sort(mine.begin(), mine.end(), by_start);
    std::vector<int> lane, count;
    lanes_of(mine, lane, count);
    for (size_t i = 0; i < mine.size() && blocks < GRID_MAX_BLOCKS; i++, blocks++) {
      const Event &event = *mine[i];
      int32_t share = column / count[i];
      uint32_t color = m >= 0 ? this->members_[m].color : event.has_color ? event.color : neutral;
      lv_obj_t *block =
          this->grid_block_(event, axis + c * column + lane[i] * share + 3, share - 6, color, {}, true);
      size_t n = static_cast<size_t>(mine[i] - events.data());
      if (hold && !event.id.empty() && n < EVENT_STRIDE)
        this->holdable_(block, TAB_WEEK, KIND_EVENT, base * EVENT_STRIDE + n);
    }
  }
  if (day == 0) {
    this->now_line_ = this->dot_(this->grid_, 3, NOW_RED);
    lv_obj_set_size(this->now_line_, width - axis, 3);
    lv_obj_set_x(this->now_line_, axis);
    this->place_now_line_();
  }
  this->grid_scroll_to_(first, day == 0);
}

void HubbubDisplay::render_week_grid_() {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  uint32_t neutral = this->color_(0xd5dae0, 0x3a4048);
  const lv_font_t *small = this->font_small_->get_lv_font();
  size_t days = this->week_.size();
  int members = static_cast<int>(this->members_.size());
  int32_t axis = this->h12_ ? 56 : 34;
  int32_t width = lv_obj_get_content_width(this->week_tab_);
  int32_t column = (width - axis) / static_cast<int32_t>(days);
  auto &rows = this->rows_[TAB_WEEK];
  // An event in the color of the first one taking part; the others as bars on it.
  auto color_of = [&](const Event &event, std::vector<uint32_t> *more) {
    uint32_t color = 0;
    bool found = false;
    for (int w : event.who) {
      if (w < 0 || w >= members)
        continue;
      if (!found)
        color = this->members_[w].color;
      else if (more != nullptr)
        more->push_back(this->members_[w].color);
      found = true;
    }
    return found ? color : event.has_color ? event.color : neutral;
  };
  auto open_day = [&](lv_obj_t *obj, size_t day) {
    lv_obj_set_clickable(obj, true);
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_OPEN_DAY, day, obj}));
    lv_obj_add_event_cb(obj, on_click, LV_EVENT_SHORT_CLICKED, rows.back().get());
  };

  // the days' names; a tap shows that day
  lv_obj_t *heads = lv_obj_create(this->week_tab_);
  plain(heads);
  lv_obj_set_scrollable(heads, false);
  lv_obj_set_size(heads, LV_PCT(100), LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(heads, LV_FLEX_FLOW_ROW);
  lv_obj_set_style_pad_left(heads, axis, 0);
  lv_obj_set_style_pad_column(heads, 0, 0);
  for (size_t d = 0; d < days; d++) {
    lv_obj_t *head = this->label_(heads, this->week_[d].label, small, d == 0 ? this->accent_ : text);
    lv_obj_set_size(head, column, lv_font_get_line_height(small) + 6);
    lv_obj_set_style_pad_top(head, 3, 0);
    lv_obj_set_style_radius(head, 10, 0);
    lv_obj_set_style_text_align(head, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_bg_color(head, lv_color_hex(this->accent_), LV_STATE_PRESSED);
    lv_obj_set_style_bg_opa(head, LV_OPA_20, LV_STATE_PRESSED);
    lv_label_set_long_mode(head, LV_LABEL_LONG_DOT);
    open_day(head, d);
  }

  // birthdays and what takes all day: two a day, then how many more
  bool all_day = false;
  for (size_t d = 0; d < days && !all_day; d++) {
    const auto &events = this->events_on_(d);
    all_day = !this->week_[d].birthdays.empty() ||
              std::any_of(events.begin(), events.end(), [](const Event &event) { return event.from < 0; });
  }
  if (all_day) {
    lv_obj_t *strip = lv_obj_create(this->week_tab_);
    plain(strip);
    lv_obj_set_scrollable(strip, false);
    lv_obj_set_size(strip, LV_PCT(100), LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(strip, LV_FLEX_FLOW_ROW);
    lv_obj_set_style_pad_left(strip, axis, 0);
    lv_obj_set_style_pad_column(strip, 0, 0);
    for (size_t d = 0; d < days; d++) {
      lv_obj_t *cell = lv_obj_create(strip);
      plain(cell);
      lv_obj_set_scrollable(cell, false);
      lv_obj_set_size(cell, column, LV_SIZE_CONTENT);
      lv_obj_set_flex_flow(cell, LV_FLEX_FLOW_COLUMN);
      lv_obj_set_style_pad_hor(cell, 1, 0);
      lv_obj_set_style_pad_row(cell, 2, 0);
      size_t chips = 0;
      for (const auto &birthday : this->week_[d].birthdays) {
        if (chips++ < 2)
          this->all_day_chip_(cell, birthday, BIRTHDAY, true, true);
      }
      for (const auto &event : this->events_on_(d)) {
        if (event.from >= 0 || chips++ >= 2)
          continue;
        this->all_day_chip_(cell, event.title, color_of(event, nullptr), false, true);
      }
      if (chips > 2)
        this->label_(cell, this->label_text_("more", static_cast<int>(chips - 2)), small, muted);
    }
  }

  int first = -1, last = 0;
  for (size_t d = 0; d < days; d++) {
    for (const auto &event : this->events_on_(d)) {
      if (event.from < 0)
        continue;
      first = first < 0 ? event.from : std::min(first, event.from);
      last = std::max(last, event.to);
    }
  }
  int from = first < 0 ? 7 : std::min(7, first / 60);
  int to = std::min(24, std::max({21, (last + 59) / 60, this->now_hour_() + 2}));
  this->time_grid_(from, to);
  // a line between the days
  for (size_t d = 1; d < days; d++) {
    lv_obj_t *line = this->dot_(this->grid_, 1, this->line_color_());
    lv_obj_set_style_radius(line, 0, 0);
    lv_obj_set_pos(line, axis + static_cast<int32_t>(d) * column, 0);
    lv_obj_set_size(line, 1, (to - from) * GRID_HOUR);
  }

  size_t blocks = 0;
  bool can_hold = this->can_edit_("event");
  for (size_t d = 0; d < days && blocks < GRID_MAX_BLOCKS; d++) {
    const std::vector<Event> &events = this->events_on_(d);
    size_t base = d == 0 && !this->events_.empty() ? TODAY_EVENTS : d;
    std::vector<const Event *> timed;
    for (const auto &event : events) {
      if (event.from >= 0)
        timed.push_back(&event);
    }
    std::stable_sort(timed.begin(), timed.end(), by_start);
    std::vector<int> lane, count;
    lanes_of(timed, lane, count);
    for (size_t i = 0; i < timed.size() && blocks < GRID_MAX_BLOCKS; i++, blocks++) {
      const Event &event = *timed[i];
      int32_t share = column / count[i];
      std::vector<uint32_t> more;
      uint32_t color = color_of(event, &more);
      lv_obj_t *block = this->grid_block_(event, axis + static_cast<int32_t>(d) * column + lane[i] * share + 2,
                                          share - 3, color, more, false);
      open_day(block, d);
      size_t n = static_cast<size_t>(timed[i] - events.data());
      if (can_hold && !event.id.empty() && !this->week_[d].date.empty() && n < EVENT_STRIDE)
        this->holdable_(block, TAB_WEEK, KIND_EVENT, base * EVENT_STRIDE + n);
    }
  }
  this->now_line_ = this->dot_(this->grid_, 3, NOW_RED);
  lv_obj_set_size(this->now_line_, column, 3);
  lv_obj_set_x(this->now_line_, axis);
  this->place_now_line_();
  this->grid_scroll_to_(first, true);
}

void HubbubDisplay::render_tasks_() {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *body = this->font_body_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();
  bool plus = this->can_("task");
  lv_obj_set_hidden(this->tasks_plus_, !plus);

  for (size_t i = 0; i < this->members_.size(); i++) {
    const Member &member = this->members_[i];
    bool chosen = static_cast<int>(i) == this->selected_;
    lv_obj_t *chip = lv_obj_create(this->picker_);
    plain(chip);
    lv_obj_set_clickable(chip, true);
    lv_obj_set_scrollable(chip, false);
    lv_obj_set_size(chip, LV_SIZE_CONTENT, 52);
    lv_obj_set_style_pad_hor(chip, 18, 0);
    lv_obj_set_style_radius(chip, 26, 0);
    lv_obj_set_style_border_width(chip, 3, 0);
    lv_obj_set_style_border_color(chip, lv_color_hex(member.color), 0);
    lv_obj_set_style_bg_opa(chip, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(chip, lv_color_hex(chosen ? member.color : this->color_(0xffffff, 0x1c1f23)), 0);
    std::string name = member.name;
    if (member.open > 0)
      name += "  " + std::to_string(member.open);
    lv_obj_t *label = this->label_(chip, name, body, chosen ? 0xffffff : text);
    lv_obj_center(label);
    auto &rows = this->rows_[TAB_TASKS];
    rows.push_back(std::unique_ptr<Row>(new Row{this, KIND_PICK, i, chip}));
    lv_obj_add_event_cb(chip, on_click, LV_EVENT_CLICKED, rows.back().get());
  }

  // Nobody chosen yet: instead of the small names at the top, a big face for everyone.
  // A child finds its own color and letter without reading.
  // The faces sit in the list itself, wrapping, rather than in a box of their own:
  // every object inside another costs stack when it is drawn (see MIN_LOOP_TASK_STACK
  // in __init__.py).
  lv_obj_set_hidden(this->picker_, this->selected_ < 0);
  // Wrapping either way: the faces, and the reward tiles under a member's tasks (the
  // task rows are as wide as the list, one to a line).
  lv_obj_set_flex_flow(this->task_list_, LV_FLEX_FLOW_ROW_WRAP);
  lv_obj_set_flex_align(this->task_list_, this->selected_ < 0 ? LV_FLEX_ALIGN_CENTER : LV_FLEX_ALIGN_START,
                        LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START);
  lv_obj_set_style_pad_column(this->task_list_, 12, 0);
  if (this->selected_ < 0) {
    lv_obj_t *prompt = this->label_(this->task_list_, this->label_text_("who"), large, muted);
    lv_obj_set_width(prompt, LV_PCT(100));
    lv_obj_set_style_text_align(prompt, LV_TEXT_ALIGN_CENTER, 0);
    for (size_t i = 0; i < this->members_.size(); i++) {
      const Member &member = this->members_[i];
      lv_obj_t *face = this->face_(this->task_list_, i, KIND_PICK, this->rows_[TAB_TASKS]);
      this->label_(face, member.open > 0 ? this->label_text_("todo", member.open) : " ",
                   this->font_small_->get_lv_font(), muted);
    }
    if (plus)
      this->room_for_plus_(this->task_list_);
    return;
  }
  bool any = false;
  for (size_t i = 0; i < this->tasks_.size(); i++) {
    const Task &task = this->tasks_[i];
    bool mine = false;
    for (int f : task.open_for)
      mine |= f == this->selected_;
    if (!mine)
      continue;
    any = true;
    this->check_row_(this->task_list_, KIND_TASK, i, this->done_.count(task.id) > 0);
  }
  if (!any) {
    lv_obj_t *done = this->label_(this->task_list_, this->label_text_("all_done"), large, GREEN);
    lv_obj_set_style_pad_top(done, 40, 0);
    lv_obj_set_width(done, LV_PCT(100));
    lv_obj_set_style_text_align(done, LV_TEXT_ALIGN_CENTER, 0);
  }
  this->render_rewards_();
  if (plus)
    this->room_for_plus_(this->task_list_);
}

lv_obj_t *HubbubDisplay::face_(lv_obj_t *parent, size_t index, int kind, std::vector<std::unique_ptr<Row>> &rows) {
  // a big face for "Who are you?": a child finds its own color and letter without reading
  const Member &member = this->members_[index];
  lv_obj_t *face = this->card_(parent);
  lv_obj_set_clickable(face, true);
  lv_obj_set_size(face, 176, LV_SIZE_CONTENT);
  lv_obj_set_style_pad_ver(face, 16, 0);
  lv_obj_set_style_pad_row(face, 8, 0);
  lv_obj_set_style_bg_color(face, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)), LV_STATE_PRESSED);
  lv_obj_set_flex_flow(face, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_flex_align(face, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_remove_flag(this->avatar_(face, member, 88, this->font_large_->get_lv_font()), LV_OBJ_FLAG_CLICKABLE);
  lv_obj_t *name = this->label_(face, member.name, this->font_body_->get_lv_font(), this->color_(0x1b1f23, 0xe8eaed));
  lv_obj_set_width(name, LV_PCT(100));
  lv_obj_set_style_text_align(name, LV_TEXT_ALIGN_CENTER, 0);
  lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);
  rows.push_back(std::unique_ptr<Row>(new Row{this, kind, index, face}));
  lv_obj_add_event_cb(face, on_click, LV_EVENT_CLICKED, rows.back().get());
  return face;
}

void HubbubDisplay::render_shopping_() {
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *small = this->font_small_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();
  if (this->lists_.empty()) {
    lv_obj_t *empty = this->label_(this->shopping_tab_, this->label_text_("empty_list"), large, muted);
    lv_obj_set_style_pad_top(empty, 40, 0);
    lv_obj_set_width(empty, LV_PCT(100));
    lv_obj_set_style_text_align(empty, LV_TEXT_ALIGN_CENTER, 0);
  }
  for (size_t l = 0; l < this->lists_.size(); l++) {
    const ShoppingList &list = this->lists_[l];
    if (this->lists_.size() > 1) {
      lv_obj_t *heading = this->label_(this->shopping_tab_, list.name, small, muted);
      lv_obj_set_style_pad_top(heading, l ? 8 : 0, 0);
    }
    // a small heading where the next group of the shop starts, when there is more than one
    size_t shown = std::min(list.items.size(), ITEM_STRIDE);
    auto known = [&](int aisle) { return aisle >= 0 && static_cast<size_t>(aisle) < this->aisles_.size(); };
    bool grouped = std::any_of(list.items.begin(), list.items.begin() + shown, [&](const Item &item) {
      return known(item.aisle) && item.aisle != list.items.front().aisle;
    });
    int aisle = -1;
    for (size_t i = 0; i < shown; i++) {
      const Item &item = list.items[i];
      if (grouped && known(item.aisle) && item.aisle != aisle) {
        lv_obj_t *heading = this->label_(this->shopping_tab_, this->aisles_[item.aisle], small, muted);
        lv_obj_set_style_pad_top(heading, i ? 6 : 0, 0);
        lv_obj_set_style_pad_left(heading, this->lists_.size() > 1 ? 12 : 0, 0);
        aisle = item.aisle;
      }
      this->check_row_(this->shopping_tab_, KIND_ITEM, l * ITEM_STRIDE + i, this->done_.count(item.id) > 0);
    }
  }
  if (!this->can_add_())
    return;
  this->room_for_plus_(this->shopping_tab_);
  this->plus_(this->shopping_tab_, KIND_ADD_OPEN, this->rows_[TAB_SHOPPING]);
}

void HubbubDisplay::room_for_plus_(lv_obj_t *parent) {
  // room below the last row, so the "+" never covers one
  lv_obj_t *room = lv_obj_create(parent);
  plain(room);
  lv_obj_set_size(room, LV_PCT(100), 76);
}

lv_obj_t *HubbubDisplay::plus_(lv_obj_t *parent, int kind, std::vector<std::unique_ptr<Row>> &rows) {
  // A big "+" that stays in the corner while the list scrolls (made last, so it is on top).
  lv_obj_t *add = this->round_button_(parent, "", kind, 76, this->accent_, 0xffffff, rows);
  lv_obj_add_flag(add, LV_OBJ_FLAG_FLOATING);
  lv_obj_align(add, LV_ALIGN_BOTTOM_RIGHT, 0, 0);
  // the plus is drawn, so it is as bold as a child needs whatever the font
  for (const lv_point_precise_t *points : {PLUS_ACROSS, PLUS_DOWN}) {
    lv_obj_t *line = lv_line_create(add);
    lv_line_set_points(line, points, 2);
    lv_obj_set_style_line_width(line, 6, 0);
    lv_obj_set_style_line_color(line, lv_color_hex(0xffffff), 0);
    lv_obj_set_style_line_rounded(line, true, 0);
  }
  return add;
}

// ------------------------------------------------------------------ adding to a shopping list

const char *HubbubDisplay::symbol_(const char *symbol, const char *fallback) const {
  return has_glyph(this->font_large_->get_lv_font(), symbol) ? symbol : fallback;
}

uint32_t HubbubDisplay::picture_color_(uint32_t color) const {
  if (this->dark_)
    return color;
  // The colors are chosen for a dark background; on white, milk and eggs would hardly
  // show. Seven tenths of each channel keeps the hue and gives them an outline.
  uint32_t r = ((color >> 16) & 0xff) * 7 / 10, g = ((color >> 8) & 0xff) * 7 / 10, b = (color & 0xff) * 7 / 10;
  return (r << 16) | (g << 8) | b;
}

uint32_t HubbubDisplay::icon_color_(const std::string &icon) const {
  for (const auto &quick : this->quick_) {
    if (quick.icon == icon)
      return quick.color;
  }
  return this->accent_;
}

bool HubbubDisplay::on_list_(const Quick &quick) const {
  if (this->added_.count(this->add_list_id_ + '\n' + quick.name))
    return true;
  for (const auto &list : this->lists_) {
    if (list.id != this->add_list_id_)
      continue;
    for (const auto &item : list.items) {
      // Hubbub gives an item the picture that belongs to its name.
      if (!item.ghost && (item.name == quick.name || (!quick.icon.empty() && item.icon == quick.icon)))
        return true;
    }
  }
  return false;
}

lv_obj_t *HubbubDisplay::round_button_(lv_obj_t *parent, const char *text, int kind, int size, uint32_t background,
                                       uint32_t color, std::vector<std::unique_ptr<Row>> &rows) {
  lv_obj_t *button = this->dot_(parent, size, background);
  lv_obj_set_clickable(button, true);
  lv_obj_set_style_opa(button, LV_OPA_70, LV_STATE_PRESSED);
  lv_obj_t *label = this->label_(button, text, this->font_large_->get_lv_font(), color);
  lv_obj_center(label);
  rows.push_back(std::unique_ptr<Row>(new Row{this, kind, 0, button}));
  lv_obj_add_event_cb(button, on_click, LV_EVENT_CLICKED, rows.back().get());
  return button;
}

void HubbubDisplay::build_add_() {
  uint32_t background = this->color_(0xf4f5f7, 0x111315);
  uint32_t card = this->color_(0xffffff, 0x1c1f23);
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  const lv_font_t *body = this->font_body_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();
  this->kb_shift_ = this->symbol_(SYMBOL_SHIFT, "^");
  this->kb_back_ = this->symbol_(SYMBOL_BACKSPACE, "<");
  this->kb_ok_ = this->symbol_(SYMBOL_CHECK, "OK");

  // Over everything else, also the tab bar: one thing to do at a time.
  this->sheet_ = lv_obj_create(lv_screen_active());
  plain(this->sheet_);
  lv_obj_set_clickable(this->sheet_, true);  // or a tap between the pictures would reach the tabs below
  lv_obj_set_scrollable(this->sheet_, false);
  lv_obj_set_size(this->sheet_, LV_PCT(100), LV_PCT(100));
  lv_obj_set_style_bg_opa(this->sheet_, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(this->sheet_, lv_color_hex(background), 0);
  lv_obj_set_flex_flow(this->sheet_, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_hidden(this->sheet_, true);

  // close · which list · what was just added · pictures or keyboard
  lv_obj_t *bar = lv_obj_create(this->sheet_);
  plain(bar);
  lv_obj_set_scrollable(bar, false);
  lv_obj_set_size(bar, LV_PCT(100), 80);
  lv_obj_set_style_pad_hor(bar, 12, 0);
  lv_obj_set_style_pad_column(bar, 12, 0);
  lv_obj_set_flex_flow(bar, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(bar, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  this->round_button_(bar, this->symbol_(SYMBOL_CLOSE, "x"), KIND_ADD_CLOSE, 56, card, text, this->sheet_rows_);
  this->add_chips_ = lv_obj_create(bar);
  plain(this->add_chips_);
  lv_obj_set_height(this->add_chips_, LV_SIZE_CONTENT);
  lv_obj_set_flex_grow(this->add_chips_, 1);
  lv_obj_set_flex_flow(this->add_chips_, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(this->add_chips_, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_set_style_pad_column(this->add_chips_, 10, 0);
  lv_obj_set_scroll_dir(this->add_chips_, LV_DIR_HOR);
  lv_obj_set_scrollbar_mode(this->add_chips_, LV_SCROLLBAR_MODE_OFF);
  this->add_toast_ = this->label_(bar, "", body, GREEN);
  lv_obj_set_style_max_width(this->add_toast_, LV_PCT(35), 0);
  lv_label_set_long_mode(this->add_toast_, LV_LABEL_LONG_DOT);
  lv_obj_set_hidden(this->add_toast_, true);
  this->add_mode_ = this->round_button_(bar, "", KIND_ADD_MODE, 56, this->accent_, 0xffffff, this->sheet_rows_);

  this->add_grid_ = lv_obj_create(this->sheet_);
  plain(this->add_grid_);
  lv_obj_set_width(this->add_grid_, LV_PCT(100));
  lv_obj_set_flex_grow(this->add_grid_, 1);
  lv_obj_set_flex_flow(this->add_grid_, LV_FLEX_FLOW_ROW_WRAP);
  lv_obj_set_style_pad_all(this->add_grid_, 12, 0);
  lv_obj_set_style_pad_top(this->add_grid_, 0, 0);
  lv_obj_set_style_pad_row(this->add_grid_, 10, 0);
  lv_obj_set_style_pad_column(this->add_grid_, 10, 0);
  lv_obj_set_scroll_dir(this->add_grid_, LV_DIR_VER);
  lv_obj_set_scrollbar_mode(this->add_grid_, LV_SCROLLBAR_MODE_ACTIVE);

  this->add_typing_ = lv_obj_create(this->sheet_);
  plain(this->add_typing_);
  lv_obj_set_scrollable(this->add_typing_, false);
  lv_obj_set_width(this->add_typing_, LV_PCT(100));
  lv_obj_set_flex_grow(this->add_typing_, 1);
  lv_obj_set_flex_flow(this->add_typing_, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_style_pad_all(this->add_typing_, 12, 0);
  lv_obj_set_style_pad_top(this->add_typing_, 0, 0);
  lv_obj_set_style_pad_row(this->add_typing_, 12, 0);
  lv_obj_set_hidden(this->add_typing_, true);

  this->input_ = lv_textarea_create(this->add_typing_);
  lv_textarea_set_one_line(this->input_, true);
  lv_textarea_set_max_length(this->input_, MAX_ITEM_NAME);
  lv_obj_set_width(this->input_, LV_PCT(100));
  lv_obj_set_style_text_font(this->input_, large, 0);
  lv_obj_set_style_text_color(this->input_, lv_color_hex(text), 0);
  lv_obj_set_style_bg_color(this->input_, lv_color_hex(card), 0);
  lv_obj_set_style_bg_opa(this->input_, LV_OPA_COVER, 0);
  lv_obj_set_style_border_width(this->input_, 2, 0);
  lv_obj_set_style_border_color(this->input_, lv_color_hex(this->accent_), 0);
  lv_obj_set_style_radius(this->input_, 14, 0);
  lv_obj_set_style_pad_all(this->input_, 14, 0);
  lv_obj_set_style_text_color(this->input_, lv_color_hex(this->color_(0x6b7280, 0x9aa0a6)),
                              LV_PART_TEXTAREA_PLACEHOLDER);
  // the cursor: a thin line, not a block over the next letter
  lv_obj_set_style_bg_opa(this->input_, LV_OPA_TRANSP, LV_PART_CURSOR | LV_STATE_FOCUSED);
  lv_obj_set_style_border_side(this->input_, LV_BORDER_SIDE_LEFT, LV_PART_CURSOR | LV_STATE_FOCUSED);
  lv_obj_set_style_border_width(this->input_, 3, LV_PART_CURSOR | LV_STATE_FOCUSED);
  lv_obj_set_style_border_color(this->input_, lv_color_hex(this->accent_), LV_PART_CURSOR | LV_STATE_FOCUSED);
  lv_obj_add_state(this->input_, LV_STATE_FOCUSED);  // shows the cursor

  this->keys_ = lv_buttonmatrix_create(this->add_typing_);
  lv_obj_set_width(this->keys_, LV_PCT(100));
  lv_obj_set_flex_grow(this->keys_, 1);
  lv_obj_set_style_bg_opa(this->keys_, LV_OPA_TRANSP, 0);
  lv_obj_set_style_border_width(this->keys_, 0, 0);
  lv_obj_set_style_pad_all(this->keys_, 0, 0);
  lv_obj_set_style_pad_row(this->keys_, 8, 0);
  lv_obj_set_style_pad_column(this->keys_, 8, 0);
  lv_obj_set_style_text_font(this->keys_, large, LV_PART_ITEMS);
  lv_obj_set_style_text_color(this->keys_, lv_color_hex(text), LV_PART_ITEMS);
  lv_obj_set_style_bg_color(this->keys_, lv_color_hex(card), LV_PART_ITEMS);
  lv_obj_set_style_bg_opa(this->keys_, LV_OPA_COVER, LV_PART_ITEMS);
  lv_obj_set_style_radius(this->keys_, 12, LV_PART_ITEMS);
  lv_obj_set_style_border_width(this->keys_, 1, LV_PART_ITEMS);
  lv_obj_set_style_border_color(this->keys_, lv_color_hex(this->line_color_()), LV_PART_ITEMS);
  lv_obj_set_style_shadow_width(this->keys_, 0, LV_PART_ITEMS);
  lv_obj_set_style_bg_color(this->keys_, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)),
                            LV_PART_ITEMS | LV_STATE_PRESSED);
  // the "put it on the list" key
  lv_obj_set_style_bg_color(this->keys_, lv_color_hex(GREEN), LV_PART_ITEMS | LV_STATE_CHECKED);
  lv_obj_set_style_text_color(this->keys_, lv_color_hex(0xffffff), LV_PART_ITEMS | LV_STATE_CHECKED);
  lv_obj_add_event_cb(this->keys_, on_key, LV_EVENT_VALUE_CHANGED, this);
  this->set_keyboard_(KB_UPPER);

  // for a task or an event: who and when, then a big check mark
  this->details_ = lv_obj_create(this->sheet_);
  plain(this->details_);
  lv_obj_set_width(this->details_, LV_PCT(100));
  lv_obj_set_flex_grow(this->details_, 1);
  lv_obj_set_flex_flow(this->details_, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_style_pad_all(this->details_, 12, 0);
  lv_obj_set_style_pad_top(this->details_, 0, 0);
  lv_obj_set_style_pad_row(this->details_, 8, 0);
  lv_obj_set_scroll_dir(this->details_, LV_DIR_VER);
  lv_obj_set_scrollbar_mode(this->details_, LV_SCROLLBAR_MODE_ACTIVE);
  lv_obj_set_hidden(this->details_, true);

  // an adult's PIN: what is going on and how many digits on the left, the digits on the right
  this->pin_panel_ = lv_obj_create(this->sheet_);
  plain(this->pin_panel_);
  lv_obj_set_scrollable(this->pin_panel_, false);
  lv_obj_set_width(this->pin_panel_, LV_PCT(100));
  lv_obj_set_flex_grow(this->pin_panel_, 1);
  lv_obj_set_flex_flow(this->pin_panel_, LV_FLEX_FLOW_ROW);
  lv_obj_set_style_pad_all(this->pin_panel_, 12, 0);
  lv_obj_set_style_pad_top(this->pin_panel_, 0, 0);
  lv_obj_set_style_pad_column(this->pin_panel_, 16, 0);
  lv_obj_set_hidden(this->pin_panel_, true);
  lv_obj_t *left = lv_obj_create(this->pin_panel_);
  plain(left);
  lv_obj_set_scrollable(left, false);
  lv_obj_set_height(left, LV_PCT(100));
  lv_obj_set_flex_grow(left, 1);
  lv_obj_set_flex_flow(left, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_flex_align(left, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_set_style_pad_row(left, 24, 0);
  this->pin_head_ = this->label_(left, "", large, text);
  lv_obj_set_width(this->pin_head_, LV_PCT(100));
  lv_obj_set_style_text_align(this->pin_head_, LV_TEXT_ALIGN_CENTER, 0);
  lv_label_set_long_mode(this->pin_head_, LV_LABEL_LONG_WRAP);
  this->pin_dots_ = lv_obj_create(left);
  plain(this->pin_dots_);
  lv_obj_set_scrollable(this->pin_dots_, false);
  lv_obj_set_size(this->pin_dots_, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(this->pin_dots_, LV_FLEX_FLOW_ROW);
  lv_obj_set_style_pad_column(this->pin_dots_, 14, 0);
  this->pin_keys_ = lv_buttonmatrix_create(this->pin_panel_);
  int32_t width = this->lvgl_ != nullptr ? lv_display_get_horizontal_resolution(this->lvgl_->get_disp()) : 800;
  lv_obj_set_size(this->pin_keys_, std::min<int32_t>(380, width * 55 / 100), LV_PCT(100));
  lv_obj_set_style_bg_opa(this->pin_keys_, LV_OPA_TRANSP, 0);
  lv_obj_set_style_border_width(this->pin_keys_, 0, 0);
  lv_obj_set_style_pad_all(this->pin_keys_, 0, 0);
  lv_obj_set_style_pad_row(this->pin_keys_, 8, 0);
  lv_obj_set_style_pad_column(this->pin_keys_, 8, 0);
  lv_obj_set_style_text_font(this->pin_keys_, large, LV_PART_ITEMS);
  lv_obj_set_style_text_color(this->pin_keys_, lv_color_hex(text), LV_PART_ITEMS);
  lv_obj_set_style_bg_color(this->pin_keys_, lv_color_hex(card), LV_PART_ITEMS);
  lv_obj_set_style_bg_opa(this->pin_keys_, LV_OPA_COVER, LV_PART_ITEMS);
  lv_obj_set_style_radius(this->pin_keys_, 12, LV_PART_ITEMS);
  lv_obj_set_style_border_width(this->pin_keys_, 1, LV_PART_ITEMS);
  lv_obj_set_style_border_color(this->pin_keys_, lv_color_hex(this->line_color_()), LV_PART_ITEMS);
  lv_obj_set_style_shadow_width(this->pin_keys_, 0, LV_PART_ITEMS);
  lv_obj_set_style_bg_color(this->pin_keys_, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)),
                            LV_PART_ITEMS | LV_STATE_PRESSED);
  lv_obj_set_style_bg_color(this->pin_keys_, lv_color_hex(GREEN), LV_PART_ITEMS | LV_STATE_CHECKED);
  lv_obj_set_style_text_color(this->pin_keys_, lv_color_hex(0xffffff), LV_PART_ITEMS | LV_STATE_CHECKED);
  this->pin_map_ = {"1", "2", "3", "\n", "4", "5", "6", "\n", "7", "8", "9", "\n", this->kb_back_, "0", this->kb_ok_, ""};
  lv_buttonmatrix_set_map(this->pin_keys_, this->pin_map_.data());
  for (uint32_t i = 0; i < 12; i++)
    lv_buttonmatrix_set_button_ctrl(this->pin_keys_, i, LV_BUTTONMATRIX_CTRL_NO_REPEAT);
  lv_buttonmatrix_set_button_ctrl(this->pin_keys_, 11, LV_BUTTONMATRIX_CTRL_CHECKED);
  lv_obj_add_event_cb(this->pin_keys_, on_pin_key, LV_EVENT_VALUE_CHANGED, this);
}

void HubbubDisplay::set_keyboard_(int mode) {
  bool german = this->keyboard_ == "de";
  const char *const *source = KEYS_NUMBERS;
  if (mode == KB_LOWER) {
    source = german ? KEYS_DE : KEYS_EN;
  } else if (mode == KB_UPPER) {
    source = german ? KEYS_DE_UPPER : KEYS_EN_UPPER;
  }
  this->kb_mode_ = mode;
  this->kb_buffer_ ^= 1;
  auto &map = this->kb_map_[this->kb_buffer_];
  map.clear();
  for (size_t i = 0;; i++) {
    const char *key = source[i];
    if (key[0] == '\x01') {
      key = this->kb_shift_;
    } else if (key[0] == '\x02') {
      key = this->kb_back_;
    } else if (key[0] == '\x03') {
      key = this->kb_ok_;
    }
    map.push_back(key);
    if (source[i][0] == '\0')
      break;
  }
  lv_buttonmatrix_set_map(this->keys_, map.data());
  uint32_t button = 0;
  for (const char *key : map) {
    if (key[0] == '\0')
      break;
    if (key[0] == '\n')
      continue;
    uint8_t width = 2;
    if (key == this->kb_shift_ || key == this->kb_back_) {
      width = 3;
    } else if (key == this->kb_ok_) {
      width = 5;
      lv_buttonmatrix_set_button_ctrl(this->keys_, button, LV_BUTTONMATRIX_CTRL_CHECKED);
    } else if (strcmp(key, " ") == 0) {
      width = 12;
    } else if (strcmp(key, "123") == 0 || strcmp(key, "abc") == 0) {
      width = 4;
    }
    lv_buttonmatrix_set_button_width(this->keys_, button, width);
    if (key != this->kb_back_)
      lv_buttonmatrix_set_button_ctrl(this->keys_, button, LV_BUTTONMATRIX_CTRL_NO_REPEAT);
    button++;
  }
}

void HubbubDisplay::key(const char *text) {
  if (text == nullptr)
    return;
  if (text == this->kb_shift_) {
    this->set_keyboard_(this->kb_mode_ == KB_UPPER ? KB_LOWER : KB_UPPER);
  } else if (text == this->kb_back_) {
    lv_textarea_delete_char(this->input_);
    if (lv_textarea_get_text(this->input_)[0] == '\0' && this->kb_mode_ == KB_LOWER)
      this->set_keyboard_(KB_UPPER);
  } else if (text == this->kb_ok_) {
    this->submit_();
  } else if (strcmp(text, "123") == 0) {
    this->set_keyboard_(KB_NUMBERS);
  } else if (strcmp(text, "abc") == 0) {
    this->set_keyboard_(KB_LOWER);
  } else {
    lv_textarea_add_text(this->input_, text);
    // a capital to begin with, then small letters
    if (this->kb_mode_ == KB_UPPER)
      this->set_keyboard_(KB_LOWER);
  }
}

const Member *HubbubDisplay::adder_() const {
  if (this->selected_ < 0 || static_cast<size_t>(this->selected_) >= this->members_.size())
    return nullptr;
  return &this->members_[this->selected_];
}

void HubbubDisplay::add_item_(const std::string &name) {
  const Member *adder = this->adder_();
  ESP_LOGI(TAG, "Add: %s (%s)", name.c_str(), adder != nullptr ? adder->name.c_str() : "-");
  for (auto *trigger : this->on_add_item_)
    trigger->trigger(this->add_list_id_, name, adder != nullptr ? adder->id : std::string());
}

void HubbubDisplay::submit_() {
  if (this->close_after_toast_)
    return;  // sent already
  std::string name = lv_textarea_get_text(this->input_);
  size_t first = name.find_first_not_of(' '), last = name.find_last_not_of(' ');
  if (first == std::string::npos)
    return;
  name = name.substr(first, last - first + 1);
  if (this->form_ == FORM_TASK || this->form_ == FORM_EVENT || this->form_ == FORM_PLAN) {
    // the title; who and when come next
    this->form_title_ = name;
    this->step_ = STEP_DETAILS;
    this->dirty_ |= DIRTY_ADD;
    return;
  }
  if (this->form_ == FORM_ITEM || (this->form_ == FORM_NOTE && !this->edit_id_.empty())) {
    ESP_LOGI(TAG, "Changed: %s", name.c_str());
    if (this->form_ == FORM_ITEM) {
      for (auto *trigger : this->on_edit_item_)
        trigger->trigger(this->edit_id_, name);
    } else {
      std::string color = this->note_color_ < this->note_colors_.size() ? this->note_colors_[this->note_color_] : "";
      for (auto *trigger : this->on_edit_note_)
        trigger->trigger(this->edit_id_, name, color);
    }
    this->toast_(this->label_text_("saved"));
    this->close_after_toast_ = true;
    return;
  }
  if (this->form_ == FORM_NOTE) {
    std::string color = this->note_color_ < this->note_colors_.size() ? this->note_colors_[this->note_color_] : "";
    ESP_LOGI(TAG, "Note: %s", name.c_str());
    for (auto *trigger : this->on_add_note_)
      trigger->trigger(name, color);
    this->toast_(this->label_text_("pinned"));
  } else {
    if (this->asks_who_())
      return;
    this->add_item_(name);
    this->toast_(name + " · " + this->label_text_("on_list"));
  }
  lv_textarea_set_text(this->input_, "");
  this->set_keyboard_(KB_UPPER);
}

void HubbubDisplay::toast_(const std::string &text, uint32_t color) {
  lv_label_set_text(this->add_toast_, text.c_str());
  lv_obj_set_style_text_color(this->add_toast_, lv_color_hex(color), 0);
  lv_obj_set_hidden(this->add_toast_, false);
  this->toast_at_ = millis();
  this->toast_shown_ = true;
}

void HubbubDisplay::open_add_(bool open) {
  this->add_open_ = open;
  lv_obj_set_hidden(this->sheet_, !open);
  this->toast_shown_ = false;
  lv_obj_set_hidden(this->add_toast_, true);
  lv_textarea_set_text(this->input_, "");
  lv_textarea_set_max_length(this->input_, this->form_ == FORM_NOTE                               ? MAX_NOTE_TEXT
                                           : this->form_ == FORM_SHOP || this->form_ == FORM_ITEM ? MAX_ITEM_NAME
                                                                                                  : MAX_TITLE);
  if (open) {
    this->typing_ = this->quick_.empty();
    this->set_keyboard_(KB_UPPER);
    lv_obj_scroll_to_y(this->add_grid_, 0, LV_ANIM_OFF);
    this->dirty_ |= DIRTY_ADD;
  }
}

void HubbubDisplay::render_add_() {
  uint32_t card = this->color_(0xffffff, 0x1c1f23);
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  const lv_font_t *small = this->font_small_->get_lv_font();
  const lv_font_t *body = this->font_body_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();
  const lv_font_t *icons = this->font_icons_ != nullptr ? this->font_icons_->get_lv_font() : nullptr;

  if (this->form_ != FORM_SHOP) {
    this->render_form_();
    return;
  }
  lv_obj_set_hidden(this->details_, true);
  lv_obj_set_hidden(this->pin_panel_, true);
  lv_obj_set_style_bg_color(this->input_, lv_color_hex(card), 0);  // a note may have colored it
  lv_obj_set_style_text_color(this->input_, lv_color_hex(text), 0);
  int32_t scroll = lv_obj_get_scroll_y(this->add_grid_);
  this->add_rows_.clear();
  lv_obj_clean(this->add_chips_);
  lv_obj_clean(this->add_grid_);

  // Who are you? first: children press every button, so the list says who put what there.
  bool asking = this->asks_who_();
  lv_obj_set_flex_align(this->add_grid_, asking ? LV_FLEX_ALIGN_CENTER : LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START,
                        LV_FLEX_ALIGN_START);
  if (asking) {
    lv_obj_set_hidden(this->add_mode_, true);
    lv_obj_set_hidden(this->add_typing_, true);
    lv_obj_set_hidden(this->add_grid_, false);
    this->label_(this->add_chips_, this->label_text_("who"), large, text);
    for (size_t i = 0; i < this->members_.size(); i++)
      this->face_(this->add_grid_, i, KIND_ADD_WHO, this->add_rows_);
    lv_obj_scroll_to_y(this->add_grid_, 0, LV_ANIM_OFF);
    return;
  }
  if (const Member *adder = this->adder_()) {
    // who is adding; tapped, the faces come back
    lv_obj_t *chip = lv_obj_create(this->add_chips_);
    plain(chip);
    lv_obj_set_clickable(chip, true);
    lv_obj_set_scrollable(chip, false);
    lv_obj_set_size(chip, LV_SIZE_CONTENT, 52);
    lv_obj_set_style_pad_left(chip, 6, 0);
    lv_obj_set_style_pad_right(chip, 16, 0);
    lv_obj_set_style_pad_column(chip, 8, 0);
    lv_obj_set_style_radius(chip, 26, 0);
    lv_obj_set_style_border_width(chip, 3, 0);
    lv_obj_set_style_border_color(chip, lv_color_hex(adder->color), 0);
    lv_obj_set_style_bg_opa(chip, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(chip, lv_color_hex(card), 0);
    lv_obj_set_flex_flow(chip, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(chip, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    this->avatar_(chip, *adder, 40, body);
    this->label_(chip, adder->name, body, text);
    this->add_rows_.push_back(std::unique_ptr<Row>(new Row{this, KIND_ADD_WHO, ASK_AGAIN, chip}));
    lv_obj_add_event_cb(chip, on_click, LV_EVENT_CLICKED, this->add_rows_.back().get());
  }

  // which list: a choice only if there is more than one
  for (size_t i = 0; i < this->add_lists_.size(); i++) {
    const AddList &list = this->add_lists_[i];
    if (this->add_lists_.size() == 1) {
      this->label_(this->add_chips_, list.name, large, text);
      break;
    }
    bool chosen = list.id == this->add_list_id_;
    lv_obj_t *chip = lv_obj_create(this->add_chips_);
    plain(chip);
    lv_obj_set_clickable(chip, true);
    lv_obj_set_scrollable(chip, false);
    lv_obj_set_size(chip, LV_SIZE_CONTENT, 52);
    lv_obj_set_style_pad_hor(chip, 18, 0);
    lv_obj_set_style_radius(chip, 26, 0);
    lv_obj_set_style_border_width(chip, 2, 0);
    lv_obj_set_style_border_color(chip, lv_color_hex(chosen ? this->accent_ : this->line_color_()), 0);
    lv_obj_set_style_bg_opa(chip, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(chip, lv_color_hex(chosen ? this->accent_ : card), 0);
    lv_obj_t *label = this->label_(chip, list.name, body, chosen ? 0xffffff : text);
    lv_obj_center(label);
    this->add_rows_.push_back(std::unique_ptr<Row>(new Row{this, KIND_ADD_LIST, i, chip}));
    lv_obj_add_event_cb(chip, on_click, LV_EVENT_CLICKED, this->add_rows_.back().get());
  }

  // pictures or keyboard; without pictures there is only the keyboard
  if (this->quick_.empty())
    this->typing_ = true;
  lv_obj_set_hidden(this->add_mode_, this->quick_.empty());
  lv_label_set_text(lv_obj_get_child(this->add_mode_, 0),
                    this->typing_ ? this->symbol_(SYMBOL_PICTURES, "::") : this->symbol_(SYMBOL_KEYBOARD, "abc"));
  lv_obj_set_hidden(this->add_grid_, this->typing_);
  lv_obj_set_hidden(this->add_typing_, !this->typing_);
  lv_textarea_set_placeholder_text(this->input_, this->label_text_("type_it").c_str());

  // as many pictures in a row as fit, at least two
  lv_obj_update_layout(this->sheet_);
  int32_t width = lv_obj_get_content_width(this->add_grid_);
  int32_t columns = std::max<int32_t>(2, (width + 10) / 150);
  int32_t tile_width = (width - (columns - 1) * 10) / columns;
  for (size_t i = 0; i < this->quick_.size(); i++) {
    const Quick &quick = this->quick_[i];
    lv_obj_t *tile = lv_obj_create(this->add_grid_);
    plain(tile);
    lv_obj_set_clickable(tile, true);
    lv_obj_set_scrollable(tile, false);
    lv_obj_set_size(tile, tile_width, 116);
    lv_obj_set_style_bg_opa(tile, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(tile, lv_color_hex(card), 0);
    lv_obj_set_style_bg_color(tile, lv_color_hex(this->color_(0xe3e7ec, 0x2a2f35)), LV_STATE_PRESSED);
    lv_obj_set_style_radius(tile, 16, 0);
    lv_obj_set_style_border_width(tile, 1, 0);
    lv_obj_set_style_border_color(tile, lv_color_hex(this->line_color_()), 0);
    lv_obj_set_style_border_width(tile, 3, LV_STATE_CHECKED);
    lv_obj_set_style_border_color(tile, lv_color_hex(GREEN), LV_STATE_CHECKED);
    lv_obj_set_style_pad_all(tile, 8, 0);
    lv_obj_set_style_pad_row(tile, 4, 0);
    lv_obj_set_flex_flow(tile, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_flex_align(tile, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    if (has_glyph(icons, quick.icon.c_str())) {
      this->label_(tile, quick.icon, icons, this->picture_color_(quick.color));
    } else {
      // no picture in this display's font: the first letter instead
      size_t len = 1;
      while (len < quick.name.size() && (quick.name[len] & 0xc0) == 0x80)
        len++;
      lv_obj_t *letter = this->dot_(tile, 48, quick.color);
      lv_obj_center(this->label_(letter, quick.name.substr(0, len), body, 0xffffff));
    }
    lv_obj_t *name = this->label_(tile, quick.name, small, text);
    lv_obj_set_width(name, LV_PCT(100));
    lv_obj_set_style_text_align(name, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_long_mode(name, LV_LABEL_LONG_DOT);
    // a green check in the corner once it is on the list (the last child: tapped() shows it)
    lv_obj_t *badge = this->dot_(tile, 36, GREEN);
    lv_obj_add_flag(badge, LV_OBJ_FLAG_FLOATING);
    lv_obj_align(badge, LV_ALIGN_TOP_RIGHT, 2, -2);
    lv_obj_t *check = lv_line_create(badge);
    lv_line_set_points(check, CHECK_POINTS, 3);
    lv_obj_set_style_line_width(check, 4, 0);
    lv_obj_set_style_line_color(check, lv_color_hex(0xffffff), 0);
    lv_obj_set_style_line_rounded(check, true, 0);
    bool on = this->on_list_(quick);
    lv_obj_set_hidden(badge, !on);
    if (on)
      lv_obj_add_state(tile, LV_STATE_CHECKED);
    this->add_rows_.push_back(std::unique_ptr<Row>(new Row{this, KIND_QUICK, i, tile}));
    lv_obj_add_event_cb(tile, on_click, LV_EVENT_CLICKED, this->add_rows_.back().get());
  }
  lv_obj_update_layout(this->add_grid_);
  lv_obj_scroll_to_y(this->add_grid_, scroll, LV_ANIM_OFF);
}

// ------------------------------------------------------------------ notes, tasks and events

bool HubbubDisplay::can_(const char *what) const {
  if (std::find(this->can_add_what_.begin(), this->can_add_what_.end(), what) == this->can_add_what_.end())
    return false;
  if (strcmp(what, "note") == 0)
    return !this->on_add_note_.empty() && !this->note_colors_.empty();
  if (this->on_unlock_.empty())
    return false;
  if (strcmp(what, "task") == 0)
    return !this->on_add_task_.empty();
  if (strcmp(what, "meal") == 0)
    return !this->on_add_meal_.empty() && !this->week_.empty() && !this->week_[0].date.empty();
  return !this->on_add_event_.empty() && !this->week_.empty() && !this->week_[0].date.empty();
}

bool HubbubDisplay::kinds_() const {
  // when adding from a "+" for notes or events, and meals may be planned too
  return this->edit_id_.empty() && (this->form_ == this->form_origin_ || this->form_ == FORM_PLAN) &&
         (this->form_origin_ == FORM_NOTE || this->form_origin_ == FORM_EVENT) &&
         this->can_(this->form_origin_ == FORM_NOTE ? "note" : "event") && this->can_("meal");
}

void HubbubDisplay::kind_chips_() {
  this->choice_chip_(this->add_chips_,
                     this->label_text_(this->form_origin_ == FORM_NOTE ? "kind_note" : "kind_event"),
                     this->form_ == this->form_origin_, 0,
                     CHOICE_FORM * CHOICE_STRIDE + static_cast<size_t>(this->form_origin_));
  this->choice_chip_(this->add_chips_, this->label_text_("kind_meal"), this->form_ == FORM_PLAN, 0,
                     CHOICE_FORM * CHOICE_STRIDE + static_cast<size_t>(FORM_PLAN));
}

void HubbubDisplay::switch_form_(int form) {
  if (form == this->form_ || (form != FORM_PLAN && form != this->form_origin_))
    return;
  // what was typed so far stays
  std::string typed = lv_textarea_get_text(this->input_);
  int origin = this->form_origin_;
  this->open_form_(form);
  this->form_origin_ = origin;
  if (!typed.empty()) {
    lv_textarea_set_text(this->input_, typed.c_str());
    this->set_keyboard_(KB_LOWER);
  }
}

bool HubbubDisplay::unlocked_() const {
  return !this->unlocked_member_.empty() && millis() - this->unlocked_at_ < UNLOCKED_MS;
}

void HubbubDisplay::open_form_(int form) {
  this->form_ = form;
  // which "+" this came from; a switch to a meal (switch_form_) puts it back
  this->form_origin_ = form;
  this->form_title_.clear();
  this->edit_id_.clear();
  this->edit_due_.clear();
  this->edit_due_label_.clear();
  this->delete_armed_ = false;
  this->close_after_toast_ = false;
  this->form_members_.assign(this->members_.size(), false);
  this->form_day_ = form == FORM_EVENT || form == FORM_PLAN ? 0 : -1;
  this->form_hour_ = -1;
  this->form_minute_ = 0;
  this->form_slot_ = MEAL_DINNER;
  this->form_cook_.clear();
  this->pin_digits_.clear();
  this->pin_status_.clear();
  bool needs_pin = form == FORM_TASK || form == FORM_EVENT || form == FORM_DECIDE || form == FORM_PLAN;
  this->step_ = needs_pin && !this->unlocked_() ? STEP_PIN : STEP_TEXT;
  if (form == FORM_DECIDE) {
    this->form_title_ = this->label_text_("wishes");
    if (this->step_ != STEP_PIN)
      this->step_ = STEP_DETAILS;
    // the adult who opened it is the likely one to type a PIN
    for (size_t i = 0; i < this->pin_adults_.size(); i++) {
      if (this->pin_adults_[i].member == this->selected_)
        this->pin_adult_ = i;
    }
  }
  this->open_add_(true);
}

void HubbubDisplay::end_session_() {
  this->unlocked_member_.clear();
  this->session_key_ = crypto::HmacKey();
  this->session_tag_.clear();
  this->counter_ = this->answered_ = 0;
}

std::string HubbubDisplay::sign_(const char *action, std::initializer_list<const std::string *> fields) {
  // as pin.display_request: tag|number|action, then each field as |length:text
  this->counter_++;
  std::string number = std::to_string(this->counter_);
  std::string message = this->session_tag_ + "|" + number + "|" + action;
  for (const std::string *field : fields)
    message += "|" + std::to_string(field->size()) + ":" + *field;
  uint8_t mac[32];
  this->session_key_.mac(reinterpret_cast<const uint8_t *>(message.data()), message.size(), mac);
  return this->session_tag_ + ":" + number + ":" + crypto::to_hex(mac, 32);
}

void HubbubDisplay::close_sheet_() {
  if (!this->unlocked_member_.empty()) {
    // the next person at the display types their own PIN
    for (auto *trigger : this->on_lock_)
      trigger->trigger(this->session_tag_);
  }
  this->end_session_();
  this->pin_running_ = false;
  this->pin_job_.clear();
  this->pin_tag_.clear();
  this->pin_digits_.clear();
  this->form_title_.clear();
  this->edit_id_.clear();
  this->delete_armed_ = false;
  this->close_after_toast_ = false;
  this->open_add_(false);
}

void HubbubDisplay::choice_chip_(lv_obj_t *parent, const std::string &text, bool chosen, uint32_t color,
                                 size_t index) {
  uint32_t card = this->color_(0xffffff, 0x1c1f23);
  uint32_t ink = this->color_(0x1b1f23, 0xe8eaed);
  lv_obj_t *chip = lv_obj_create(parent);
  plain(chip);
  lv_obj_set_clickable(chip, true);
  lv_obj_set_scrollable(chip, false);
  lv_obj_set_size(chip, LV_SIZE_CONTENT, 46);
  lv_obj_set_style_pad_hor(chip, 14, 0);
  lv_obj_set_style_pad_column(chip, 8, 0);
  lv_obj_set_style_radius(chip, 23, 0);
  lv_obj_set_style_border_width(chip, 2, 0);
  lv_obj_set_style_border_color(chip, lv_color_hex(chosen ? this->accent_ : this->line_color_()), 0);
  lv_obj_set_style_bg_opa(chip, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(chip, lv_color_hex(chosen ? this->accent_ : card), 0);
  lv_obj_set_flex_flow(chip, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(chip, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  if (color != 0) {
    lv_obj_t *dot = this->dot_(chip, 18, color);
    if (chosen) {
      // on a chip of the same color it would vanish
      lv_obj_set_style_border_width(dot, 2, 0);
      lv_obj_set_style_border_color(dot, lv_color_hex(0xffffff), 0);
    }
  }
  this->label_(chip, text, this->font_body_->get_lv_font(), chosen ? 0xffffff : ink);
  this->add_rows_.push_back(std::unique_ptr<Row>(new Row{this, KIND_CHOICE, index, chip}));
  lv_obj_add_event_cb(chip, on_click, LV_EVENT_CLICKED, this->add_rows_.back().get());
}

void HubbubDisplay::render_form_() {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  const lv_font_t *large = this->font_large_->get_lv_font();
  this->add_rows_.clear();
  lv_obj_clean(this->add_chips_);
  lv_obj_set_hidden(this->add_grid_, true);
  lv_obj_set_hidden(this->add_mode_, true);
  lv_obj_set_hidden(this->add_typing_, this->step_ != STEP_TEXT);
  lv_obj_set_hidden(this->details_, this->step_ != STEP_DETAILS);
  lv_obj_set_hidden(this->pin_panel_, this->step_ != STEP_PIN);
  const char *heading = !this->edit_id_.empty()   ? "change"
                        : this->form_ == FORM_NOTE ? "note"
                        : this->form_ == FORM_TASK ? "task"
                        : this->form_ == FORM_PLAN ? "meal"
                                                   : "event";
  // the trash, when changing something: red once tapped, and a second tap deletes
  auto trash = [&]() {
    if (this->edit_id_.empty())
      return;
    lv_obj_t *button = lv_obj_create(this->add_chips_);
    plain(button);
    lv_obj_set_clickable(button, true);
    lv_obj_set_scrollable(button, false);
    lv_obj_set_size(button, LV_SIZE_CONTENT, 56);
    lv_obj_set_style_pad_hor(button, 18, 0);
    lv_obj_set_style_radius(button, 28, 0);
    lv_obj_set_style_border_width(button, 2, 0);
    lv_obj_set_style_border_color(button, lv_color_hex(RED), 0);
    lv_obj_set_style_bg_opa(button, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(button, lv_color_hex(this->delete_armed_ ? RED : this->color_(0xffffff, 0x1c1f23)), 0);
    lv_obj_set_style_opa(button, LV_OPA_70, LV_STATE_PRESSED);
    lv_obj_center(this->label_(button, this->label_text_(this->delete_armed_ ? "really_delete" : "delete"),
                               this->font_body_->get_lv_font(), this->delete_armed_ ? 0xffffff : RED));
    this->add_rows_.push_back(std::unique_ptr<Row>(new Row{this, KIND_DELETE, 0, button}));
    lv_obj_add_event_cb(button, on_click, LV_EVENT_CLICKED, this->add_rows_.back().get());
  };

  if (this->step_ == STEP_PIN) {
    if (this->kinds_() && this->form_origin_ == FORM_NOTE) {
      // a note needs no PIN: the way back to it, apart from whose PIN this is
      this->kind_chips_();
      lv_obj_t *gap = lv_obj_create(this->add_chips_);
      plain(gap);
      lv_obj_set_size(gap, 16, 46);
    }
    this->render_pin_();
    return;
  }
  if (this->step_ == STEP_DETAILS) {
    lv_obj_t *title = this->label_(this->add_chips_, this->form_title_, large, text);
    lv_obj_set_flex_grow(title, 1);
    lv_label_set_long_mode(title, LV_LABEL_LONG_DOT);
    if (this->form_ == FORM_DECIDE) {
      this->render_details_();
      return;
    }
    trash();
    // the green check mark that puts it in, where it stays in sight
    lv_obj_t *send = lv_obj_create(this->add_chips_);
    plain(send);
    lv_obj_set_clickable(send, true);
    lv_obj_set_scrollable(send, false);
    lv_obj_set_size(send, LV_SIZE_CONTENT, 56);
    lv_obj_set_style_pad_hor(send, 22, 0);
    lv_obj_set_style_radius(send, 28, 0);
    lv_obj_set_style_bg_opa(send, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(send, lv_color_hex(GREEN), 0);
    lv_obj_set_style_opa(send, LV_OPA_70, LV_STATE_PRESSED);
    lv_obj_center(this->label_(send,
                               std::string(this->kb_ok_) + " " +
                                   this->label_text_(this->edit_id_.empty() ? "add" : "save"),
                               large, 0xffffff));
    this->add_rows_.push_back(std::unique_ptr<Row>(new Row{this, KIND_SEND, 0, send}));
    lv_obj_add_event_cb(send, on_click, LV_EVENT_CLICKED, this->add_rows_.back().get());
    this->render_details_();
    return;
  }
  if (this->kinds_())
    this->kind_chips_();
  else
    this->label_(this->add_chips_, this->label_text_(heading), large, text);
  lv_textarea_set_placeholder_text(this->input_, "");
  if (this->form_ == FORM_NOTE) {
    // the paper: one of the app's colors
    for (size_t i = 0; i < this->note_colors_.size(); i++) {
      bool chosen = i == this->note_color_;
      lv_obj_t *paper = this->dot_(this->add_chips_, 44, parse_color(this->note_colors_[i].c_str(), NOTE_YELLOW));
      lv_obj_set_clickable(paper, true);
      lv_obj_set_style_border_width(paper, chosen ? 4 : 1, 0);
      lv_obj_set_style_border_color(paper, lv_color_hex(chosen ? this->accent_ : this->line_color_()), 0);
      this->add_rows_.push_back(
          std::unique_ptr<Row>(new Row{this, KIND_CHOICE, CHOICE_COLOR * CHOICE_STRIDE + i, paper}));
      lv_obj_add_event_cb(paper, on_click, LV_EVENT_CLICKED, this->add_rows_.back().get());
    }
    if (!this->note_colors_.empty()) {
      lv_obj_set_style_bg_color(this->input_,
                                lv_color_hex(parse_color(this->note_colors_[this->note_color_].c_str(), NOTE_YELLOW)), 0);
      lv_obj_set_style_text_color(this->input_, lv_color_hex(0x2b2b2b), 0);
    }
  } else {
    lv_obj_set_style_bg_color(this->input_, lv_color_hex(this->color_(0xffffff, 0x1c1f23)), 0);
    lv_obj_set_style_text_color(this->input_, lv_color_hex(text), 0);
  }
  trash();
}

void HubbubDisplay::render_details_() {
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *body = this->font_body_->get_lv_font();
  lv_obj_clean(this->details_);
  auto section = [&](const char *key) {
    this->label_(this->details_, this->label_text_(key), body, muted);
    lv_obj_t *row = lv_obj_create(this->details_);
    plain(row);
    lv_obj_set_scrollable(row, false);
    lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW_WRAP);
    lv_obj_set_style_pad_row(row, 8, 0);
    lv_obj_set_style_pad_column(row, 8, 0);
    lv_obj_set_style_pad_bottom(row, 6, 0);
    return row;
  };

  if (this->form_ == FORM_MEAL) {
    this->label_(this->details_, this->label_text_("ingredients", this->form_count_), body, muted);
    if (this->add_lists_.size() > 1) {
      lv_obj_t *lists = section("shopping");
      for (size_t i = 0; i < this->add_lists_.size() && i < CHOICE_STRIDE; i++)
        this->choice_chip_(lists, this->add_lists_[i].name, this->add_lists_[i].id == this->add_list_id_, 0,
                           CHOICE_LIST * CHOICE_STRIDE + i);
    }
    return;
  }
  if (this->form_ == FORM_DECIDE) {
    const lv_font_t *icons = this->font_icons_ != nullptr ? this->font_icons_->get_lv_font() : nullptr;
    uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
    bool any = false;
    for (size_t i = 0; i < this->wishes_.size() && i < CHOICE_STRIDE; i++) {
      const Wish &wish = this->wishes_[i];
      if (this->decided_.count(wish.id))
        continue;
      any = true;
      lv_obj_t *row = lv_obj_create(this->details_);
      plain(row);
      lv_obj_set_scrollable(row, false);
      lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
      lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
      lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
      lv_obj_set_style_pad_column(row, 10, 0);
      lv_obj_set_style_pad_bottom(row, 6, 0);
      bool known = wish.member >= 0 && static_cast<size_t>(wish.member) < this->members_.size();
      this->dot_(row, 18, known ? this->members_[wish.member].color : muted);
      if (icons != nullptr && !wish.icon.empty() && has_glyph(icons, wish.icon.c_str()))
        this->label_(row, wish.icon, icons, this->picture_color_(wish.color));
      std::string what = (known ? this->members_[wish.member].name + ": " : "") + wish.title + " (" +
                         std::to_string(wish.cost) + " " + this->label_text_("points") + ")";
      lv_obj_t *label = this->label_(row, what, body, text);
      lv_obj_set_flex_grow(label, 1);
      lv_label_set_long_mode(label, LV_LABEL_LONG_DOT);
      this->choice_chip_(row, this->label_text_("yes"), false, GREEN, CHOICE_YES * CHOICE_STRIDE + i);
      this->choice_chip_(row, this->label_text_("no"), false, RED, CHOICE_NO * CHOICE_STRIDE + i);
    }
    if (!any)
      this->label_(this->details_, this->label_text_("all_done"), body, GREEN);
    return;
  }
  if (this->form_ == FORM_PLAN) {
    // the day, which meal of it, and who cooks (one or nobody)
    lv_obj_t *days = section("when");
    for (size_t i = 0; i < this->week_.size(); i++) {
      if (!this->week_[i].date.empty())
        this->choice_chip_(days, this->week_[i].label, this->form_day_ == static_cast<int>(i), 0,
                           CHOICE_DAY * CHOICE_STRIDE + i + 1);
    }
    lv_obj_t *slots = section("which_meal");
    for (size_t k = 0; k < MEAL_SLOT_COUNT; k++)
      this->choice_chip_(slots, this->label_text_(MEAL_SLOTS[k]), this->form_slot_ == k, 0,
                         CHOICE_SLOT * CHOICE_STRIDE + k);
    lv_obj_t *cooks = section("cook");
    this->choice_chip_(cooks, this->label_text_("nobody"), this->form_cook_.empty(), 0, CHOICE_COOK * CHOICE_STRIDE);
    for (size_t i = 0; i < this->members_.size() && i + 1 < CHOICE_STRIDE; i++)
      this->choice_chip_(cooks, this->members_[i].name, this->form_cook_ == this->members_[i].id,
                         this->members_[i].color, CHOICE_COOK * CHOICE_STRIDE + i + 1);
    return;
  }
  lv_obj_t *days = section("when");
  if (this->form_ == FORM_TASK)
    this->choice_chip_(days, this->label_text_("no_date"), this->form_day_ == -1, 0, CHOICE_DAY * CHOICE_STRIDE);
  if (this->form_ == FORM_TASK && !this->edit_due_label_.empty())
    this->choice_chip_(days, this->edit_due_label_, this->form_day_ == KEEP_DAY, 0,
                       CHOICE_DAY * CHOICE_STRIDE + KEEP_DAY_CHOICE);
  for (size_t i = 0; i < this->week_.size(); i++) {
    if (!this->week_[i].date.empty())
      this->choice_chip_(days, this->week_[i].label, this->form_day_ == static_cast<int>(i), 0,
                         CHOICE_DAY * CHOICE_STRIDE + i + 1);
  }
  // who before the time: the minutes appear below, and nothing moves out of sight
  lv_obj_t *who = section("who_for");
  bool anyone = std::none_of(this->form_members_.begin(), this->form_members_.end(), [](bool b) { return b; });
  this->choice_chip_(who, this->label_text_("everyone"), anyone, 0, CHOICE_EVERYONE * CHOICE_STRIDE);
  for (size_t i = 0; i < this->members_.size() && i < CHOICE_STRIDE; i++)
    this->choice_chip_(who, this->members_[i].name, i < this->form_members_.size() && this->form_members_[i],
                       this->members_[i].color, CHOICE_MEMBER * CHOICE_STRIDE + i);
  if (this->form_ == FORM_EVENT) {
    lv_obj_t *hours = section("time");
    this->choice_chip_(hours, this->label_text_("all_day"), this->form_hour_ < 0, 0, CHOICE_HOUR * CHOICE_STRIDE);
    for (int hour = FIRST_HOUR; hour <= LAST_HOUR; hour++) {
      char name[8];
      if (this->h12_) {
        snprintf(name, sizeof(name), "%d%s", (hour + 11) % 12 + 1, hour < 12 ? "am" : "pm");
      } else {
        snprintf(name, sizeof(name), "%d", hour);
      }
      this->choice_chip_(hours, name, this->form_hour_ == hour, 0,
                         CHOICE_HOUR * CHOICE_STRIDE + static_cast<size_t>(hour - FIRST_HOUR + 1));
    }
    if (this->form_hour_ >= 0) {
      // the minutes right after the hours, a little apart: on a wide screen they fit in the same row
      lv_obj_t *minutes = hours;
      lv_obj_t *gap = lv_obj_create(hours);
      plain(gap);
      lv_obj_set_size(gap, 8, 46);
      for (int quarter = 0; quarter < 4; quarter++) {
        char name[8];
        snprintf(name, sizeof(name), ":%02d", quarter * 15);
        this->choice_chip_(minutes, name, this->form_minute_ == quarter * 15, 0,
                           CHOICE_MINUTE * CHOICE_STRIDE + static_cast<size_t>(quarter));
      }
    }
  }

}

void HubbubDisplay::render_pin_() {
  // who is typing: the adults with a PIN
  for (size_t i = 0; i < this->pin_adults_.size(); i++) {
    const Member &adult = this->members_[this->pin_adults_[i].member];
    this->choice_chip_(this->add_chips_, adult.name, i == this->pin_adult_, adult.color,
                       CHOICE_ADULT * CHOICE_STRIDE + i);
  }
  lv_obj_set_hidden(this->pin_keys_, this->pin_adults_.empty());
  this->show_pin_();
}

void HubbubDisplay::show_pin_() {
  std::string head = this->pin_status_;
  uint32_t color = this->pin_status_.empty() ? this->color_(0x1b1f23, 0xe8eaed) : this->pin_status_color_;
  if (this->pin_adults_.empty()) {
    head = this->label_text_("no_pin");
    color = this->color_(0x6b7280, 0x9aa0a6);
  } else if (head.empty()) {
    head = this->label_text_("pin_for");
  }
  lv_label_set_text(this->pin_head_, head.c_str());
  lv_obj_set_style_text_color(this->pin_head_, lv_color_hex(color), 0);
  // a dot per digit, and empty rings up to the four a PIN has at least
  lv_obj_clean(this->pin_dots_);
  size_t typed = this->pin_digits_.size();
  if (this->pin_adults_.empty() || this->pin_running_ || !this->pin_tag_.empty())
    return;
  for (size_t i = 0; i < std::max<size_t>(4, typed); i++) {
    lv_obj_t *dot = this->dot_(this->pin_dots_, 22, i < typed ? this->accent_ : this->color_(0xffffff, 0x1c1f23));
    lv_obj_set_style_border_width(dot, 2, 0);
    lv_obj_set_style_border_color(dot, lv_color_hex(i < typed ? this->accent_ : this->line_color_()), 0);
  }
}

void HubbubDisplay::pin_key(const char *text) {
  if (text == nullptr || this->pin_running_ || !this->pin_tag_.empty() || this->pin_adults_.empty())
    return;
  if (text == this->kb_back_) {
    if (!this->pin_digits_.empty())
      this->pin_digits_.pop_back();
  } else if (text == this->kb_ok_) {
    if (this->pin_digits_.size() >= 4) {
      this->start_pin_();
      return;
    }
  } else if (text[0] >= '0' && text[0] <= '9' && text[1] == '\0' && this->pin_digits_.size() < 8) {
    this->pin_digits_ += text[0];
    this->pin_status_.clear();
  }
  this->show_pin_();
}

void HubbubDisplay::start_pin_() {
  if (this->pin_adult_ >= this->pin_adults_.size())
    return;
  const PinAdult &adult = this->pin_adults_[this->pin_adult_];
  this->pin_member_ = this->members_[adult.member].id;
  // The PIN goes into the key at once and is forgotten; what is left is the slow part.
  this->pin_job_.start(this->pin_digits_, reinterpret_cast<const uint8_t *>(adult.salt.data()), adult.salt.size(),
                       adult.rounds);
  std::fill(this->pin_digits_.begin(), this->pin_digits_.end(), '0');
  this->pin_digits_.clear();
  this->pin_running_ = true;
  this->pin_retries_ = 0;
  this->pin_started_ = millis();
  this->pin_status_ = this->label_text_("checking");
  this->pin_status_color_ = this->color_(0x6b7280, 0x9aa0a6);
  this->show_pin_();
}

void HubbubDisplay::pin_loop_() {
  uint32_t now = millis();
  if (this->pin_running_) {
    while (!this->pin_job_.step(64)) {
      if (millis() - now >= PIN_SLICE_MS)
        return;
    }
    this->pin_running_ = false;
    ESP_LOGD(TAG, "PIN key derived in %u ms", (unsigned) (millis() - this->pin_started_));
    // The key stays for the session (if Hubbub says yes): it signs what is added.
    this->end_session_();
    this->session_key_.set(this->pin_job_.result(), 32);
    this->pin_job_.clear();
    char tag[17];
    snprintf(tag, sizeof(tag), "%08x%08x", (unsigned) random_uint32(), (unsigned) random_uint32());
    this->pin_tag_ = tag;
    std::string message = this->pin_nonce_ + "|" + this->pin_member_ + "|" + this->pin_tag_;
    uint8_t mac[32];
    this->session_key_.mac(reinterpret_cast<const uint8_t *>(message.data()), message.size(), mac);
    this->pin_sent_at_ = millis();
    for (auto *trigger : this->on_unlock_)
      trigger->trigger(this->pin_member_, crypto::to_hex(mac, 32), this->pin_tag_, this->pin_nonce_);
    return;
  }
  if (!this->pin_tag_.empty() && now - this->pin_sent_at_ > PENDING_MS) {
    this->pin_tag_.clear();
    this->end_session_();
    this->pin_status_ = this->label_text_("no_answer");
    this->pin_status_color_ = RED;
    if (this->add_open_ && this->step_ == STEP_PIN)
      this->show_pin_();
  }
  if (!this->unlocked_member_.empty() && now - this->unlocked_at_ >= UNLOCKED_MS)
    this->end_session_();
}

void HubbubDisplay::pin_result_(const std::string &result) {
  if (result == "again" && this->pin_retries_ < 3 && !this->pin_nonce_.empty()) {
    // another display took the number first: sign the new one (the key is still here)
    this->pin_retries_++;
    char tag[17];
    snprintf(tag, sizeof(tag), "%08x%08x", (unsigned) random_uint32(), (unsigned) random_uint32());
    this->pin_tag_ = tag;
    std::string message = this->pin_nonce_ + "|" + this->pin_member_ + "|" + this->pin_tag_;
    uint8_t mac[32];
    this->session_key_.mac(reinterpret_cast<const uint8_t *>(message.data()), message.size(), mac);
    this->pin_sent_at_ = millis();
    for (auto *trigger : this->on_unlock_)
      trigger->trigger(this->pin_member_, crypto::to_hex(mac, 32), this->pin_tag_, this->pin_nonce_);
    return;
  }
  this->pin_retries_ = 0;
  if (result != "ok")
    this->end_session_();
  std::string tag;
  tag.swap(this->pin_tag_);
  if (result == "ok") {
    this->pin_status_.clear();
    this->session_tag_ = tag;
    this->unlocked_member_ = this->pin_member_;
    this->unlocked_at_ = millis();
    this->step_ = this->form_title_.empty() ? STEP_TEXT : STEP_DETAILS;
    this->dirty_ |= DIRTY_ADD;
    return;
  }
  this->pin_status_ = this->label_text_(result.rfind("wait:", 0) == 0 ? "locked" : "wrong_pin");
  this->pin_status_color_ = RED;
  if (this->add_open_ && this->step_ == STEP_PIN)
    this->show_pin_();
}

void HubbubDisplay::send_form_() {
  if (this->close_after_toast_)
    return;  // sent already
  if (this->form_ == FORM_MEAL) {
    if (this->form_meal_id_.empty() || this->add_list_id_.empty())
      return;
    ESP_LOGI(TAG, "Ingredients: %s", this->form_title_.c_str());
    for (auto *trigger : this->on_add_ingredients_)
      trigger->trigger(this->form_meal_id_, this->add_list_id_);
    this->toast_(this->label_text_("listed"));
    this->close_after_toast_ = true;
    return;
  }
  if (this->form_ == FORM_DECIDE)
    return;
  if (!this->unlocked_()) {
    // the two minutes are over: the PIN again, then straight back here
    this->step_ = STEP_PIN;
    this->pin_status_.clear();
    this->dirty_ |= DIRTY_ADD;
    return;
  }
  if (this->form_ == FORM_PLAN) {
    if (this->form_day_ < 0 || static_cast<size_t>(this->form_day_) >= this->week_.size() ||
        this->week_[this->form_day_].date.empty())
      return;
    std::string day = this->week_[this->form_day_].date;
    std::string slot = MEAL_SLOTS[this->form_slot_ < MEAL_SLOT_COUNT ? this->form_slot_ : MEAL_DINNER];
    std::string cook = this->form_cook_;
    if (!this->edit_id_.empty()) {
      ESP_LOGI(TAG, "Meal changed: %s, %s on %s", this->form_title_.c_str(), slot.c_str(), day.c_str());
      std::string auth = this->sign_("edit_meal", {&this->edit_id_, &this->form_title_, &day, &slot, &cook});
      for (auto *trigger : this->on_edit_meal_)
        trigger->trigger(this->edit_id_, this->form_title_, day, slot, cook, auth);
      this->unlocked_at_ = millis();
      this->toast_(this->label_text_("saved"));
      this->close_after_toast_ = true;
      return;
    }
    ESP_LOGI(TAG, "Meal: %s, %s on %s", this->form_title_.c_str(), slot.c_str(), day.c_str());
    std::string auth = this->sign_("add_meal", {&this->form_title_, &day, &slot, &cook});
    for (auto *trigger : this->on_add_meal_)
      trigger->trigger(this->form_title_, day, slot, cook, auth);
    this->unlocked_at_ = millis();
    // ready for the next one, still switchable if the "+" was for notes or events
    int origin = this->form_origin_;
    this->open_form_(FORM_PLAN);
    this->form_origin_ = origin;
    this->toast_(this->label_text_("added"));
    return;
  }
  std::string members;
  for (size_t i = 0; i < this->form_members_.size() && i < this->members_.size(); i++) {
    if (!this->form_members_[i])
      continue;
    if (!members.empty())
      members += ",";
    members += this->members_[i].id;
  }
  bool has_day = this->form_day_ >= 0 && static_cast<size_t>(this->form_day_) < this->week_.size();
  std::string day = has_day ? this->week_[this->form_day_].date : "";
  char clock[6] = "";
  if (this->form_hour_ >= 0)
    snprintf(clock, sizeof(clock), "%02d:%02d", this->form_hour_, this->form_minute_);
  std::string at = clock;
  if (!this->edit_id_.empty()) {
    if (this->form_ == FORM_TASK) {
      std::string due = this->form_day_ == KEEP_DAY ? this->edit_due_ : day;
      ESP_LOGI(TAG, "Task changed: %s", this->form_title_.c_str());
      std::string auth = this->sign_("edit_task", {&this->edit_id_, &this->form_title_, &members, &due});
      for (auto *trigger : this->on_edit_task_)
        trigger->trigger(this->edit_id_, this->form_title_, members, due, auth);
    } else {
      if (day.empty())
        return;
      ESP_LOGI(TAG, "Event changed: %s on %s %s", this->form_title_.c_str(), day.c_str(), at.c_str());
      std::string auth = this->sign_("edit_event", {&this->edit_id_, &this->form_title_, &day, &at, &members});
      for (auto *trigger : this->on_edit_event_)
        trigger->trigger(this->edit_id_, this->form_title_, day, at, members, auth);
    }
    this->unlocked_at_ = millis();
    this->toast_(this->label_text_("saved"));
    this->close_after_toast_ = true;
    return;
  }
  if (this->form_ == FORM_TASK) {
    ESP_LOGI(TAG, "Task: %s", this->form_title_.c_str());
    std::string auth = this->sign_("add_task", {&this->form_title_, &members, &day});
    for (auto *trigger : this->on_add_task_)
      trigger->trigger(this->form_title_, members, day, auth);
  } else {
    if (day.empty())
      return;
    ESP_LOGI(TAG, "Event: %s on %s %s", this->form_title_.c_str(), day.c_str(), at.c_str());
    std::string auth = this->sign_("add_event", {&this->form_title_, &day, &at, &members});
    for (auto *trigger : this->on_add_event_)
      trigger->trigger(this->form_title_, day, at, members, auth);
  }
  this->unlocked_at_ = millis();
  // ready for the next one
  int form = this->form_;
  this->open_form_(form);
  this->toast_(this->label_text_("added"));
}

}  // namespace esphome::hubbub_display

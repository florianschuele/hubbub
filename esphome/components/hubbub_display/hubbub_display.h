#pragma once

#include <cmath>
#include <initializer_list>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <vector>

#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/components/font/font.h"
#include "esphome/components/lvgl/lvgl_esphome.h"
#include "esphome/components/text_sensor/text_sensor.h"
#include "hubbub_crypto.h"
#ifdef USE_TIME
#include "esphome/components/time/real_time_clock.h"
#endif

namespace esphome::hubbub_display {

struct Member {
  std::string id, name;
  uint32_t color{0};
  bool adult{false};
  int points{0}, open{0};
  int reserved{0};  // points promised to wishes that wait for an adult
};

struct Event {
  std::string time, title;
  uint32_t color{0};
  bool has_color{false};
  std::string id, at;    // only for an event this display may change; at: "HH:MM", or "" all day
  std::vector<int> who;  // member indexes
  int from{-1}, to{-1};  // minutes after midnight on the day; -1: all day
};

struct Meal {
  std::string id, slot, title;
  int cook{-1};        // member index
  int ingredients{0};  // how many; one tap puts them on a list
};

/// One day of the week ahead.
struct Day {
  std::string label, date;
  std::vector<Event> events;
  int more{0};
  std::vector<std::string> birthdays;
  std::vector<Meal> meals;
};

struct Note {
  std::string text;
  uint32_t color{0};
  std::string id;
};

/// A light, a switch or a thermostat on the lights or heating tab, as Hubbub sends it
/// (sensor.hubbub_home). Thermostats of one room may be one row; Hubbub sets them all.
struct HomeThing {
  std::string id;  // the row's entity; Hubbub knows which ones it stands for
  std::string name, section;
  bool climate{false};
  bool light{false};
  bool heating{false};  // on the heating tab: thermostats, and switches picked for it
  bool reachable{false};
  bool on{false};       // lights and switches
  bool warming{false};  // thermostats: heating now
  float current{NAN}, target{NAN}, min{NAN}, max{NAN}, step{NAN};
  int switched{-1};  // tapped to off (0) or on (1): shown so until Home Assistant agrees
  uint32_t switched_at{0};
  float wanted{NAN};  // a temperature tapped in, sent a moment after the last tap
  uint32_t wanted_at{0};
  bool wanted_sent{true};
};

struct Reward {
  std::string id, title, icon;
  uint32_t color{0};
  int cost{0};
};

/// A member asked for a reward; an adult decides.
struct Wish {
  std::string id, reward, title, icon;
  uint32_t color{0};
  int member{-1};
  int cost{0};
};

struct Task {
  std::string id, title, due;
  int points{0};
  bool approval{false}, overdue{false};
  bool ghost{false};  // already gone in Home Assistant, still shown as done for a moment
  std::vector<int> open_for;
  std::string icon;  // an emoji, if Hubbub has a picture for this chore
  uint32_t icon_color{0};
  bool editable{false};        // does not repeat: an adult may change it here
  std::vector<int> assignees;  // member indexes; none: open to everyone
  std::string due_label;       // the due day in words
};

struct Item {
  std::string id, name, quantity;
  bool ghost{false};
  std::string icon;  // an emoji, if Hubbub has a picture for this name
  std::string by;    // the ID of the member who put it on the list, if anyone said
  int aisle{-1};     // where it is in the shop: an index into aisles_ (Hubbub 1.8 and later)
};

struct ShoppingList {
  std::string name;
  std::vector<Item> items;
  std::string id;
};

/// Something to put on a shopping list with one tap: a picture and its name.
struct Quick {
  std::string icon, name;
  uint32_t color{0};
};

/// A shopping list the display may add to.
struct AddList {
  std::string id, name;
};

/// An adult whose PIN can be typed here: how Hubbub hashed it (not the hash).
struct PinAdult {
  int member{-1};
  std::string salt;  // bytes
  uint32_t rounds{0};
};

class HubbubDisplay;

/// What a tapped row stands for; lives until the next render.
struct Row {
  HubbubDisplay *parent;
  int kind;  // KIND_*
  size_t index;
  lv_obj_t *obj;
};

class HubbubDisplay : public Component {
 public:
  void set_lvgl(lvgl::LvglComponent *lvgl) { this->lvgl_ = lvgl; }
  void set_source(text_sensor::TextSensor *source) { this->source_ = source; }
#ifdef USE_TIME
  void set_time(time::RealTimeClock *time) { this->time_ = time; }
#endif
  void set_fonts(font::Font *small, font::Font *body, font::Font *large) {
    this->font_small_ = small;
    this->font_body_ = body;
    this->font_large_ = large;
  }
  void set_font_icons(font::Font *icons) { this->font_icons_ = icons; }
  void set_dark(bool dark) { this->dark_ = dark; }
  void set_accent(uint32_t accent) { this->accent_ = accent; }
  void set_reset_after(uint32_t ms) { this->reset_after_ = ms; }

  void add_on_complete(Trigger<std::string, std::string, std::string> *trigger) { this->on_complete_.push_back(trigger); }
  void add_on_check(Trigger<std::string> *trigger) { this->on_check_.push_back(trigger); }
  void add_on_add_item(Trigger<std::string, std::string, std::string> *trigger) {
    this->on_add_item_.push_back(trigger);
  }
  void add_on_add_note(Trigger<std::string, std::string> *trigger) { this->on_add_note_.push_back(trigger); }
  void add_on_add_task(Trigger<std::string, std::string, std::string, std::string> *trigger) {
    this->on_add_task_.push_back(trigger);
  }
  void add_on_add_event(Trigger<std::string, std::string, std::string, std::string, std::string> *trigger) {
    this->on_add_event_.push_back(trigger);
  }
  void add_on_unlock(Trigger<std::string, std::string, std::string, std::string> *trigger) {
    this->on_unlock_.push_back(trigger);
  }
  void add_on_lock(Trigger<std::string> *trigger) { this->on_lock_.push_back(trigger); }
  void add_on_add_ingredients(Trigger<std::string, std::string> *trigger) {
    this->on_add_ingredients_.push_back(trigger);
  }
  void add_on_wish(Trigger<std::string, std::string> *trigger) { this->on_wish_.push_back(trigger); }
  void add_on_decide(Trigger<std::string, std::string, std::string> *trigger) { this->on_decide_.push_back(trigger); }
  void add_on_edit_item(Trigger<std::string, std::string> *trigger) { this->on_edit_item_.push_back(trigger); }
  void add_on_edit_note(Trigger<std::string, std::string, std::string> *trigger) {
    this->on_edit_note_.push_back(trigger);
  }
  void add_on_edit_task(Trigger<std::string, std::string, std::string, std::string, std::string> *trigger) {
    this->on_edit_task_.push_back(trigger);
  }
  void add_on_edit_event(
      Trigger<std::string, std::string, std::string, std::string, std::string, std::string> *trigger) {
    this->on_edit_event_.push_back(trigger);
  }
  void add_on_add_meal(Trigger<std::string, std::string, std::string, std::string, std::string> *trigger) {
    this->on_add_meal_.push_back(trigger);
  }
  void add_on_edit_meal(
      Trigger<std::string, std::string, std::string, std::string, std::string, std::string> *trigger) {
    this->on_edit_meal_.push_back(trigger);
  }

  void setup() override;
  void loop() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::PROCESSOR - 10; }

  /// Show a member's tasks (-1: nobody chosen yet).
  void select_member(int index);
  /// Called from LVGL when a row is tapped.
  void tapped(Row *row);
  void held(Row *row);
  /// Lights and heating as Hubbub sends them (sensor.hubbub_home, attribute display).
  void set_home_source(text_sensor::TextSensor *source) { this->home_source_ = source; }
  void add_on_home_switch(Trigger<std::string, std::string> *trigger) { this->on_home_switch_.push_back(trigger); }
  void add_on_home_temperature(Trigger<std::string, std::string> *trigger) {
    this->on_home_temperature_.push_back(trigger);
  }
  /// Called from LVGL when a key of the on-screen keyboard is pressed.
  void key(const char *text);
  /// Called from LVGL when a key of the PIN pad is pressed.
  void pin_key(const char *text);

  bool has_data() const { return this->has_data_; }
  size_t task_count() const { return this->tasks_.size(); }

 protected:
  void parse_(const std::string &json);
  void parse_home_(const std::string &json);
  /// Which tab buttons show (the week, lights, heating), and how the tabs are labelled.
  void layout_tabs_();
  bool tab_hidden_(int tab) const;
  void build_();
  void render_next_();
  void render_header_();
  void render_today_();
  void render_week_();
  // the calendar tab as a list, or the day or the week on a time grid
  void render_views_();
  void render_day_grid_();
  void render_week_grid_();
  const std::vector<Event> &events_on_(size_t day) const;
  lv_obj_t *time_grid_(int from, int to);
  lv_obj_t *grid_block_(const Event &event, int32_t x, int32_t width, uint32_t color,
                        const std::vector<uint32_t> &more, bool with_time);
  lv_obj_t *all_day_chip_(lv_obj_t *parent, const std::string &text, uint32_t color, bool birthday, bool narrow,
                          const char *symbol = nullptr);
  void grid_scroll_to_(int first, bool today);
  void place_now_line_();
  int now_hour_() const;
  lv_obj_t *avatar_(lv_obj_t *parent, const Member &member, int size, const lv_font_t *font);
  lv_obj_t *event_row_(lv_obj_t *parent, uint32_t color, const std::string &when, const std::string &title);
  void meal_row_(lv_obj_t *parent, const Meal &meal, int tab, size_t index);
  void render_rewards_();
  void open_meal_(const Meal &meal);
  void decide_(size_t wish, bool yes);
  bool can_edit_(const char *what) const;
  void render_home_(bool heating);
  int active_tab_() const;
  void home_tapped_(size_t thing, int what);
  void home_loop_();
  bool home_on_(const HomeThing &thing) const;
  float home_target_(const HomeThing &thing) const;
  std::string label_or_(const char *key, const char *fallback) const;
  std::string degrees_(float value) const;
  void holdable_(lv_obj_t *obj, int tab, int kind, size_t index);
  void edit_text_(int form, const std::string &id, const std::string &text);
  void delete_();
  std::string tab_text_(const char *symbol, const char *key) const;
  void render_tasks_();
  void render_shopping_();
  void update_header_();
  void expire_taps_();
  // adding to a shopping list: pictures to tap, or a keyboard
  void build_add_();
  void render_add_();
  void open_add_(bool open);
  void set_keyboard_(int mode);
  void submit_();
  void toast_(const std::string &text, uint32_t color = 0x44af69);
  bool can_add_() const { return !this->add_lists_.empty() && !this->on_add_item_.empty(); }
  // who is adding to a shopping list: the member chosen at the display, or nobody yet
  const Member *adder_() const;
  // a face is still to be tapped before something goes on a list
  bool asks_who_() const { return this->adder_() == nullptr && !this->members_.empty(); }
  void add_item_(const std::string &name);
  // notes, tasks and events: the same sheet, with a PIN first for tasks and events
  bool can_(const char *what) const;
  void open_form_(int form);
  void close_sheet_();
  void render_form_();
  // a "+" for notes or events may plan a meal instead: which of the two, and switching
  bool kinds_() const;
  void kind_chips_();
  void switch_form_(int form);
  void render_details_();
  void render_pin_();
  void show_pin_();
  void start_pin_();
  void choice_chip_(lv_obj_t *parent, const std::string &text, bool chosen, uint32_t color, size_t index);
  void send_form_();
  void pin_loop_();
  void pin_result_(const std::string &result);
  bool unlocked_() const;
  lv_obj_t *plus_(lv_obj_t *parent, int kind, std::vector<std::unique_ptr<Row>> &rows);
  void room_for_plus_(lv_obj_t *parent);
  bool on_list_(const Quick &quick) const;
  uint32_t icon_color_(const std::string &icon) const;
  uint32_t picture_color_(uint32_t color) const;
  const char *symbol_(const char *symbol, const char *fallback) const;
  lv_obj_t *round_button_(lv_obj_t *parent, const char *text, int kind, int size, uint32_t background, uint32_t color,
                          std::vector<std::unique_ptr<Row>> &rows);
  lv_obj_t *card_(lv_obj_t *parent);
  lv_obj_t *label_(lv_obj_t *parent, const std::string &text, const lv_font_t *font, uint32_t color);
  lv_obj_t *dot_(lv_obj_t *parent, int size, uint32_t color);
  lv_obj_t *check_row_(lv_obj_t *parent, int kind, size_t index, bool done);
  lv_obj_t *face_(lv_obj_t *parent, size_t index, int kind, std::vector<std::unique_ptr<Row>> &rows);
  std::string label_text_(const char *key, int n = -1) const;
  uint32_t color_(uint32_t light, uint32_t dark) const { return this->dark_ ? dark : light; }
  /// Outlines of cards and rows, and the line above the tab bar.
  uint32_t line_color_() const { return this->color_(0xe3e6ea, 0x2a2f36); }

  lvgl::LvglComponent *lvgl_{nullptr};
  text_sensor::TextSensor *source_{nullptr};
  text_sensor::TextSensor *home_source_{nullptr};
#ifdef USE_TIME
  time::RealTimeClock *time_{nullptr};
#endif
  font::Font *font_small_{nullptr}, *font_body_{nullptr}, *font_large_{nullptr};
  font::Font *font_icons_{nullptr};
  bool dark_{false};
  uint32_t accent_{0x3f88c5};
  uint32_t reset_after_{120000};

  std::vector<Trigger<std::string, std::string, std::string> *> on_complete_;
  std::vector<Trigger<std::string> *> on_check_;
  std::vector<Trigger<std::string, std::string, std::string> *> on_add_item_;  // list, name, member
  std::vector<Trigger<std::string, std::string> *> on_add_note_;
  std::vector<Trigger<std::string, std::string, std::string, std::string> *> on_add_task_;
  std::vector<Trigger<std::string, std::string, std::string, std::string, std::string> *> on_add_event_;
  std::vector<Trigger<std::string, std::string, std::string, std::string> *> on_unlock_;
  std::vector<Trigger<std::string> *> on_lock_;
  std::vector<Trigger<std::string, std::string> *> on_add_ingredients_;
  std::vector<Trigger<std::string, std::string> *> on_wish_;
  std::vector<Trigger<std::string, std::string, std::string> *> on_decide_;
  std::vector<Trigger<std::string, std::string> *> on_edit_item_;
  std::vector<Trigger<std::string, std::string> *> on_home_switch_;
  std::vector<Trigger<std::string, std::string> *> on_home_temperature_;
  std::vector<Trigger<std::string, std::string, std::string> *> on_edit_note_;
  std::vector<Trigger<std::string, std::string, std::string, std::string, std::string> *> on_edit_task_;
  std::vector<Trigger<std::string, std::string, std::string, std::string, std::string, std::string> *>
      on_edit_event_;
  std::vector<Trigger<std::string, std::string, std::string, std::string, std::string> *> on_add_meal_;
  std::vector<Trigger<std::string, std::string, std::string, std::string, std::string, std::string> *>
      on_edit_meal_;

  // data
  bool has_data_{false};
  uint8_t dirty_{0};  // DIRTY_* parts to redraw, one per loop() to keep each pass short
  std::string pending_json_;
  std::string pending_home_json_;
  std::string date_, day_;
  bool h12_{false};
  std::map<std::string, std::string> labels_;
  std::vector<Member> members_;
  std::vector<Event> events_;
  int more_events_{0};
  std::vector<std::string> birthdays_;
  std::vector<Meal> meals_;
  std::vector<Day> week_;
  bool has_week_{false};  // Hubbub before 1.2 sends no week: the tab stays away
  std::vector<Note> notes_;
  std::vector<Task> tasks_;
  std::vector<ShoppingList> lists_;
  std::vector<std::string> aisles_;  // the groups of a shopping list, in the order of the shop
  std::vector<AddList> add_lists_;
  std::vector<Quick> quick_;
  std::string keyboard_{"en"};
  std::vector<std::string> can_add_what_;  // "note", "task", "event"
  std::vector<std::string> note_colors_;
  std::string pin_nonce_;
  std::vector<PinAdult> pin_adults_;
  std::vector<Reward> rewards_;
  std::vector<HomeThing> home_;
  // the tab for lights and switches, and the one for heating; their buttons only with
  // things on them (picked in Hubbub's panel, so it changes while running)
  lv_obj_t *home_tabs_[2]{nullptr, nullptr};
  bool home_shown_[2]{false, false};
  std::vector<Wish> wishes_;

  // state on the display
  int selected_{-1};
  std::string selected_id_;
  std::map<std::string, uint32_t> done_;  // tapped (ID -> when), waiting for Home Assistant
  int last_minute_{-1};
  int cal_view_{0};      // VIEW_*: the list, a day, or the week
  size_t cal_day_{0};    // the day the day view shows (0: today)
  bool grid_fresh_{false};  // another view or day: scroll to what matters, not to where it was
  int32_t grid_scroll_{-1};
  int grid_from_{0}, grid_to_{24};  // the hours on the grid
  lv_obj_t *grid_{nullptr}, *now_line_{nullptr};
  bool was_connected_{true};

  // widgets
  bool built_{false};
  lv_obj_t *day_label_{nullptr}, *clock_label_{nullptr}, *offline_dot_{nullptr};
  lv_obj_t *tabview_{nullptr};
  lv_obj_t *today_tab_{nullptr}, *week_tab_{nullptr}, *tasks_tab_{nullptr}, *shopping_tab_{nullptr};
  bool tab_symbols_{false}, tab_symbols_only_{false};
  // the large font has the symbols of the first four tabs, and a bulb and a thermostat
  bool core_symbols_{false}, home_symbols_{false};
  lv_obj_t *picker_{nullptr}, *task_list_{nullptr};
  std::vector<std::unique_ptr<Row>> rows_[6];  // per tab

  // the sheet for adding to a shopping list
  bool add_open_{false}, typing_{false};
  std::string add_list_id_;
  // tapped pictures (list id, newline, name -> when), waiting for Home Assistant
  std::map<std::string, uint32_t> added_;
  uint32_t toast_at_{0};
  bool toast_shown_{false};
  int last_tab_{0};
  int kb_mode_{0};
  size_t kb_buffer_{0};
  std::vector<const char *> kb_map_[2];  // the keyboard reads the one in use, the next is built in the other
  const char *kb_shift_{"^"}, *kb_back_{"<"}, *kb_ok_{"OK"};
  lv_obj_t *sheet_{nullptr}, *add_chips_{nullptr}, *add_toast_{nullptr}, *add_mode_{nullptr};
  lv_obj_t *add_grid_{nullptr}, *add_typing_{nullptr}, *input_{nullptr}, *keys_{nullptr};
  std::vector<std::unique_ptr<Row>> sheet_rows_;  // its fixed buttons
  std::vector<std::unique_ptr<Row>> add_rows_;    // lists and pictures, rebuilt with the data

  // what the sheet is for (FORM_*), and how far along (STEP_*)
  int form_{0}, step_{0};
  std::string form_title_;
  std::vector<bool> form_members_;
  int form_day_{-1};  // index into week_, -1: no date
  int form_hour_{-1};  // -1: all day
  int form_minute_{0};
  std::string form_meal_id_;  // the meal whose ingredients go on a list
  int form_count_{0};
  int form_origin_{0};       // the sheet a "+" opened: a meal may be planned from it instead
  size_t form_slot_{2};      // a planned meal: index into MEAL_SLOTS (dinner)
  std::string form_cook_;    // and who cooks (a member's ID), or nobody
  std::set<std::string> decided_;  // wishes decided here, until Hubbub's data drops them
  std::string edit_id_;              // the item, note, task or event the sheet changes
  std::string edit_due_, edit_due_label_;  // a task's day that is not in the week
  bool delete_armed_{false};         // the trash was tapped once: once more deletes
  bool close_after_toast_{false};    // done: the sheet closes when the toast is gone
  size_t note_color_{0};
  lv_obj_t *details_{nullptr}, *pin_panel_{nullptr}, *pin_head_{nullptr}, *pin_dots_{nullptr}, *pin_keys_{nullptr};
  lv_obj_t *tasks_plus_{nullptr};
  std::vector<const char *> pin_map_;
  // an adult's PIN: typed digits, the check running in slices, the answer awaited
  size_t pin_adult_{0};
  std::string pin_digits_, pin_status_;
  uint32_t pin_status_color_{0};
  bool pin_running_{false};
  crypto::Pbkdf2 pin_job_;
  std::string pin_member_, pin_tag_;
  uint32_t pin_started_{0}, pin_sent_at_{0};
  uint8_t pin_retries_{0};
  std::string unlocked_member_;
  uint32_t unlocked_at_{0};
  // after the PIN: the key derived from it signs each request (see pin.display_request)
  crypto::HmacKey session_key_;
  std::string session_tag_;
  uint32_t counter_{0}, answered_{0};
  std::string sign_(const char *action, std::initializer_list<const std::string *> fields);
  void end_session_();
};

class CompleteTrigger : public Trigger<std::string, std::string, std::string> {
 public:
  explicit CompleteTrigger(HubbubDisplay *parent) { parent->add_on_complete(this); }
};

class CheckTrigger : public Trigger<std::string> {
 public:
  explicit CheckTrigger(HubbubDisplay *parent) { parent->add_on_check(this); }
};

class AddItemTrigger : public Trigger<std::string, std::string, std::string> {
 public:
  explicit AddItemTrigger(HubbubDisplay *parent) { parent->add_on_add_item(this); }
};

class AddNoteTrigger : public Trigger<std::string, std::string> {
 public:
  explicit AddNoteTrigger(HubbubDisplay *parent) { parent->add_on_add_note(this); }
};

class AddTaskTrigger : public Trigger<std::string, std::string, std::string, std::string> {
 public:
  explicit AddTaskTrigger(HubbubDisplay *parent) { parent->add_on_add_task(this); }
};

class AddEventTrigger : public Trigger<std::string, std::string, std::string, std::string, std::string> {
 public:
  explicit AddEventTrigger(HubbubDisplay *parent) { parent->add_on_add_event(this); }
};

class UnlockTrigger : public Trigger<std::string, std::string, std::string, std::string> {
 public:
  explicit UnlockTrigger(HubbubDisplay *parent) { parent->add_on_unlock(this); }
};

class LockTrigger : public Trigger<std::string> {
 public:
  explicit LockTrigger(HubbubDisplay *parent) { parent->add_on_lock(this); }
};

class AddIngredientsTrigger : public Trigger<std::string, std::string> {
 public:
  explicit AddIngredientsTrigger(HubbubDisplay *parent) { parent->add_on_add_ingredients(this); }
};

class WishTrigger : public Trigger<std::string, std::string> {
 public:
  explicit WishTrigger(HubbubDisplay *parent) { parent->add_on_wish(this); }
};

class DecideTrigger : public Trigger<std::string, std::string, std::string> {
 public:
  explicit DecideTrigger(HubbubDisplay *parent) { parent->add_on_decide(this); }
};

class HomeSwitchTrigger : public Trigger<std::string, std::string> {
 public:
  explicit HomeSwitchTrigger(HubbubDisplay *parent) { parent->add_on_home_switch(this); }
};

class HomeTemperatureTrigger : public Trigger<std::string, std::string> {
 public:
  explicit HomeTemperatureTrigger(HubbubDisplay *parent) { parent->add_on_home_temperature(this); }
};

class EditItemTrigger : public Trigger<std::string, std::string> {
 public:
  explicit EditItemTrigger(HubbubDisplay *parent) { parent->add_on_edit_item(this); }
};

class EditNoteTrigger : public Trigger<std::string, std::string, std::string> {
 public:
  explicit EditNoteTrigger(HubbubDisplay *parent) { parent->add_on_edit_note(this); }
};

class EditTaskTrigger : public Trigger<std::string, std::string, std::string, std::string, std::string> {
 public:
  explicit EditTaskTrigger(HubbubDisplay *parent) { parent->add_on_edit_task(this); }
};

class EditEventTrigger
    : public Trigger<std::string, std::string, std::string, std::string, std::string, std::string> {
 public:
  explicit EditEventTrigger(HubbubDisplay *parent) { parent->add_on_edit_event(this); }
};

class AddMealTrigger : public Trigger<std::string, std::string, std::string, std::string, std::string> {
 public:
  explicit AddMealTrigger(HubbubDisplay *parent) { parent->add_on_add_meal(this); }
};

class EditMealTrigger
    : public Trigger<std::string, std::string, std::string, std::string, std::string, std::string> {
 public:
  explicit EditMealTrigger(HubbubDisplay *parent) { parent->add_on_edit_meal(this); }
};

}  // namespace esphome::hubbub_display

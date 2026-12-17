#pragma once

#include <map>
#include <memory>
#include <string>
#include <vector>

#include "esphome/core/automation.h"
#include "esphome/core/component.h"
#include "esphome/components/font/font.h"
#include "esphome/components/lvgl/lvgl_esphome.h"
#include "esphome/components/text_sensor/text_sensor.h"
#ifdef USE_TIME
#include "esphome/components/time/real_time_clock.h"
#endif

namespace esphome::hubbub_display {

struct Member {
  std::string id, name;
  uint32_t color{0};
  bool adult{false};
  int points{0}, open{0};
};

struct Event {
  std::string time, title;
  uint32_t color{0};
  bool has_color{false};
};

struct Meal {
  std::string slot, title;
  int cook{-1};  // member index
};

struct Note {
  std::string text;
  uint32_t color{0};
};

struct Task {
  std::string id, title, due;
  int points{0};
  bool approval{false}, overdue{false};
  bool ghost{false};  // already gone in Home Assistant, still shown as done for a moment
  std::vector<int> open_for;
};

struct Item {
  std::string id, name, quantity;
  bool ghost{false};
};

struct ShoppingList {
  std::string name;
  std::vector<Item> items;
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
  void set_dark(bool dark) { this->dark_ = dark; }
  void set_accent(uint32_t accent) { this->accent_ = accent; }
  void set_reset_after(uint32_t ms) { this->reset_after_ = ms; }

  void add_on_complete(Trigger<std::string, std::string, std::string> *trigger) { this->on_complete_.push_back(trigger); }
  void add_on_check(Trigger<std::string> *trigger) { this->on_check_.push_back(trigger); }

  void setup() override;
  void loop() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::PROCESSOR - 10; }

  /// Show a member's tasks (-1: nobody chosen yet).
  void select_member(int index);
  /// Called from LVGL when a row is tapped.
  void tapped(Row *row);

  bool has_data() const { return this->has_data_; }
  size_t task_count() const { return this->tasks_.size(); }

 protected:
  void parse_(const std::string &json);
  void build_();
  void render_next_();
  void render_header_();
  void render_today_();
  void render_tasks_();
  void render_shopping_();
  void update_header_();
  void expire_taps_();
  lv_obj_t *card_(lv_obj_t *parent);
  lv_obj_t *label_(lv_obj_t *parent, const std::string &text, const lv_font_t *font, uint32_t color);
  lv_obj_t *dot_(lv_obj_t *parent, int size, uint32_t color);
  lv_obj_t *check_row_(lv_obj_t *parent, int kind, size_t index, bool done);
  std::string label_text_(const char *key, int n = -1) const;
  uint32_t color_(uint32_t light, uint32_t dark) const { return this->dark_ ? dark : light; }
  /// Outlines of cards and rows, and the line above the tab bar.
  uint32_t line_color_() const { return this->color_(0xe3e6ea, 0x2a2f36); }

  lvgl::LvglComponent *lvgl_{nullptr};
  text_sensor::TextSensor *source_{nullptr};
#ifdef USE_TIME
  time::RealTimeClock *time_{nullptr};
#endif
  font::Font *font_small_{nullptr}, *font_body_{nullptr}, *font_large_{nullptr};
  bool dark_{false};
  uint32_t accent_{0x3f88c5};
  uint32_t reset_after_{120000};

  std::vector<Trigger<std::string, std::string, std::string> *> on_complete_;
  std::vector<Trigger<std::string> *> on_check_;

  // data
  bool has_data_{false};
  uint8_t dirty_{0};  // DIRTY_* parts to redraw, one per loop() to keep each pass short
  std::string pending_json_;
  std::string date_, day_;
  bool h12_{false};
  std::map<std::string, std::string> labels_;
  std::vector<Member> members_;
  std::vector<Event> events_;
  int more_events_{0};
  std::vector<std::string> birthdays_;
  std::vector<Meal> meals_;
  std::vector<Note> notes_;
  std::vector<Task> tasks_;
  std::vector<ShoppingList> lists_;

  // state on the display
  int selected_{-1};
  std::string selected_id_;
  std::map<std::string, uint32_t> done_;  // tapped (ID -> when), waiting for Home Assistant
  int last_minute_{-1};
  bool was_connected_{true};

  // widgets
  bool built_{false};
  lv_obj_t *day_label_{nullptr}, *clock_label_{nullptr}, *offline_dot_{nullptr};
  lv_obj_t *tabview_{nullptr};
  lv_obj_t *today_tab_{nullptr}, *tasks_tab_{nullptr}, *shopping_tab_{nullptr};
  lv_obj_t *picker_{nullptr}, *task_list_{nullptr};
  std::vector<std::unique_ptr<Row>> rows_[3];  // per tab
};

class CompleteTrigger : public Trigger<std::string, std::string, std::string> {
 public:
  explicit CompleteTrigger(HubbubDisplay *parent) { parent->add_on_complete(this); }
};

class CheckTrigger : public Trigger<std::string> {
 public:
  explicit CheckTrigger(HubbubDisplay *parent) { parent->add_on_check(this); }
};

}  // namespace esphome::hubbub_display

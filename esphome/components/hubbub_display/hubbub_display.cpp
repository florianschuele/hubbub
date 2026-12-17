#include "hubbub_display.h"

#include <algorithm>
#include <cstdio>

#include "esphome/components/json/json_util.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"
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
static const uint32_t FEEDBACK_MS = 3000;  // a tapped row shows "done" at least this long
static const uint32_t PENDING_MS = 10000;  // and waits at most this long for Home Assistant
static const uint32_t GREEN = 0x44af69;
static const uint32_t RED = 0xe94f37;
static const size_t ITEM_STRIDE = 1000;  // shopping rows: list * stride + item
static const uint8_t DIRTY_HEADER = 1;
static const uint8_t DIRTY_TODAY = 2;
static const uint8_t DIRTY_TASKS = 4;
static const uint8_t DIRTY_SHOPPING = 8;
static const uint8_t DIRTY_ALL = 15;
static const int TAB_TODAY = 0;
static const int TAB_TASKS = 1;
static const int TAB_SHOPPING = 2;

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

static void plain(lv_obj_t *obj) {
  lv_obj_set_style_bg_opa(obj, LV_OPA_TRANSP, 0);
  lv_obj_set_style_border_width(obj, 0, 0);
  lv_obj_set_style_pad_all(obj, 0, 0);
  lv_obj_set_style_radius(obj, 0, 0);
  lv_obj_set_clickable(obj, false);
}

void HubbubDisplay::setup() {
  this->source_->add_on_state_callback([this](const std::string &state) { this->pending_json_ = state; });
  if (!this->source_->state.empty())
    this->pending_json_ = this->source_->state;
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
  this->expire_taps_();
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
  if (this->done_.empty())
    return;
  uint32_t now = millis();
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
    this->events_.push_back(std::move(event));
  }
  this->more_events_ = doc["more"] | 0;
  this->birthdays_.clear();
  for (JsonVariant b : doc["b"].as<JsonArray>())
    this->birthdays_.push_back(b.as<std::string>());
  this->meals_.clear();
  for (JsonObject m : doc["ml"].as<JsonArray>())
    this->meals_.push_back(Meal{m["s"] | "", m["t"] | "", m["c"] | -1});
  this->notes_.clear();
  for (JsonObject n : doc["n"].as<JsonArray>())
    this->notes_.push_back(Note{n["t"] | "", parse_color(n["c"] | "", NOTE_YELLOW)});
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
    JsonArray open_for = t["f"];
    for (JsonVariant f : open_for)
      task.open_for.push_back(f.as<int>());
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
    JsonArray items = l["i"];
    for (JsonObject i : items)
      list.items.push_back(Item{i["id"] | "", i["s"] | "", i["q"] | ""});
    this->lists_.push_back(std::move(list));
  }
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

  lv_obj_t *column = lv_obj_create(row);
  plain(column);
  lv_obj_set_scrollable(column, false);
  lv_obj_set_flex_grow(column, 1);
  lv_obj_set_height(column, LV_SIZE_CONTENT);
  lv_obj_set_flex_flow(column, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_style_pad_row(column, 2, 0);

  std::string title, meta, right;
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
    if (done) {
      meta = this->label_text_("done");
      meta_color = GREEN;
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

  if (done) {
    lv_obj_set_style_opa(row, LV_OPA_70, 0);
  } else {
    auto &rows = this->rows_[tab_of(kind)];
    rows.push_back(std::unique_ptr<Row>(new Row{this, kind, index, row}));
    lv_obj_add_event_cb(row, on_click, LV_EVENT_CLICKED, rows.back().get());
  }
  return row;
}

void HubbubDisplay::build_() {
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
  lv_obj_set_style_text_font(bar, body, 0);
  lv_obj_set_style_bg_color(bar, lv_color_hex(this->color_(0xffffff, 0x1c1f23)), 0);
  lv_obj_set_style_border_side(bar, LV_BORDER_SIDE_TOP, 0);
  lv_obj_set_style_border_width(bar, 1, 0);
  lv_obj_set_style_border_color(bar, lv_color_hex(this->line_color_()), 0);
  lv_obj_set_style_pad_all(bar, 8, 0);
  lv_obj_set_style_pad_column(bar, 8, 0);
  this->today_tab_ = lv_tabview_add_tab(this->tabview_, "Today");
  this->tasks_tab_ = lv_tabview_add_tab(this->tabview_, "Tasks");
  this->shopping_tab_ = lv_tabview_add_tab(this->tabview_, "Shopping");
  uint32_t count = lv_obj_get_child_count(bar);
  for (uint32_t i = 0; i < count; i++) {
    lv_obj_t *button = lv_obj_get_child(bar, i);
    lv_obj_set_style_text_color(button, lv_color_hex(this->color_(0x6b7280, 0x9aa0a6)), 0);
    lv_obj_set_style_text_color(button, lv_color_hex(this->accent_), LV_STATE_CHECKED);
    lv_obj_set_style_radius(button, 14, 0);
    lv_obj_set_style_border_width(button, 0, 0);
    lv_obj_set_style_border_width(button, 0, LV_STATE_CHECKED);
    lv_obj_set_style_bg_color(button, lv_color_hex(this->accent_), LV_STATE_CHECKED);
    lv_obj_set_style_bg_opa(button, LV_OPA_20, LV_STATE_CHECKED);
    lv_obj_set_style_bg_color(button, lv_color_hex(this->accent_), LV_STATE_PRESSED);
    lv_obj_set_style_bg_opa(button, LV_OPA_10, LV_STATE_PRESSED);
  }
  for (lv_obj_t *tab : {this->today_tab_, this->tasks_tab_, this->shopping_tab_}) {
    lv_obj_set_style_pad_all(tab, 12, 0);
    lv_obj_set_style_pad_row(tab, 10, 0);
    lv_obj_set_style_pad_column(tab, 12, 0);
  }
  for (lv_obj_t *tab : {this->today_tab_, this->shopping_tab_})
    lv_obj_set_scrollbar_mode(tab, LV_SCROLLBAR_MODE_ACTIVE);
  lv_obj_set_flex_flow(this->today_tab_, LV_FLEX_FLOW_ROW_WRAP);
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
  // The tab on screen first; the others in the next passes.
  static const uint8_t BITS[] = {DIRTY_TODAY, DIRTY_TASKS, DIRTY_SHOPPING};
  int active = static_cast<int>(lv_tabview_get_tab_active(this->tabview_));
  int tab = (this->dirty_ & BITS[active]) ? active : -1;
  for (int i = 0; tab < 0 && i < 3; i++) {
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
    case TAB_TASKS: {
      int32_t scroll = lv_obj_get_scroll_y(this->task_list_);
      lv_obj_clean(this->picker_);
      lv_obj_clean(this->task_list_);
      this->render_tasks_();
      lv_obj_update_layout(this->task_list_);
      lv_obj_scroll_to_y(this->task_list_, scroll, LV_ANIM_OFF);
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

void HubbubDisplay::render_header_() {
  lv_label_set_text(this->day_label_, this->day_.c_str());
  lv_tabview_set_tab_text(this->tabview_, TAB_TODAY, this->label_text_("today").c_str());
  lv_tabview_set_tab_text(this->tabview_, TAB_TASKS, this->label_text_("tasks").c_str());
  lv_tabview_set_tab_text(this->tabview_, TAB_SHOPPING, this->label_text_("shopping").c_str());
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
  for (const auto &event : this->events_) {
    lv_obj_t *row = lv_obj_create(events);
    plain(row);
    lv_obj_set_scrollable(row, false);
    lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(row, 10, 0);
    lv_obj_t *bar = this->dot_(row, 6, event.has_color ? event.color : muted);
    lv_obj_set_height(bar, 28);
    lv_obj_set_style_radius(bar, 3, 0);
    lv_obj_t *when = this->label_(row, event.time.empty() ? this->label_text_("all_day") : event.time, small, muted);
    lv_obj_set_width(when, 96);
    lv_obj_t *title = this->label_(row, event.title, body, text);
    lv_obj_set_flex_grow(title, 1);
    lv_label_set_long_mode(title, LV_LABEL_LONG_DOT);
  }
  if (this->more_events_ > 0)
    this->label_(events, this->label_text_("more", this->more_events_), small, muted);
  for (const auto &meal : this->meals_) {
    lv_obj_t *row = lv_obj_create(events);
    plain(row);
    lv_obj_set_scrollable(row, false);
    lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(row, 10, 0);
    bool has_cook = meal.cook >= 0 && static_cast<size_t>(meal.cook) < this->members_.size();
    lv_obj_t *bar = this->dot_(row, 6, has_cook ? this->members_[meal.cook].color : muted);
    lv_obj_set_height(bar, 28);
    lv_obj_set_style_radius(bar, 3, 0);
    lv_obj_t *when = this->label_(row, this->label_text_(meal.slot.c_str()), small, muted);
    lv_obj_set_width(when, 96);
    lv_obj_t *title = this->label_(row, meal.title, body, text);
    lv_obj_set_flex_grow(title, 1);
    lv_label_set_long_mode(title, LV_LABEL_LONG_DOT);
  }
  for (const auto &note : this->notes_) {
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
    lv_obj_t *avatar = this->dot_(row, 40, member.color);
    lv_obj_t *initial = this->label_(avatar, member.name.substr(0, member.name.empty() ? 0 : 1), body, 0xffffff);
    if (!member.name.empty() && (member.name[0] & 0x80)) {
      // a multi-byte first letter: take the whole UTF-8 sequence
      size_t len = 1;
      while (len < member.name.size() && (member.name[len] & 0xc0) == 0x80)
        len++;
      lv_label_set_text(initial, member.name.substr(0, len).c_str());
    }
    lv_obj_center(initial);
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
}

void HubbubDisplay::render_tasks_() {
  uint32_t text = this->color_(0x1b1f23, 0xe8eaed);
  uint32_t muted = this->color_(0x6b7280, 0x9aa0a6);
  const lv_font_t *body = this->font_body_->get_lv_font();
  const lv_font_t *large = this->font_large_->get_lv_font();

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

  if (this->selected_ < 0) {
    lv_obj_t *prompt = this->label_(this->task_list_, this->label_text_("who"), large, muted);
    lv_obj_set_style_pad_top(prompt, 40, 0);
    lv_obj_set_width(prompt, LV_PCT(100));
    lv_obj_set_style_text_align(prompt, LV_TEXT_ALIGN_CENTER, 0);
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
    return;
  }
  for (size_t l = 0; l < this->lists_.size(); l++) {
    const ShoppingList &list = this->lists_[l];
    if (this->lists_.size() > 1) {
      lv_obj_t *heading = this->label_(this->shopping_tab_, list.name, small, muted);
      lv_obj_set_style_pad_top(heading, l ? 8 : 0, 0);
    }
    for (size_t i = 0; i < list.items.size() && i < ITEM_STRIDE; i++)
      this->check_row_(this->shopping_tab_, KIND_ITEM, l * ITEM_STRIDE + i, this->done_.count(list.items[i].id) > 0);
  }
}

}  // namespace esphome::hubbub_display

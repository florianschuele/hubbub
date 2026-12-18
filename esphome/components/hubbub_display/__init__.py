"""Hubbub on an ESPHome touch display: today, tasks to check off, shopping.

The interface is built at runtime from ``sensor.hubbub_today`` (attribute
``display``), so it shows as many members, tasks and items as there are.
Taps are handed to ``on_complete``, ``on_check``, ``on_add_item``,
``on_add_note``, ``on_add_task``, ``on_add_event``, ``on_unlock``,
``on_lock``, ``on_add_ingredients``, ``on_wish``, ``on_decide``,
``on_edit_item``, ``on_edit_note``, ``on_edit_task``, ``on_edit_event``,
``on_add_meal`` and ``on_edit_meal``;
the package turns them into ``esphome.hubbub`` events for Home Assistant.

``home`` adds a tab with lights and switches and one with thermostats from Home
Assistant.
Taps there go to ``on_home_switch`` and ``on_home_temperature``, which the
package turns into Home Assistant actions.
"""

import esphome.codegen as cg
from esphome.components.lvgl import defines as lv_defines
from esphome.components.lvgl.lvcode import LvglComponent
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_NAME, CONF_SOURCE, CONF_TIME_ID, CONF_TRIGGER_ID
from esphome.core import CORE
import esphome.final_validate as fv

from esphome import automation
from esphome.components import font, text_sensor
from esphome.components import time as time_

CODEOWNERS = ["@florianschuele"]
DEPENDENCIES = ["lvgl"]
AUTO_LOAD = ["json"]

CONF_LVGL_ID = "lvgl_id"
CONF_FONT_SMALL = "font_small"
CONF_FONT_BODY = "font_body"
CONF_FONT_LARGE = "font_large"
CONF_FONT_ICONS = "font_icons"
CONF_DARK = "dark"
CONF_ACCENT_COLOR = "accent_color"
CONF_RESET_AFTER = "reset_after"
CONF_ON_COMPLETE = "on_complete"
CONF_ON_CHECK = "on_check"
CONF_ON_ADD_ITEM = "on_add_item"
CONF_ON_ADD_NOTE = "on_add_note"
CONF_ON_ADD_TASK = "on_add_task"
CONF_ON_ADD_EVENT = "on_add_event"
CONF_ON_UNLOCK = "on_unlock"
CONF_ON_LOCK = "on_lock"
CONF_ON_ADD_INGREDIENTS = "on_add_ingredients"
CONF_ON_WISH = "on_wish"
CONF_ON_DECIDE = "on_decide"
CONF_HOME = "home"
CONF_TAB = "tab"
HOME_TABS = ("lights", "heating")
CONF_ENTITY = "entity"
CONF_SECTION = "section"
CONF_ON_HOME_SWITCH = "on_home_switch"
CONF_ON_HOME_TEMPERATURE = "on_home_temperature"
# what the home tab can show: switched on and off, or a thermostat
HOME_DOMAINS = ("light", "switch", "fan", "input_boolean", "climate")
CONF_ON_EDIT_ITEM = "on_edit_item"
CONF_ON_EDIT_NOTE = "on_edit_note"
CONF_ON_EDIT_TASK = "on_edit_task"
CONF_ON_EDIT_EVENT = "on_edit_event"
CONF_ON_ADD_MEAL = "on_add_meal"
CONF_ON_EDIT_MEAL = "on_edit_meal"

hubbub_ns = cg.esphome_ns.namespace("hubbub_display")
HubbubDisplay = hubbub_ns.class_("HubbubDisplay", cg.Component)
CompleteTrigger = hubbub_ns.class_(
    "CompleteTrigger", automation.Trigger.template(cg.std_string, cg.std_string, cg.std_string)
)
CheckTrigger = hubbub_ns.class_("CheckTrigger", automation.Trigger.template(cg.std_string))
AddNoteTrigger = hubbub_ns.class_(
    "AddNoteTrigger", automation.Trigger.template(cg.std_string, cg.std_string)
)
AddTaskTrigger = hubbub_ns.class_(
    "AddTaskTrigger",
    automation.Trigger.template(cg.std_string, cg.std_string, cg.std_string, cg.std_string),
)
AddEventTrigger = hubbub_ns.class_(
    "AddEventTrigger",
    automation.Trigger.template(
        cg.std_string, cg.std_string, cg.std_string, cg.std_string, cg.std_string
    ),
)
UnlockTrigger = hubbub_ns.class_(
    "UnlockTrigger",
    automation.Trigger.template(cg.std_string, cg.std_string, cg.std_string, cg.std_string),
)
LockTrigger = hubbub_ns.class_("LockTrigger", automation.Trigger.template(cg.std_string))
AddIngredientsTrigger = hubbub_ns.class_(
    "AddIngredientsTrigger", automation.Trigger.template(cg.std_string, cg.std_string)
)
WishTrigger = hubbub_ns.class_(
    "WishTrigger", automation.Trigger.template(cg.std_string, cg.std_string)
)
DecideTrigger = hubbub_ns.class_(
    "DecideTrigger", automation.Trigger.template(cg.std_string, cg.std_string, cg.std_string)
)
HomeSwitchTrigger = hubbub_ns.class_(
    "HomeSwitchTrigger", automation.Trigger.template(cg.std_string, cg.std_string)
)
HomeTemperatureTrigger = hubbub_ns.class_(
    "HomeTemperatureTrigger", automation.Trigger.template(cg.std_string, cg.std_string)
)
EditItemTrigger = hubbub_ns.class_(
    "EditItemTrigger", automation.Trigger.template(cg.std_string, cg.std_string)
)
EditNoteTrigger = hubbub_ns.class_(
    "EditNoteTrigger", automation.Trigger.template(cg.std_string, cg.std_string, cg.std_string)
)
EditTaskTrigger = hubbub_ns.class_(
    "EditTaskTrigger", automation.Trigger.template(*[cg.std_string] * 5)
)
EditEventTrigger = hubbub_ns.class_(
    "EditEventTrigger", automation.Trigger.template(*[cg.std_string] * 6)
)
AddMealTrigger = hubbub_ns.class_(
    "AddMealTrigger", automation.Trigger.template(*[cg.std_string] * 5)
)
EditMealTrigger = hubbub_ns.class_(
    "EditMealTrigger", automation.Trigger.template(*[cg.std_string] * 6)
)
AddItemTrigger = hubbub_ns.class_(
    "AddItemTrigger", automation.Trigger.template(cg.std_string, cg.std_string)
)


# LVGL parts the interface creates at runtime; ESPHome only compiles what is used.
LV_USES = (
    "obj",
    "label",
    "button",
    "tabview",
    "line",
    "flex",
    "font",
    "buttonmatrix",
    "textarea",
    "bar",
)


def _font(value):
    """An ESPHome font, made available to LVGL."""
    value = cv.use_id(font.Font)(value)
    lv_defines.get_esphome_fonts_used().add(value)
    return value


def _use_widgets(config):
    lv_defines.add_lv_use(*LV_USES)
    return config


def _color(value):
    value = cv.string_strict(value).lstrip("#")
    if len(value) != 6:
        raise cv.Invalid("Use a color like '#3f88c5'")
    try:
        return int(value, 16)
    except ValueError as err:
        raise cv.Invalid("Use a color like '#3f88c5'") from err


def _home_entities(value):
    """One entity, or several of one kind that act as one (comma-separated or a list)."""
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",") if part.strip()]
    entities = [cv.entity_id(v) for v in cv.ensure_list(cv.string)(value)]
    if not entities:
        raise cv.Invalid("at least one entity")
    domains = {e.split(".", 1)[0] for e in entities}
    if not domains <= set(HOME_DOMAINS):
        raise cv.Invalid(f"only {', '.join(HOME_DOMAINS)} entities")
    if ("climate" in domains) != (domains == {"climate"}):
        raise cv.Invalid("thermostats and switches cannot share a row")
    return entities


HOME_SCHEMA = cv.Schema(
    {
        cv.Required(CONF_ENTITY): _home_entities,
        cv.Required(CONF_NAME): cv.string_strict,
        cv.Optional(CONF_SECTION, default=""): cv.string,
        # thermostats go on the heating tab, everything else on the lights tab
        cv.Optional(CONF_TAB): cv.one_of(*HOME_TABS, lower=True),
    }
)

CONFIG_SCHEMA = cv.All(
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(HubbubDisplay),
            cv.GenerateID(CONF_LVGL_ID): cv.use_id(LvglComponent),
            cv.Required(CONF_SOURCE): cv.use_id(text_sensor.TextSensor),
            cv.Optional(CONF_TIME_ID): cv.use_id(time_.RealTimeClock),
            cv.Required(CONF_FONT_SMALL): _font,
            cv.Required(CONF_FONT_BODY): _font,
            cv.Required(CONF_FONT_LARGE): _font,
            # Pictures of things to buy (emoji); without it, items show a letter.
            cv.Optional(CONF_FONT_ICONS): _font,
            cv.Optional(CONF_DARK, default=False): cv.boolean,
            cv.Optional(CONF_ACCENT_COLOR, default="#3f88c5"): _color,
            cv.Optional(CONF_RESET_AFTER, default="2min"): cv.positive_time_period_milliseconds,
            cv.Optional(CONF_HOME, default=[]): cv.ensure_list(HOME_SCHEMA),
            cv.Optional(CONF_ON_HOME_SWITCH): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(HomeSwitchTrigger)}
            ),
            cv.Optional(CONF_ON_HOME_TEMPERATURE): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(HomeTemperatureTrigger)}
            ),
            cv.Optional(CONF_ON_COMPLETE): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(CompleteTrigger)}
            ),
            cv.Optional(CONF_ON_CHECK): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(CheckTrigger)}
            ),
            cv.Optional(CONF_ON_ADD_ITEM): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(AddItemTrigger)}
            ),
            cv.Optional(CONF_ON_ADD_NOTE): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(AddNoteTrigger)}
            ),
            cv.Optional(CONF_ON_ADD_TASK): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(AddTaskTrigger)}
            ),
            cv.Optional(CONF_ON_ADD_EVENT): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(AddEventTrigger)}
            ),
            cv.Optional(CONF_ON_UNLOCK): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(UnlockTrigger)}
            ),
            cv.Optional(CONF_ON_LOCK): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(LockTrigger)}
            ),
            cv.Optional(CONF_ON_ADD_INGREDIENTS): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(AddIngredientsTrigger)}
            ),
            cv.Optional(CONF_ON_WISH): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(WishTrigger)}
            ),
            cv.Optional(CONF_ON_DECIDE): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(DecideTrigger)}
            ),
            cv.Optional(CONF_ON_EDIT_ITEM): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(EditItemTrigger)}
            ),
            cv.Optional(CONF_ON_EDIT_NOTE): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(EditNoteTrigger)}
            ),
            cv.Optional(CONF_ON_EDIT_TASK): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(EditTaskTrigger)}
            ),
            cv.Optional(CONF_ON_EDIT_EVENT): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(EditEventTrigger)}
            ),
            cv.Optional(CONF_ON_ADD_MEAL): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(AddMealTrigger)}
            ),
            cv.Optional(CONF_ON_EDIT_MEAL): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(EditMealTrigger)}
            ),
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _use_widgets,
)


# Drawing takes about 600 bytes of stack for every object inside another, and the
# screens go eight deep (screen, tab view, its content, page, list, row, column, text)
# before the text itself needs another 1500. ESPHome's 8192 bytes for its loop on an
# ESP32 are then used up to the last few hundred, and one level more (measured: the
# faces of "Who are you?" in a box of their own) overwrote what lies below the stack
# and restarted the display. Twice that leaves room.
MIN_LOOP_TASK_STACK = 16384


def _enough_stack(config):
    if not CORE.is_esp32:
        return config
    framework = fv.full_config.get().get("esp32", {}).get("framework", {})
    size = framework.get("advanced", {}).get("loop_task_stack_size", 8192)
    if size < MIN_LOOP_TASK_STACK:
        raise cv.Invalid(
            "The Hubbub display needs more stack than ESPHome gives its loop by default "
            f"({size} bytes); without it the display restarts when it draws the Tasks tab. "
            "Add this to the esp32 section of your device file and install again:\n\n"
            "esp32:\n  framework:\n    advanced:\n"
            f"      loop_task_stack_size: {MIN_LOOP_TASK_STACK}\n\n"
            "(see docs/esp32-display.md, Troubleshooting)"
        )
    return config


FINAL_VALIDATE_SCHEMA = _enough_stack


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_lvgl(await cg.get_variable(config[CONF_LVGL_ID])))
    cg.add(var.set_source(await cg.get_variable(config[CONF_SOURCE])))
    if CONF_TIME_ID in config:
        cg.add(var.set_time(await cg.get_variable(config[CONF_TIME_ID])))
    cg.add(
        var.set_fonts(
            await cg.get_variable(config[CONF_FONT_SMALL]),
            await cg.get_variable(config[CONF_FONT_BODY]),
            await cg.get_variable(config[CONF_FONT_LARGE]),
        )
    )
    if CONF_FONT_ICONS in config:
        cg.add(var.set_font_icons(await cg.get_variable(config[CONF_FONT_ICONS])))
    cg.add(var.set_dark(config[CONF_DARK]))
    cg.add(var.set_accent(config[CONF_ACCENT_COLOR]))
    cg.add(var.set_reset_after(config[CONF_RESET_AFTER]))
    for home in config[CONF_HOME]:
        climate = home[CONF_ENTITY][0].startswith("climate.")
        tab = home.get(CONF_TAB, "heating" if climate else "lights")
        cg.add(
            var.add_home(
                ",".join(home[CONF_ENTITY]),
                home[CONF_NAME],
                home[CONF_SECTION],
                tab == "heating",
            )
        )
    if config[CONF_HOME]:
        # follows the entities like a homeassistant sensor
        cg.add_define("USE_API_HOMEASSISTANT_STATES")
    for conf in config.get(CONF_ON_COMPLETE, []):
        trigger = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var)
        await automation.build_automation(
            trigger,
            [(cg.std_string, "task"), (cg.std_string, "member"), (cg.std_string, "due")],
            conf,
        )
    for conf in config.get(CONF_ON_CHECK, []):
        trigger = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var)
        await automation.build_automation(trigger, [(cg.std_string, "item")], conf)
    for conf in config.get(CONF_ON_ADD_ITEM, []):
        trigger = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var)
        await automation.build_automation(
            trigger, [(cg.std_string, "list"), (cg.std_string, "name")], conf
        )
    text = cg.std_string
    for key, arguments in (
        (CONF_ON_ADD_NOTE, [(text, "text"), (text, "color")]),
        (CONF_ON_ADD_TASK, [(text, "title"), (text, "members"), (text, "due"), (text, "auth")]),
        (
            CONF_ON_ADD_EVENT,
            [(text, "title"), (text, "date"), (text, "at"), (text, "members"), (text, "auth")],
        ),
        (CONF_ON_UNLOCK, [(text, "member"), (text, "proof"), (text, "tag"), (text, "nonce")]),
        (CONF_ON_LOCK, [(text, "session")]),
        (CONF_ON_ADD_INGREDIENTS, [(text, "meal"), (text, "list")]),
        (CONF_ON_WISH, [(text, "reward"), (text, "member")]),
        (CONF_ON_DECIDE, [(text, "wish"), (text, "answer"), (text, "auth")]),
        (CONF_ON_EDIT_ITEM, [(text, "item"), (text, "name")]),
        (CONF_ON_HOME_SWITCH, [(text, "entity"), (text, "on")]),
        (CONF_ON_HOME_TEMPERATURE, [(text, "entity"), (text, "temperature")]),
        (CONF_ON_EDIT_NOTE, [(text, "note"), (text, "text"), (text, "color")]),
        (
            CONF_ON_EDIT_TASK,
            [(text, "task"), (text, "title"), (text, "members"), (text, "due"), (text, "auth")],
        ),
        (
            CONF_ON_EDIT_EVENT,
            [
                (text, "event"),
                (text, "title"),
                (text, "date"),
                (text, "at"),
                (text, "members"),
                (text, "auth"),
            ],
        ),
        (
            CONF_ON_ADD_MEAL,
            [(text, "title"), (text, "date"), (text, "slot"), (text, "cook"), (text, "auth")],
        ),
        (
            CONF_ON_EDIT_MEAL,
            [
                (text, "meal"),
                (text, "title"),
                (text, "date"),
                (text, "slot"),
                (text, "cook"),
                (text, "auth"),
            ],
        ),
    ):
        for conf in config.get(key, []):
            trigger = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var)
            await automation.build_automation(trigger, arguments, conf)

"""Hubbub on an ESPHome touch display: today, tasks to check off, shopping.

The interface is built at runtime from ``sensor.hubbub_today`` (attribute
``display``), so it shows as many members, tasks and items as there are.
Taps are handed to ``on_complete`` and ``on_check``; the package turns them
into ``esphome.hubbub`` events for Home Assistant.
"""

import esphome.codegen as cg
from esphome.components.lvgl import defines as lv_defines
from esphome.components.lvgl.lvcode import LvglComponent
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_SOURCE, CONF_TIME_ID, CONF_TRIGGER_ID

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
CONF_DARK = "dark"
CONF_ACCENT_COLOR = "accent_color"
CONF_RESET_AFTER = "reset_after"
CONF_ON_COMPLETE = "on_complete"
CONF_ON_CHECK = "on_check"

hubbub_ns = cg.esphome_ns.namespace("hubbub_display")
HubbubDisplay = hubbub_ns.class_("HubbubDisplay", cg.Component)
CompleteTrigger = hubbub_ns.class_(
    "CompleteTrigger", automation.Trigger.template(cg.std_string, cg.std_string, cg.std_string)
)
CheckTrigger = hubbub_ns.class_("CheckTrigger", automation.Trigger.template(cg.std_string))


# LVGL parts the interface creates at runtime; ESPHome only compiles what is used.
LV_USES = ("obj", "label", "button", "tabview", "line", "flex", "font")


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
            cv.Optional(CONF_DARK, default=False): cv.boolean,
            cv.Optional(CONF_ACCENT_COLOR, default="#3f88c5"): _color,
            cv.Optional(CONF_RESET_AFTER, default="2min"): cv.positive_time_period_milliseconds,
            cv.Optional(CONF_ON_COMPLETE): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(CompleteTrigger)}
            ),
            cv.Optional(CONF_ON_CHECK): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(CheckTrigger)}
            ),
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _use_widgets,
)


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
    cg.add(var.set_dark(config[CONF_DARK]))
    cg.add(var.set_accent(config[CONF_ACCENT_COLOR]))
    cg.add(var.set_reset_after(config[CONF_RESET_AFTER]))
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

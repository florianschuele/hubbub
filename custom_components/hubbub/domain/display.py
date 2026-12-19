"""What an ESP32 display shows: today and the week ahead, in a compact form.

``sensor.hubbub_today`` carries this. Displays read one attribute of it,
``display``: a JSON string, because Home Assistant hands attributes to ESPHome
as plain text. Everything the display shows is ready to print: dates, times
and labels come in the household's language, members are referred to by
their index in ``m``.

The display has no PIN entry, so it acts as ``Role.SCREEN``: it may check off
tasks for the member whose tasks are shown, tick off shopping items and put
new items on a shopping list, but it never counts as an adult (a child's
chore that needs approval stays pending until a parent approves it).

Adding is made for children: ``add.q`` is a set of things a family buys
often, each with a picture, so a child who cannot read yet taps the banana.
Tasks get a picture too: the one chosen in the app, or one guessed from the
title. The pictures are emoji; a display can only draw the ones in its icon
font, so ``QUICK_ITEMS``, ``TASK_PICTURES`` and ``REWARD_PICTURES`` together
and the glyph list in ``esphome/packages/hubbub-display.yaml`` must hold the
same emoji (a test compares them, and the app's lists in
``frontend/src/data/pictures.ts`` with these).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
import json
import re
from typing import Any

from . import agenda, aisles, meals, pin
from .household import Household, RequestError
from .notifications import external_today
from .rules import responsible

FORMAT = 1
MAX_EVENTS = 8
MAX_TITLE = 60  # of a task or event typed on a display
MAX_NOTE_TEXT = 120  # of a note typed on a display
# the app's note colors (frontend/src/views/pinboard.ts); the first is the default
NOTE_COLORS = ("#fff3b0", "#ffd6e0", "#cdeac0", "#c9e4ff", "#e5d4ff")
# What a display may offer to add besides shopping items. "task", "event" and "meal"
# need an adult's PIN first (see ``pin.display_proof``). "edit": it may change and
# delete what it shows an id for (shopping items and notes freely, tasks, events and,
# with "meal", meals with a PIN).
CAN_ADD = ("note", "task", "event", "edit", "meal")
MAX_DAYS_AHEAD = 60  # how far ahead a display may put a task or an event
WEEK_DAYS = 7  # today and the six days after it
MAX_DAY_EVENTS = 5  # per day of the week (today's own list shows more)
MAX_DAY_MEALS = 4  # per day of the week
MAX_REWARDS = 12
MAX_REQUESTS = 8
MAX_TASKS = 40
MAX_ITEMS = 40
MAX_NOTES = 4
MAX_ITEM_NAME = 60
# The same colors the app gives new members.
PALETTE = ("#3f88c5", "#e94f37", "#44af69", "#f6ae2d", "#8e5ea2", "#2ec4b6", "#ff6f91")

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "today": "Today",
        "tasks": "Tasks",
        "shopping": "Shopping",
        "all_day": "All day",
        "no_events": "Nothing planned today",
        "who": "Who are you?",
        "all_done": "All done!",
        "empty_list": "Nothing to buy",
        "points": "points",
        "overdue": "overdue",
        "approval": "needs OK",
        "done": "Done!",
        "sent_for_approval": "Sent for approval",
        "more": "+{n} more",
        "todo": "{n} to do",
        "breakfast": "Breakfast",
        "lunch": "Lunch",
        "dinner": "Dinner",
        "snack": "Snack",
        "note": "New note",
        "meal": "New meal",
        "kind_note": "Note",
        "kind_event": "Event",
        "kind_meal": "Meal",
        "which_meal": "Which meal?",
        "cook": "Who cooks?",
        "nobody": "Nobody",
        "task": "New task",
        "event": "New event",
        "pinned": "Pinned!",
        "added": "Added!",
        "change": "Change",
        "save": "Save",
        "saved": "Saved!",
        "delete": "Delete",
        "really_delete": "Really delete?",
        "deleted": "Deleted",
        "home": "Home",
        "lights": "Lights",
        "heating": "Heating",
        "on": "On",
        "off": "Off",
        "unavailable": "Not reachable",
        "decimal": ".",
        "who_for": "Who is it for?",
        "everyone": "Everyone",
        "when": "When?",
        "no_date": "No date",
        "time": "What time?",
        "pin": "PIN",
        "pin_for": "An adult's PIN",
        "checking": "Checking ...",
        "wrong_pin": "Wrong PIN",
        "locked": "Too many tries. Try again later.",
        "no_answer": "No answer from Home Assistant",
        "pin_again": "Please type the PIN again",
        "not_added": "Not added",
        "no_pin": "An adult needs a PIN for this. Set one in Hubbub under Members.",
        "week": "Week",
        "list": "List",
        "day": "Day",
        "tomorrow": "Tomorrow",
        "free": "Nothing planned",
        "add": "Add",
        "type_it": "Something else",
        "on_list": "On the list!",
        "ingredients": "{n} ingredients",
        "to_list": "Ingredients to the list",
        "listed": "Ingredients are on the list",
        "nothing_new": "Everything is on the list already",
        "rewards": "Rewards",
        "to_go": "{n} to go",
        "wish": "Ask for it",
        "wished": "Asked! A grown-up decides.",
        "wishes": "Wishes",
        "yes": "Yes",
        "no": "No",
        "granted": "Granted!",
        "declined": "Declined",
    },
    "de": {
        "today": "Heute",
        "tasks": "Aufgaben",
        "shopping": "Einkaufen",
        "all_day": "Ganztägig",
        "no_events": "Heute nichts geplant",
        "who": "Wer bist du?",
        "all_done": "Alles erledigt!",
        "empty_list": "Nichts zu kaufen",
        "points": "Punkte",
        "overdue": "überfällig",
        "approval": "braucht OK",
        "done": "Erledigt!",
        "sent_for_approval": "Wartet auf OK",
        "more": "+{n} weitere",
        "todo": "{n} offen",
        "breakfast": "Frühstück",
        "lunch": "Mittag",
        "dinner": "Abend",
        "snack": "Snack",
        "note": "Neue Notiz",
        "meal": "Neues Essen",
        "kind_note": "Notiz",
        "kind_event": "Termin",
        "kind_meal": "Essen",
        "which_meal": "Welche Mahlzeit?",
        "cook": "Wer kocht?",
        "nobody": "Niemand",
        "task": "Neue Aufgabe",
        "event": "Neuer Termin",
        "pinned": "Angepinnt!",
        "added": "Eingetragen!",
        "change": "Ändern",
        "save": "Speichern",
        "saved": "Gespeichert!",
        "delete": "Löschen",
        "really_delete": "Wirklich löschen?",
        "deleted": "Gelöscht",
        "home": "Zuhause",
        "lights": "Licht",
        "heating": "Heizung",
        "on": "An",
        "off": "Aus",
        "unavailable": "Nicht erreichbar",
        "decimal": ",",
        "who_for": "Für wen?",
        "everyone": "Alle",
        "when": "Wann?",
        "no_date": "Ohne Datum",
        "time": "Um wie viel Uhr?",
        "pin": "PIN",
        "pin_for": "PIN eines Erwachsenen",
        "checking": "Prüfe ...",
        "wrong_pin": "Falsche PIN",
        "locked": "Zu viele Versuche. Später noch einmal.",
        "no_answer": "Keine Antwort von Home Assistant",
        "pin_again": "Bitte die PIN noch einmal",
        "not_added": "Nicht eingetragen",
        "no_pin": "Dafür braucht ein Erwachsener eine PIN. In Hubbub unter Mitglieder festlegen.",
        "week": "Woche",
        "list": "Liste",
        "day": "Tag",
        "tomorrow": "Morgen",
        "free": "Nichts geplant",
        "add": "Hinzufügen",
        "type_it": "Etwas anderes",
        "on_list": "Steht drauf!",
        "ingredients": "{n} Zutaten",
        "to_list": "Zutaten auf die Liste",
        "listed": "Zutaten stehen auf der Liste",
        "nothing_new": "Steht schon alles drauf",
        "rewards": "Belohnungen",
        "to_go": "noch {n}",
        "wish": "Wünschen",
        "wished": "Gewünscht! Ein Erwachsener entscheidet.",
        "wishes": "Wünsche",
        "yes": "Ja",
        "no": "Nein",
        "granted": "Genehmigt!",
        "declined": "Abgelehnt",
    },
}
# Things to tap instead of typing: (emoji, English, German, color), in the order
# shown. The emoji is drawn in one color, so each gets one a child would expect.
QUICK_ITEMS: tuple[tuple[str, str, str, str], ...] = (
    ("🥛", "Milk", "Milch", "#8ecae6"),
    ("🍞", "Bread", "Brot", "#d9a05b"),
    ("🧈", "Butter", "Butter", "#f6d55c"),
    ("🧀", "Cheese", "Käse", "#f6ae2d"),
    ("🥚", "Eggs", "Eier", "#e9d8a6"),
    ("🥣", "Yogurt", "Joghurt", "#b8c0ff"),
    ("🍎", "Apples", "Äpfel", "#e94f37"),
    ("🍌", "Bananas", "Bananen", "#f6d32d"),
    ("🍇", "Grapes", "Trauben", "#8e5ea2"),
    ("🍓", "Strawberries", "Erdbeeren", "#e63946"),
    ("🍊", "Oranges", "Orangen", "#f79d2a"),
    ("🍋", "Lemons", "Zitronen", "#f6e05e"),
    ("🥕", "Carrots", "Karotten", "#f08a24"),
    ("🥒", "Cucumber", "Gurke", "#44af69"),
    ("🍅", "Tomatoes", "Tomaten", "#e94f37"),
    ("🫑", "Peppers", "Paprika", "#44af69"),
    ("🥬", "Lettuce", "Salat", "#7cc36e"),
    ("🥔", "Potatoes", "Kartoffeln", "#c9a66b"),
    ("🧅", "Onions", "Zwiebeln", "#c98bb9"),
    ("🍝", "Pasta", "Nudeln", "#f2c14e"),
    ("🍚", "Rice", "Reis", "#d8dee9"),
    ("🥫", "Canned tomatoes", "Dosentomaten", "#e76f51"),
    ("🍗", "Chicken", "Hähnchen", "#d9a05b"),
    ("🌭", "Sausages", "Würstchen", "#e07a5f"),
    ("🐟", "Fish", "Fisch", "#4fa3d1"),
    ("🍕", "Pizza", "Pizza", "#f4a259"),
    ("🥨", "Pretzels", "Brezeln", "#b5793f"),
    ("🥜", "Nuts", "Nüsse", "#c9a66b"),
    ("🍯", "Honey", "Honig", "#f6ae2d"),
    ("🧂", "Salt", "Salz", "#cfd8dc"),
    ("🍫", "Chocolate", "Schokolade", "#a0673f"),
    ("🍪", "Cookies", "Kekse", "#d4a373"),
    ("🍬", "Sweets", "Süßigkeiten", "#ff6f91"),
    ("🍦", "Ice cream", "Eis", "#ffc8dd"),
    ("🧃", "Juice", "Saft", "#f79d2a"),
    ("💧", "Water", "Wasser", "#4fa3d1"),
    ("☕", "Coffee", "Kaffee", "#a0673f"),
    ("🧻", "Toilet paper", "Klopapier", "#cfd8dc"),
    ("🧼", "Soap", "Seife", "#ff8fab"),
    ("🧴", "Shampoo", "Shampoo", "#2ec4b6"),
    ("🪥", "Toothpaste", "Zahnpasta", "#3f88c5"),
)
# Any of the names, in either language, finds the picture ("milch" -> 🥛).
# Pictures for chores, for children who cannot read yet: (emoji, color, words), in the
# order the app offers them. A task gets the picture chosen for it in the app; without
# one, the first picture one of whose words is a word of its title, in either language
# ("Zähne putzen", "Brush your teeth"); a word ending in * stands for every word that
# begins so ("wäsche*" for "Wäschekorb"). More particular pictures come first: "Zimmer
# saugen" is a broom, "Zimmer aufräumen" a teddy. Whole words, because "table" is not
# "tablet". The emoji must be in the display's icon font (the package's glyph list,
# checked by a test).
TASK_PICTURES: tuple[tuple[str, str, str], ...] = (
    ("🪥", "#8ecae6", "zähne* zahnputz* zahnseide teeth tooth*"),
    (
        "🗑",
        "#9aa0a6",
        "müll mülleimer mülltonne müllbeutel biomüll restmüll papiermüll plastikmüll "
        "altpapier altglas tonne tonnen trash garbage rubbish bin bins recycling",
    ),
    ("🧺", "#f6ae2d", "wäsche* bettwäsche laundry"),
    ("🛏", "#b388eb", "bett betten bed beds"),
    (
        "🍽",
        "#e8eaed",
        "tisch geschirr* spülmaschine* abwasch* abspülen abtrocknen table dishes dishwasher",
    ),
    ("🎒", "#e94f37", "ranzen schulranzen schultasche rucksack backpack schoolbag"),
    ("📚", "#3f88c5", "hausaufgabe* lernen lesen vokabeln homework study studying read reading"),
    (
        "🎵",
        "#b388eb",
        "klavier* flöte* gitarre* geige* instrument musik* piano guitar violin music",
    ),
    ("🐶", "#c68b59", "hund hunde hundefutter gassi dog dogs"),
    ("🐱", "#f6ae2d", "katze* kater cat cats litter"),
    ("🐰", "#e8eaed", "hase hasen* kaninchen* hamster* meerschweinchen* rabbit* bunny guinea"),
    ("🐟", "#8ecae6", "fische aquarium fish"),
    ("🌱", "#44af69", "blumen* pflanzen* gießen garten* plants flowers watering garden"),
    (
        "🧹",
        "#e0a458",
        "kehren fegen saugen staubsaugen wischen putzen sweep vacuum hoover mop clean cleaning",
    ),
    ("🧸", "#c68b59", "aufräumen zimmer kinderzimmer spielzeug spielsachen tidy room toys"),
    ("🚿", "#8ecae6", "duschen dusche shower"),
    ("🛁", "#8ecae6", "baden badewanne bath"),
    ("🧼", "#f4a6c0", "hände händewaschen waschen hands wash"),
    ("👕", "#3f88c5", "anziehen umziehen kleidung dressed dress clothes"),
    ("👟", "#44af69", "schuhe shoes"),
    ("💊", "#e94f37", "medizin tablette tabletten vitamine medicine pill pills vitamins"),
    ("📬", "#3f88c5", "post briefkasten mail mailbox letterbox"),
    ("🛒", "#44af69", "einkaufen einkauf shopping groceries"),
    ("🍳", "#f6ae2d", "kochen frühstück cook cooking breakfast"),
)
# Pictures for rewards, chosen in the app (a reward's picture is never guessed):
# (emoji, color), in the order the app offers them. The same rules as for chores: one
# glyph each, in the display's icon font.
REWARD_PICTURES: tuple[tuple[str, str], ...] = (
    ("🍦", "#ffc8dd"),  # ice cream
    ("🍭", "#ff6f91"),  # sweets
    ("🍕", "#f4a259"),  # pizza
    ("🍔", "#d9a05b"),  # eating out
    ("🧁", "#f4a6c0"),  # baking, cake
    ("📺", "#3f88c5"),  # TV, screen time
    ("🎮", "#8e5ea2"),  # video games
    ("🍿", "#f6d55c"),  # movie night, cinema
    ("🎲", "#e94f37"),  # a board game together
    ("🧸", "#c68b59"),  # a toy
    ("📖", "#2ec4b6"),  # a book, a bedtime story
    ("🎧", "#b388eb"),  # audio stories, music
    ("🎨", "#f79d2a"),  # painting, crafts
    ("⚽", "#e8eaed"),  # playing outside, football
    ("🎡", "#e94f37"),  # funfair, theme park
    ("🦁", "#f6ae2d"),  # the zoo
    ("🏊", "#4fa3d1"),  # swimming
    ("🚲", "#44af69"),  # a bike ride
    ("⛺", "#2ec4b6"),  # camping, a sleepover
    ("🌙", "#f6e05e"),  # staying up later
    ("💰", "#c9a66b"),  # pocket money
    ("🎁", "#e63946"),  # a present
    ("🏆", "#f2c14e"),  # something special
)

_WORD = re.compile(r"\w+")
_CLOCK = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")

_ICONS = {name.casefold(): emoji for emoji, en, de, _color in QUICK_ITEMS for name in (en, de)}
# Every picture a display can draw, with its color: a task or reward may have any of them
# (set through the API, or by an older or newer app). A picture in more than one list
# keeps the color it has as a chore's or as a reward's picture.
_ANY_COLOR = {emoji: color for emoji, _en, _de, color in QUICK_ITEMS}
_TASK_COLORS = _ANY_COLOR | dict(REWARD_PICTURES) | {e: c for e, c, _w in TASK_PICTURES}
_REWARD_COLORS = _TASK_COLORS | dict(REWARD_PICTURES)
_WEEKDAYS = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
}
_MONTHS = {
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
    "de": (
        "Januar",
        "Februar",
        "März",
        "April",
        "Mai",
        "Juni",
        "Juli",
        "August",
        "September",
        "Oktober",
        "November",
        "Dezember",
    ),
}
_TURNS = {"en": "{name} turns {age}", "de": "{name} wird {age}"}


def _lang(language: str) -> str:
    return "de" if language.lower().startswith("de") else "en"


def uses_12h(language: str) -> bool:
    """English outside the UK and Commonwealth habits reads "5:05 PM"."""
    lang = language.lower()
    return lang in ("en", "en-us")


def day_label(day: date, language: str) -> str:
    """'Tuesday, December 15' or 'Dienstag, 15. Dezember'."""
    lang = _lang(language)
    weekday, month = _WEEKDAYS[lang][day.weekday()], _MONTHS[lang][day.month - 1]
    if lang == "de":
        return f"{weekday}, {day.day}. {month}"
    if language.lower() == "en-gb":
        return f"{weekday} {day.day} {month}"
    return f"{weekday}, {month} {day.day}"


def short_day_label(day: date, today: date, language: str) -> str:
    """A day of the coming week: 'Today', 'Tomorrow', then 'Sat 12/19' or 'Sa 19.12.'."""
    lang = _lang(language)
    if day == today:
        return LABELS[lang]["today"]
    if day == today + timedelta(days=1):
        return LABELS[lang]["tomorrow"]
    weekday = _WEEKDAYS[lang][day.weekday()]
    if lang == "de":
        return f"{weekday[:2]} {day.day}.{day.month}."
    if language.lower() == "en-gb":
        return f"{weekday[:3]} {day.day}/{day.month}"
    return f"{weekday[:3]} {day.month}/{day.day}"


def clock(value: time, language: str) -> str:
    """A time of day as the household reads it."""
    if uses_12h(language):
        hour = value.hour % 12 or 12
        return f"{hour}:{value.minute:02d} {'AM' if value.hour < 12 else 'PM'}"
    return f"{value.hour:02d}:{value.minute:02d}"


def _color(member: Mapping[str, Any], index: int) -> str:
    color = member.get("color")
    return color if isinstance(color, str) and color else PALETTE[index % len(PALETTE)]


def _quantity(item: Mapping[str, Any]) -> str:
    quantity, unit = item.get("quantity"), item.get("unit") or ""
    if quantity is None:
        return unit
    number = int(quantity) if float(quantity).is_integer() else quantity
    return f"{number} {unit}".strip()


def _item(item: Mapping[str, Any], index: Mapping[str, int]) -> dict[str, Any]:
    shown: dict[str, Any] = {
        "id": item["id"],
        "s": item["name"],
        "q": _quantity(item),
        # where it is in the shop: an index into "ai"
        "g": aisles.index(aisles.aisle_of(item)),
    }
    if picture := icon(item["name"]):
        shown["e"] = picture
    # who put it on the list, left out when nobody said
    if (by := index.get(item.get("added_by") or "")) is not None:
        shown["b"] = by
    return shown


def _events(
    household: Household,
    members: list[dict[str, Any]],
    index: Mapping[str, int],
    day: date,
    language: str,
) -> list[dict[str, Any]]:
    """One day's events: all-day first, then by start."""
    tz = household.tz
    start = datetime.combine(day, time(), tzinfo=tz)
    end = start + timedelta(days=1)
    entries: list[tuple[tuple[bool, str], dict[str, Any]]] = []
    for occurrence in agenda.expand(household.records("events"), start, end, tz):
        event = occurrence.event
        who = [index[m] for m in event["participants"] or [] if m in index]
        color = event["color"] or (_color(members[who[0]], who[0]) if who else None)
        starts = occurrence.start
        if isinstance(starts, datetime):
            local = starts.astimezone(tz)
            # an event that began the day before runs "all day" as far as this day is concerned
            label = clock(local.time(), language) if local.date() == day else ""
            sort = (bool(label), local.isoformat())
        else:
            label, sort = "", (False, "")
        entry = {"t": label, "s": event["summary"], "c": color or "", "w": who}
        if span := _span(occurrence.start, occurrence.end, start, end):
            entry["g"] = span
        if editable_event(event) and _starts_on(occurrence.start, day, tz):
            # a display may change it: what it needs to show the event's form filled in
            entry["id"] = event["id"]
            entry["at"] = (
                starts.astimezone(tz).strftime("%H:%M") if isinstance(starts, datetime) else ""
            )
        entries.append((sort, entry))
    for item in external_today(household, start, end):
        entry = {"t": "", "s": item["s"], "c": "", "w": []}
        sort = (False, "")
        if "T" in item["start"]:
            begins = datetime.fromisoformat(item["start"])
            local = begins.astimezone(tz)
            entry["t"] = clock(local.time(), language) if local.date() == day else ""
            sort = (bool(entry["t"]), local.isoformat())
            if span := _span(begins, datetime.fromisoformat(item["end"]), start, end):
                entry["g"] = span
        entries.append((sort, entry))
    entries.sort(key=lambda e: e[0])
    return [item for _sort, item in entries]


def _chosen(icon: str | None, colors: Mapping[str, str]) -> tuple[str, str] | None:
    """The (emoji, color) of a picture chosen in the app, if a display can draw it.

    Not every keyboard leaves out the variation selector that asks for the
    colored form ("🗑️"); the display's font has the one form only.
    """
    emoji = (icon or "").strip().replace("\ufe0f", "")
    color = colors.get(emoji)
    return (emoji, color) if color else None


def _meal(meal: Mapping[str, Any], index: Mapping[str, int]) -> dict[str, Any]:
    """A meal for a display: slot, title, who cooks, and how many ingredients it has.

    Only the number: a display puts them on a list with one tap, and the
    ingredients themselves stay out of the sensor that every HA user can read.
    """
    return {
        "id": meal["id"],
        "s": meals.slot(meal),
        "t": meal["title"],
        "c": index.get(meal["cook"] or "", -1),
        "z": len(meals.ingredients(meal)),
    }


def _reward(reward: Mapping[str, Any]) -> dict[str, Any]:
    """A reward for a display: title, cost, and its picture if the display can draw it."""
    entry: dict[str, Any] = {"id": reward["id"], "t": reward["title"], "c": reward["cost"]}
    if found := reward_picture(reward.get("icon")):
        entry["e"], entry["k"] = found
    return entry


def task_picture(title: str, icon: str | None = None) -> tuple[str, str] | None:
    """The (emoji, color) for a chore: the picture chosen for it, else one that fits the title.

    A chosen picture the display cannot draw counts as none chosen.
    """
    if chosen := _chosen(icon, _TASK_COLORS):
        return chosen
    words = _WORD.findall(title.casefold())
    for emoji, color, keys in TASK_PICTURES:
        for key in keys.split():
            if key.endswith("*"):
                if any(word.startswith(key[:-1]) for word in words):
                    return emoji, color
            elif key in words:
                return emoji, color
    return None


def reward_picture(icon: str | None) -> tuple[str, str] | None:
    """The (emoji, color) chosen for a reward, if a display can draw it."""
    return _chosen(icon, _REWARD_COLORS)


def icon(name: str) -> str:
    """The picture for a shopping item, or "" if there is none for that name."""
    return _ICONS.get(name.strip().casefold(), "")


def _span(
    begins: date | datetime, ends: date | datetime, start: datetime, end: datetime
) -> list[int] | None:
    """The minutes after midnight a timed event takes on the day ``[start, end)``.

    For a display's time grid: ``[from, to]`` on the clock of the household (an
    event that began the day before starts at 0, one that goes on past midnight
    ends at 1440). None for an all-day event, and for one that takes the whole day.
    """
    if not isinstance(begins, datetime) or not isinstance(ends, datetime):
        return None
    first, last = max(begins, start), min(max(ends, begins), end)
    if first <= start and last >= end:
        return None
    tz = start.tzinfo
    # the same tzinfo on both sides: the difference on the wall clock (a day is 1440)
    since = int((first.astimezone(tz) - start).total_seconds()) // 60
    until = 1440 if last >= end else int((last.astimezone(tz) - start).total_seconds()) // 60
    return [since, max(since, until)]


def editable_event(event: Mapping[str, Any]) -> bool:
    """Whether a display may change an event: Hubbub's own, one that does not repeat."""
    return not event.get("rrule") and not event.get("recurrence_of")


def editable_task(task: Mapping[str, Any]) -> bool:
    """Whether a display may change a task: one that does not repeat."""
    return not task.get("repeat")


def _starts_on(start: date | datetime, day: date, tz: Any) -> bool:
    if isinstance(start, datetime):
        return start.astimezone(tz).date() == day
    return start == day


def overview(
    household: Household,
    now: datetime,
    language: str = "en",
    unlock: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Today for a display: events, meals, notes, members with points, tasks, shopping.

    ``unlock`` is what ``Displays`` has for PIN entry at a display: the number
    for the next try (``nonce``) and how the last tries went (``results``).
    """
    lang = _lang(language)
    tz = household.tz
    day = now.astimezone(tz).date()
    start = datetime.combine(day, time(), tzinfo=tz)
    end = start + timedelta(days=1)
    today = day.isoformat()

    members = sorted(
        household.records("members"), key=lambda m: (m["kind"] != "adult", m["name"].casefold())
    )
    index = {m["id"]: i for i, m in enumerate(members)}

    events = _events(household, members, index, day, language)

    # ---- open tasks, with the members they are open for
    tasks = []
    for task in household.records("tasks"):
        if task["done"] or (task["due"] is not None and task["due"] > today):
            continue
        open_for = [index[m["id"]] for m in members if responsible(task, m["id"])]
        if not open_for:
            continue
        entry = {
            "id": task["id"],
            "s": task["title"],
            "d": task["due"] or "",
            "p": task["points"] or 0,
            "r": 1 if task["needs_approval"] else 0,
            "o": 1 if task["due"] is not None and task["due"] < today else 0,
            "f": open_for,
        }
        if picture := task_picture(task["title"], task.get("icon")):
            entry["e"], entry["k"] = picture
        if editable_task(task):
            # for whom it is (open_for is everyone when it is for nobody in particular)
            entry["x"] = [index[m] for m in task["assignees"] or [] if m in index]
            if task["due"]:
                entry["dl"] = short_day_label(date.fromisoformat(task["due"]), day, language)
        tasks.append(entry)
    tasks.sort(key=lambda t: (t["d"] == "", t["d"], t["s"].casefold()))

    # ---- shopping: unchecked items, list by list, in the order one walks through the shop
    lists = []
    items_left = MAX_ITEMS
    by_list: dict[str, list[dict[str, Any]]] = {}
    for item in household.records("shopping_items"):
        if not item["checked"]:
            by_list.setdefault(item["list_id"], []).append(item)
    shopping_lists = sorted(
        household.records("shopping_lists"), key=lambda s: (s["position"] or 0, s["name"])
    )
    for shopping_list in shopping_lists:
        items = sorted(
            by_list.get(shopping_list["id"], []),
            key=lambda i: (aisles.index(aisles.aisle_of(i)), i["position"] or 0, i["created_at"]),
        )
        if not items or items_left <= 0:
            continue
        lists.append(
            {
                "id": shopping_list["id"],
                "n": shopping_list["name"],
                "i": [_item(i, index) for i in items[:items_left]],
            }
        )
        items_left -= len(lists[-1]["i"])

    birthdays = [
        _TURNS[lang].format(name=member["name"], age=age)
        for member, _day, age in agenda.birthdays(members, start, end, tz)
    ]

    # ---- the week: today and the days after it, each with its events and birthdays
    week = []
    for offset in range(WEEK_DAYS):
        that = day + timedelta(days=offset)
        begins = start + timedelta(days=offset)
        on_day = events if offset == 0 else _events(household, members, index, that, language)
        week.append(
            {
                "l": short_day_label(that, day, language),
                "d": that.isoformat(),
                # who takes part (for the time grid), left out when nobody in particular
                "e": [
                    {k: v for k, v in e.items() if k != "w" or e["w"] or "id" in e}
                    for e in on_day[:MAX_DAY_EVENTS]
                ],
                "more": max(0, len(on_day) - MAX_DAY_EVENTS),
                "ml": [_meal(m, index) for m in meals.on_day(household, that)[:MAX_DAY_MEALS]],
                "b": [
                    _TURNS[lang].format(name=member["name"], age=age)
                    for member, _day, age in agenda.birthdays(
                        members, begins, begins + timedelta(days=1), tz
                    )
                ],
            }
        )
    data: dict[str, Any] = {
        "v": FORMAT,
        "date": today,
        "day": day_label(day, language),
        "h12": uses_12h(language),
        "l": LABELS[lang],
        "m": [
            {
                "id": m["id"],
                "n": m["name"],
                "c": _color(m, i),
                "a": m["kind"] == "adult",
                "p": household.balance(m["id"]),
                # promised to wishes that await a decision
                "q": household.reserved(m["id"]),
                "o": sum(1 for t in tasks if i in t["f"]),
            }
            for i, m in enumerate(members)
        ],
        "e": events[:MAX_EVENTS],
        "more": max(0, len(events) - MAX_EVENTS),
        "b": birthdays,
        "ml": [_meal(m, index) for m in meals.on_day(household, day)],
        "n": [
            {"id": n["id"], "t": n["text"][:200], "c": n["color"] or ""}
            for n in meals.notes_on(household, day)[:MAX_NOTES]
        ],
        "t": tasks[:MAX_TASKS],
        "sl": lists,
        # the groups of the shopping lists, in the order of the shop
        "ai": [a.name(lang) for a in aisles.ORDER],
        "w": week,
    }
    # Rewards, cheapest first, and the wishes that wait for an adult.
    rewards = sorted(
        (r for r in household.records("rewards") if r["active"] is not False),
        key=lambda r: (r["cost"], r["title"].casefold()),
    )[:MAX_REWARDS]
    data["rw"] = [_reward(r) for r in rewards]
    data["rq"] = [
        {
            "id": r["id"],
            "r": r["reward_id"],
            "m": index[r["member_id"]],
            "t": reward["title"] if (reward := household.get("rewards", r["reward_id"])) else "",
            "c": r["cost"] or 0,
            **(
                {"e": picture[0], "k": picture[1]}
                if reward and (picture := reward_picture(reward.get("icon")))
                else {}
            ),
        }
        for r in sorted(household.records("redemptions"), key=lambda r: r["created_at"])
        if r["status"] == "requested" and r["member_id"] in index
    ][:MAX_REQUESTS]
    # What else a display may offer to add, and what it needs for an adult's PIN: the
    # number for the next try, per adult with a PIN the salt and rounds of the stored
    # hash (not the hash), and how the last tries went.
    data["kb"] = lang
    data["can"] = list(CAN_ADD)
    data["nc"] = list(NOTE_COLORS)
    adults = []
    for i, member in enumerate(members):
        if member["kind"] == "adult" and (found := pin.pin_parameters(member.get("pin_hash"))):
            adults.append({"m": i, "s": found[0], "i": found[1]})
    data["pin"] = {
        "n": (unlock or {}).get("nonce", ""),
        "a": adults,
        "r": dict((unlock or {}).get("results", {})),
    }
    if shopping_lists:
        # Where a display may add items (every list, also the empty ones) and what
        # it offers to tap. Without a shopping list there is nowhere to add to.
        data["add"] = {
            "l": [{"id": s["id"], "n": s["name"]} for s in shopping_lists],
            "q": [
                [emoji, de if lang == "de" else en, color] for emoji, en, de, color in QUICK_ITEMS
            ],
            "kb": lang,
        }
    return data


def encode(data: Mapping[str, Any]) -> str:
    """The compact JSON a display parses."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def complete_op(
    task_id: str, member_id: str, due: str | None, op_id: str, record_id: str
) -> dict[str, Any]:
    """A display's "done" for one task, as an ordinary operation."""
    return {
        "id": op_id,
        "type": "put",
        "collection": "completions",
        "record_id": record_id,
        "fields": {"task_id": task_id, "member_id": member_id, "due": due or None},
    }


def check_op(item_id: str, op_id: str) -> dict[str, Any]:
    """A display ticking off a shopping item."""
    return {
        "id": op_id,
        "type": "put",
        "collection": "shopping_items",
        "record_id": item_id,
        "fields": {"checked": True},
    }


def add_item_op(
    household: Household,
    list_id: str,
    name: str,
    op_id: str,
    record_id: str,
    max_len: int = MAX_ITEM_NAME,
) -> dict[str, Any]:
    """A display (or the wall) putting something on a shopping list.

    Tapping the banana twice must not put bananas on the list twice: an item
    of that name that is still to buy is left alone (``already_there``), one
    that was bought is put back instead of added again (and then names who
    put it back, see ``rules.ShoppingItemRules``).
    """
    name = " ".join(name.split())
    if not name or len(name) > max_len:
        raise RequestError("invalid:name")
    items = [i for i in household.records("shopping_items") if i["list_id"] == list_id]
    # the same name, however it was typed elsewhere ("Milk ", "milk")
    same = [i for i in items if " ".join(i["name"].split()).casefold() == name.casefold()]
    if any(not item["checked"] for item in same):
        raise RequestError("already_there")
    # at the end of the list, also what comes back
    position = max((i["position"] or 0 for i in items), default=0) + 1
    if same:
        return {
            "id": op_id,
            "type": "put",
            "collection": "shopping_items",
            "record_id": same[0]["id"],
            "fields": {"checked": False, "position": position},
        }
    return {
        "id": op_id,
        "type": "put",
        "collection": "shopping_items",
        "record_id": record_id,
        "fields": {"list_id": list_id, "name": name, "checked": False, "position": position},
    }


def ingredients_ops(household: Household, meal_id: str, list_id: str) -> list[dict[str, Any]]:
    """A display putting a meal's ingredients on a shopping list (none of them twice)."""
    meal = household.get("meals", meal_id)
    if meal is None:
        raise RequestError("invalid:meal")
    if household.get("shopping_lists", list_id) is None:
        raise RequestError("invalid:list")
    ops, _skipped = meals.shopping_ops(household, meal, list_id)
    if not ops:
        raise RequestError("already_there")
    return ops


def wish_op(reward_id: str, member_id: str, op_id: str, record_id: str) -> dict[str, Any]:
    """A child at a display asking for a reward (an adult decides later)."""
    return {
        "id": op_id,
        "type": "put",
        "collection": "redemptions",
        "record_id": record_id,
        "fields": {"reward_id": reward_id, "member_id": member_id},
    }


def decide_op(household: Household, redemption_id: str, answer: str, op_id: str) -> dict[str, Any]:
    """An adult at a display granting or declining a wish."""
    if answer not in ("approved", "rejected"):
        raise RequestError("invalid:status")
    if household.get("redemptions", redemption_id) is None:
        raise RequestError("invalid:redemption")
    return {
        "id": op_id,
        "type": "put",
        "collection": "redemptions",
        "record_id": redemption_id,
        "fields": {"status": answer},
    }


def edit_item_op(household: Household, item_id: str, name: str, op_id: str) -> dict[str, Any]:
    """A display renaming a shopping item, or deleting it (no name)."""
    item = household.get("shopping_items", item_id)
    if item is None:
        raise RequestError("invalid:item")
    if not name.strip():
        return {"id": op_id, "type": "delete", "collection": "shopping_items", "record_id": item_id}
    name = " ".join(name.split())
    if len(name) > MAX_ITEM_NAME:
        raise RequestError("invalid:name")
    for other in household.records("shopping_items"):
        if (
            other["id"] != item_id
            and other["list_id"] == item["list_id"]
            and not other["checked"]
            and " ".join(other["name"].split()).casefold() == name.casefold()
        ):
            raise RequestError("already_there")
    return {
        "id": op_id,
        "type": "put",
        "collection": "shopping_items",
        "record_id": item_id,
        "fields": {"name": name},
    }


def edit_note_op(
    household: Household, note_id: str, text: str, color: str, op_id: str
) -> dict[str, Any]:
    """A display changing a note's text and color, or deleting it (no text)."""
    if household.get("notes", note_id) is None:
        raise RequestError("invalid:note")
    if not text.strip():
        return {"id": op_id, "type": "delete", "collection": "notes", "record_id": note_id}
    fields: dict[str, Any] = {"text": _title(text, MAX_NOTE_TEXT, "text")}
    if color:
        if color not in NOTE_COLORS:
            raise RequestError("invalid:color")
        fields["color"] = color
    return {
        "id": op_id,
        "type": "put",
        "collection": "notes",
        "record_id": note_id,
        "fields": fields,
    }


def edit_task_op(
    household: Household, task_id: str, title: str, members: str, due: str, op_id: str
) -> dict[str, Any]:
    """An adult at a display changing a task that does not repeat, or deleting it.

    As when adding: the title, for whom and the day; points, approval and the
    rest stay as they are.
    """
    task = household.get("tasks", task_id)
    if task is None or not editable_task(task):
        raise RequestError("invalid:task")
    if not title.strip():
        return {"id": op_id, "type": "delete", "collection": "tasks", "record_id": task_id}
    assignees = _members(household, members)
    fields: dict[str, Any] = {
        "title": _title(title, MAX_TITLE, "title"),
        "assignees": assignees,
        "assignment": "fixed" if assignees else "open",
        # a day it already had stays possible, even long past
        "due": (due if due == task["due"] else _day(household, due, "due").isoformat())
        if due
        else None,
    }
    return {
        "id": op_id,
        "type": "put",
        "collection": "tasks",
        "record_id": task_id,
        "fields": fields,
    }


def edit_event_op(
    household: Household,
    event_id: str,
    title: str,
    day: str,
    at: str,
    members: str,
    op_id: str,
) -> dict[str, Any]:
    """An adult at a display changing one of Hubbub's own events, or deleting it.

    It keeps its length: a timed event its hours and minutes, an all-day one
    its days. Changed from one kind to the other it lasts an hour or a day.
    """
    event = household.get("events", event_id)
    if event is None or not editable_event(event):
        raise RequestError("invalid:event")
    if not title.strip():
        return {"id": op_id, "type": "delete", "collection": "events", "record_id": event_id}
    on = _day(household, day, "date")
    start, end = agenda.parse_when(event["start"]), agenda.parse_when(event["end"])
    timed = isinstance(start, datetime) and isinstance(end, datetime)
    fields: dict[str, Any] = {
        "summary": _title(title, MAX_TITLE, "title"),
        "participants": _members(household, members),
    }
    if at:
        if not _CLOCK.fullmatch(at):
            raise RequestError("invalid:time")
        length = end - start if timed and end > start else timedelta(hours=1)
        begins = datetime.combine(on, time.fromisoformat(at))
        fields["start"] = begins.isoformat(timespec="seconds")
        fields["end"] = (begins + length).isoformat(timespec="seconds")
        fields["tz"] = None  # the times are the household's, as the display shows them
    else:
        days = (end - start).days if not timed and end > start else 1
        fields["start"] = on.isoformat()
        fields["end"] = (on + timedelta(days=max(1, days))).isoformat()
    return {
        "id": op_id,
        "type": "put",
        "collection": "events",
        "record_id": event_id,
        "fields": fields,
    }


def _title(text: str, limit: int, field: str) -> str:
    """What was typed on a display, tidied: one line, no stray spaces."""
    text = " ".join(text.split())
    if not text or len(text) > limit:
        raise RequestError(f"invalid:{field}")
    return text


def _members(household: Household, text: str) -> list[str]:
    """Member IDs from "id,id": every one must exist, none twice."""
    ids = [part for part in text.split(",") if part]
    if len(ids) > 20 or len(set(ids)) != len(ids):
        raise RequestError("invalid:members")
    if any(household.get("members", member_id) is None for member_id in ids):
        raise RequestError("invalid:members")
    return ids


def _day(household: Household, text: str, field: str) -> date:
    """A day a display may plan for: today up to ``MAX_DAYS_AHEAD`` days from now."""
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise RequestError(f"invalid:{field}") from None
    today = household.today()
    # yesterday too: the display may still show the day that just ended
    if not today - timedelta(days=1) <= day <= today + timedelta(days=MAX_DAYS_AHEAD):
        raise RequestError(f"invalid:{field}")
    return day


def _meal_fields(
    household: Household, title: str, day: str, slot: str, cook: str
) -> dict[str, Any]:
    """A meal as planned on a display: its title, day, which meal of it and who cooks."""
    if slot not in meals.SLOTS:
        raise RequestError("invalid:slot")
    if cook and household.get("members", cook) is None:
        raise RequestError("invalid:cook")
    return {
        "title": _title(title, MAX_TITLE, "title"),
        "date": _day(household, day, "date").isoformat(),
        "slot": slot,
        "cook": cook or None,
    }


def add_meal_op(
    household: Household,
    title: str,
    day: str,
    slot: str,
    cook: str,
    op_id: str,
    record_id: str,
) -> dict[str, Any]:
    """A meal planned on a display by an adult; its ingredients are added in the app."""
    return {
        "id": op_id,
        "type": "put",
        "collection": "meals",
        "record_id": record_id,
        "fields": _meal_fields(household, title, day, slot, cook),
    }


def edit_meal_op(
    household: Household,
    meal_id: str,
    title: str,
    day: str,
    slot: str,
    cook: str,
    op_id: str,
) -> dict[str, Any]:
    """An adult at a display changing a meal, or deleting it (no title).

    The ingredients, notes and recipe link stay as they are.
    """
    if household.get("meals", meal_id) is None:
        raise RequestError("invalid:meal")
    if not title.strip():
        return {"id": op_id, "type": "delete", "collection": "meals", "record_id": meal_id}
    return {
        "id": op_id,
        "type": "put",
        "collection": "meals",
        "record_id": meal_id,
        "fields": _meal_fields(household, title, day, slot, cook),
    }


def add_note_op(
    household: Household, text: str, color: str, op_id: str, record_id: str
) -> dict[str, Any]:
    """A display pinning a note: a line of text in one of the app's colors."""
    text = _title(text, MAX_NOTE_TEXT, "text")
    if color and color not in NOTE_COLORS:
        raise RequestError("invalid:color")
    position = max((n["position"] or 0 for n in household.records("notes")), default=0) + 1
    return {
        "id": op_id,
        "type": "put",
        "collection": "notes",
        "record_id": record_id,
        "fields": {"text": text, "color": color or NOTE_COLORS[0], "position": position},
    }


def add_task_op(
    household: Household, title: str, members: str, due: str, op_id: str, record_id: str
) -> dict[str, Any]:
    """A task typed on a display by an adult: a title, for whom, and perhaps a day.

    Nothing else: no points, no approval, no repeat. Those are set in the app.
    For nobody in particular it is open to everyone.
    """
    assignees = _members(household, members)
    fields: dict[str, Any] = {
        "title": _title(title, MAX_TITLE, "title"),
        "assignees": assignees,
        "assignment": "fixed" if assignees else "open",
    }
    if due:
        fields["due"] = _day(household, due, "due").isoformat()
    return {
        "id": op_id,
        "type": "put",
        "collection": "tasks",
        "record_id": record_id,
        "fields": fields,
    }


def add_event_op(
    household: Household,
    title: str,
    day: str,
    at: str,
    members: str,
    op_id: str,
    record_id: str,
) -> dict[str, Any]:
    """An event typed on a display by an adult: all day, or an hour from ``at``."""
    on = _day(household, day, "date")
    fields: dict[str, Any] = {
        "summary": _title(title, MAX_TITLE, "title"),
        "participants": _members(household, members),
    }
    if at:
        # "HH:MM" only: Python would also take "24:00" (as midnight) and "0805"
        if not _CLOCK.fullmatch(at):
            raise RequestError("invalid:time")
        begins = datetime.combine(on, time.fromisoformat(at))
        fields["start"] = begins.isoformat(timespec="seconds")
        fields["end"] = (begins + timedelta(hours=1)).isoformat(timespec="seconds")
    else:
        fields["start"] = on.isoformat()
        fields["end"] = (on + timedelta(days=1)).isoformat()
    return {
        "id": op_id,
        "type": "put",
        "collection": "events",
        "record_id": record_id,
        "fields": fields,
    }

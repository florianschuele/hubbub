# The Hof: the garden, season by season

The Hof is a part of Hubbub a household switches on: a plan of what to sow,
plant and harvest when, and a diary of what was done and brought in. It is
off until an admin turns it on, and then it is a tab in the panel and in the
phone app.

This is the first stage. It knows crops, their steps through the year and
the jobs around the beds. Beds, plots, animals and a site plan come later;
a plan that already has them can be imported now (see below).

## Switching it on

In the Hubbub panel, an admin opens the **Hof** tab and chooses *Switch on*.
Every phone and every open panel gets the tab within a moment; nothing has
to be installed or paired again. *Switch the Hof off* at the bottom of the
tab takes it away for everyone. The plan and the diary are kept, and are
there again when it is switched back on.

## The plan

A plan is one **season**: a year with its **crops**. A crop has **steps**,
each with a window in which it can be done:

| Kind | |
|---|---|
| Indoors | Sowing and raising in the house. |
| Outdoors | Sowing, setting and planting in the bed. |
| Harvest | The harvest window. |
| Around the beds | Anything else that has its time: covering the meadow, ordering seed, mulching. These can also stand alone, without a crop. |

The quickest way to a plan is a file: see [hof-file.md](hof-file.md) for
how a plan you already have becomes one. Without a file, *Start empty* and
add crops and their steps by hand (**Year → + Crop**, then *+ Step*).

## What is due

Nothing about what is due is stored, and nothing is written to the calendar
or to the tasks. Every time the tab is opened, Hubbub works it out from the
plan and today's date. So a plan can change at any time:

- **Change times** on a crop moves a step a week at a time, or opens it to
  change its days.
- **Leave out this year** takes a crop's steps away everywhere, and *Take
  back in* brings them back.
- **Is spring late?** (under *Year*) moves everything that starts before
  July by one or two weeks.
- **Last frost** (tap the season's name): steps marked *only after the last
  frost* wait for the day after it.

**Now** shows what is open in this half of the month, with a small bar for
how much of each window is gone, what is ready to harvest, and what comes
next. A step whose window passed without a tick is asked about once, for
five weeks: *Done* or *Leave out*. Nothing piles up.

A job that comes with things to buy (seed, fleece) offers to put them on a
shopping list; what is already on the list is skipped.

## The diary

What is stored is what happened:

- a **tick** on a step (tap it again under *done in the last two weeks* to
  take it back),
- a **harvest**: a crop, an amount and a unit, set against what the plan
  expected,
- a **note**, with or without a crop.

Notes that came with the plan are listed under *About the plan*.

## Next year

Tap the season's name: *Copy the plan to 2028* makes a new season with the
same crops and windows and an empty diary. Seasons stay side by side; the
tab shows this year's.

## Who may do what

- Everyone in the household sees the plan and the diary, children too.
- Everyone ticks steps off, notes harvests and writes notes, and takes back
  what they noted themselves.
- The plan is an adult's: only adults import and export, add, change,
  leave out and delete crops, steps and seasons, and take back what someone
  else noted.
- The wall tablet and the ESP32 display do not show the Hof yet.

Like all of Hubbub's data, the Hof is stored in Home Assistant and is part
of its backup. Phones get it through the same gateway and the same rules as
the rest (see [security-model.md](security-model.md#the-hof)).

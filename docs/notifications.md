# Notifications

Hubbub sends notifications to paired phones with Web Push, the standard that
every current browser supports. No app store app, no Firebase account and no
Home Assistant companion app are needed.

## What phones get

| Topic | When | On the phone |
|---|---|---|
| Event reminders | as set on the event ("30 minutes before", "1 day before" …) | the event, when, where, who |
| Morning summary | every day at 07:00 (adjustable) | the family's day, your open tasks, birthdays |
| Open tasks | every day at 18:00 (adjustable) | what is still open for you, with a **Done** button |
| Requests from children | when a child checks off a chore that needs approval or asks for a reward | tap to open it in Hubbub and approve |
| Answers to wishes (children's devices) | when a parent approves or declines a reward the child asked for | the reward, and whether it is a yes |
| New items on a shopping list | half a minute after somebody else added the last one | the list, who added, and the items |
| Messages | whenever an automation calls `hubbub.notify` | the message |

- Reminders of all-day events count from 09:00 on their day: "1 day before"
  arrives at 09:00 the day before.
- A reminder goes to the adults taking part in the event. If no adult takes
  part (for example, a child's swimming lesson), it goes to every adult. The
  children taking part get it too, on their own devices.
- A child's phone or tablet gets only the child's own things: reminders of
  events the child takes part in, the child's open tasks in the evening (with
  **Done**), and the answers to the child's own wishes. Never requests to
  approve, never the morning summary (it tells the whole family's day), never
  other members' events or tasks. On a child's device, the *Requests from
  children* switch is called *Answers to my wishes*.
- **Done** on a child's device ticks the chore off as the child: if it needs
  approval, it waits for a parent, and the parents get the request.
- **Done** works right from the notification on Android and desktop
  browsers. Safari on iPhone does not show buttons; tapping the notification
  opens Hubbub where the task or request is.
- Requests are approved in the app, not from the notification: a button on
  the lock screen would let a child with a parent's phone approve their own
  request.
- The morning summary is skipped on days with nothing in it.
- New shopping items go to the adults, not to whoever added them. Items added
  one after the other come as one notification; what was ticked off or
  removed in that half minute is left out. Items that Hubbub takes from
  another list in Home Assistant (see [shopping.md](shopping.md)) are told to
  every adult. The switch shows up in the app once Home Assistant runs a
  Hubbub version that sends these.

## Turning it on

1. Remote access has to be on (see [remote-access.md](remote-access.md)). The
   kill switch silences phones in both directions: while it is off, nothing is
   sent.
2. On the phone, tap your initials at the top right. Under **Notifications**
   turn on *Notifications on this phone* and allow them when the browser
   asks. Choose the topics you want.
3. In the Hubbub panel, **Devices** shows *Notifications: On* for that phone.
   **Send test** sends a test notification.

The times for the morning summary and the open tasks are set in the panel under
**Devices → Notifications**. Leave a time empty to switch that notification off
for everyone.

### iPhone and iPad

Web Push works on iOS and iPadOS 16.4 and newer, and only for web apps on the
home screen:

1. Open the app in Safari, tap **Share → Add to Home Screen**.
2. Open Hubbub from the home screen (pair there if you have not yet).
3. Tap your initials at the top right, turn it on under **Notifications**,
   and allow notifications.

Notifications then also appear on the lock screen and in Focus settings like
those of any other app.

### Android

Works in Chrome and Firefox (browsers built on them should work too).
Installing the app to the home screen is recommended but not required. If notifications do not arrive,
check that battery optimisation does not restrict the browser.

## For automations

The **`hubbub.notify`** action sends a message to the family's phones:

```yaml
action: hubbub.notify
data:
  title: Kitchen
  message: Dinner is ready!
  members: [Anna]   # optional, names or IDs; default: all adults
  view: shopping    # optional: what the app shows when the message is tapped
```

It returns how many phones got the message (`sent`). A child's device gets a
message only when the child is named in `members`. **`hubbub.send_digest`**
sends the morning summary right away, to adults only.

Hubbub also fires events that work without any phone, for example to announce
a reminder on a speaker or to notify through the companion app:

| Event | Data |
|---|---|
| `hubbub_event_reminder` | `event_id`, `summary`, `start`, `all_day`, `location`, `minutes_before`, `participants`, `participant_names` |
| `hubbub_task_overdue` | `task_id`, `title`, `due`, `assignees`, `assignee_names` (fired at midnight for tasks that were due the day before) |

```yaml
triggers:
  - trigger: event
    event_type: hubbub_event_reminder
actions:
  - action: tts.speak
    target:
      entity_id: tts.home_assistant_cloud
    data:
      media_player_entity_id: media_player.kitchen
      message: "{{ trigger.event.data.summary }} in {{ trigger.event.data.minutes_before }} minutes"
```

Each member also has a to-do list with their tasks (`todo.hubbub_tasks_anna`).
Checking an item off completes the task for that member; new items become
tasks for them.

## How it works, and what others can see

- The phone subscribes with its browser's push service (Google for Chrome,
  Apple for Safari, Mozilla for Firefox, Microsoft for Edge) and sends the
  subscription to Hubbub through the signed gateway.
- Home Assistant encrypts every message for that phone (RFC 8291) and hands
  it to the push service, which forwards it. The push service sees when and how
  much, but not what. This is the only connection Hubbub makes to the internet
  on its own.
- Messages are small and structured ("reminder for event X at 19:00"); the
  phone turns them into words in its own language.
- Hubbub identifies itself to push services with its own key (VAPID, RFC 8292),
  created on first use and kept in Home Assistant's storage. The contact it
  gives them is the project's address, never yours.
- Subscriptions are accepted only for the push services listed above, so a
  phone cannot make Home Assistant send requests anywhere else.
- When a push service says a subscription is gone, Hubbub forgets it; the
  phone subscribes again the next time the app is opened. After ten failed
  deliveries in a row a phone is skipped until it subscribes again.
- **Done** is an ordinary signed request from the phone, checked like
  everything else it sends. The phone sends it only for a chore its own copy
  of the data shows as open for its member on that date, so a forged
  notification cannot make it check off anything else.
- A revoked phone loses its subscription immediately.

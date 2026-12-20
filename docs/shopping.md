# Shopping lists in the order of the shop

What is left to buy comes in the order one walks through a supermarket,
under a heading per group, in the app, the panel, on the wall, the dashboard
card and ESP32 displays:

1. 🍎 Fruit & vegetables
2. 🍞 Bread
3. 🥫 Dry food & cans: pasta, rice, flour, tins, sauces, coffee
4. 🧃 Drinks: water, juice, lemonade, beer
5. 🧊 Frozen
6. 🥩 Meat, cheese & sausage (and fish)
7. 🥛 Milk products: milk, butter, yoghurt, cream, eggs
8. 🧻 Household: toilet paper, washing up, soap, toothpaste
9. 🍫 Snacks & sweets
10. 🍷 Wine & spirits
11. 🛒 Other: whatever Hubbub has no group for

Within a group, items keep the order they were added in. What is in the
cart comes last.

## How Hubbub knows the group

By the words of the name, in English and German, with plurals and compound
words: "Bananen", "Vollkornbrot" and "Hafermilch" find their group, "Reis"
is not "Eis", and "Orangensaft" or "orange juice" is a drink, not fruit (the
last word decides). "TK", "Tiefkühl" and "frozen" make anything frozen;
"Dosen", "canned" and "tinned" make it a can. The words are in
`custom_components/hubbub/domain/aisles.json`, one list for Hubbub and the
app.

## When Hubbub got it wrong

- **App and panel**: tap the picture next to the item and pick the group.
- **Wall**: hold the item; the sheet that renames it has the groups too.

The choice is kept with the item (in its `category`). Picking the group the
name has anyway clears it again, so a renamed item finds its new group.

The order is the same for every list and every shop. Home Assistant's own
to-do list (`todo.hubbub_<list>`) keeps the order items were added in, as it
lets you drag them.

## Alexa and other voice assistants

A shopping list can take its items from another to-do list in Home
Assistant: say "Alexa, put milk on the shopping list", and the milk lands on
the Hubbub list. It works with every to-do list Home Assistant shows whose
items can be removed: Alexa's lists, Bring!, Google Tasks, Todoist, Home
Assistant's own shopping list.

1. Add the to-do list to Home Assistant. For Alexa that is the **Alexa
   Devices** integration (*Settings → Devices & services → Add integration*);
   it signs in with your Amazon account and needs two-step verification with
   an authenticator app (codes by text message do not work). Your Alexa
   lists then show up as `todo.` entities: the shopping list, the to-do list
   and your own lists.
2. In the Hubbub panel, as an admin, open **Shopping**, pick the list and
   choose under **Take items from** which to-do list feeds it.

It goes one way: an item is put on the Hubbub list and then removed from the
other list, which stays empty. Asked what is on the shopping list, Alexa
therefore finds nothing; Hubbub is where the list lives. Each to-do list
feeds one shopping list (Alexa's shopping list the supermarket list, an Alexa
list "Drugstore" the drugstore list, for example).

- Names get a capital first letter ("milch" becomes "Milch") and find their
  group in the shop as usual. Nobody is named as the one who added them.
- Something still to buy is not added twice; something already bought comes
  back on the list.
- Hubbub looks when the other list changes and every five minutes. When
  that list cannot be read (signed out, the integration is down) the panel
  says so, and what was said stays there until it can be fetched.
- Hubbub does not talk to Amazon itself and stores no Amazon login; it uses
  Home Assistant's to-do actions only. The Alexa Devices integration uses
  Amazon's app interface, which Amazon does not document and may change.

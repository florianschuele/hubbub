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

/** Minimal localization: English and German. */

const en = {
  "tab.shopping": "Shopping",
  "tab.members": "Members",
  "sync.idle": "Synced",
  "sync.syncing": "Syncing…",
  "sync.offline": "Offline – changes will be sent later",
  "shopping.lists": "Lists",
  "shopping.new_list": "New list",
  "shopping.list_name": "List name",
  "shopping.add_item": "Add item",
  "shopping.empty": "Nothing on this list.",
  "shopping.no_lists": "No shopping lists yet. Create one to get started.",
  "shopping.clear_checked": "Remove checked items",
  "shopping.rename": "Rename list",
  "shopping.delete_list": "Delete list",
  "shopping.confirm_delete": "Delete the list \"{name}\" and all its items?",
  "shopping.delete_item": "Remove",
  "shopping.checked": "In the cart",
  "members.add": "Add member",
  "members.name": "Name",
  "members.kind": "Kind",
  "members.adult": "Adult",
  "members.child": "Child",
  "members.color": "Color",
  "members.birthday": "Birthday",
  "members.ha_user": "Home Assistant user",
  "members.no_user": "Not linked",
  "members.delete": "Delete",
  "members.confirm_delete": "Delete member \"{name}\"?",
  "members.admin_only": "Only Home Assistant administrators can change members.",
  "members.you": "you",
  "common.save": "Save",
  "common.cancel": "Cancel",
  "error.rejected": "A change was not accepted by Home Assistant: {error}",
  "error.not_loaded": "Hubbub is not set up. Add the integration under Settings → Devices & services.",
};

type Key = keyof typeof en;

const de: Record<Key, string> = {
  "tab.shopping": "Einkauf",
  "tab.members": "Mitglieder",
  "sync.idle": "Synchronisiert",
  "sync.syncing": "Synchronisiere…",
  "sync.offline": "Offline – Änderungen werden später übertragen",
  "shopping.lists": "Listen",
  "shopping.new_list": "Neue Liste",
  "shopping.list_name": "Name der Liste",
  "shopping.add_item": "Artikel hinzufügen",
  "shopping.empty": "Diese Liste ist leer.",
  "shopping.no_lists": "Noch keine Einkaufslisten. Lege eine an, um loszulegen.",
  "shopping.clear_checked": "Abgehakte entfernen",
  "shopping.rename": "Liste umbenennen",
  "shopping.delete_list": "Liste löschen",
  "shopping.confirm_delete": "Liste „{name}“ mit allen Artikeln löschen?",
  "shopping.delete_item": "Entfernen",
  "shopping.checked": "Im Wagen",
  "members.add": "Mitglied hinzufügen",
  "members.name": "Name",
  "members.kind": "Art",
  "members.adult": "Erwachsen",
  "members.child": "Kind",
  "members.color": "Farbe",
  "members.birthday": "Geburtstag",
  "members.ha_user": "Home-Assistant-Benutzer",
  "members.no_user": "Nicht verknüpft",
  "members.delete": "Löschen",
  "members.confirm_delete": "Mitglied „{name}“ löschen?",
  "members.admin_only": "Nur Home-Assistant-Administratoren können Mitglieder ändern.",
  "members.you": "du",
  "common.save": "Speichern",
  "common.cancel": "Abbrechen",
  "error.rejected": "Eine Änderung wurde von Home Assistant abgelehnt: {error}",
  "error.not_loaded":
    "Hubbub ist nicht eingerichtet. Füge die Integration unter Einstellungen → Geräte & Dienste hinzu.",
};

export type Localize = (key: Key, vars?: Record<string, string>) => string;

export function localizer(language: string | undefined): Localize {
  const table: Record<Key, string> = language?.toLowerCase().startsWith("de") ? de : en;
  return (key, vars) => {
    let text = table[key] ?? en[key] ?? key;
    for (const [name, value] of Object.entries(vars ?? {})) text = text.replace(`{${name}}`, value);
    return text;
  };
}

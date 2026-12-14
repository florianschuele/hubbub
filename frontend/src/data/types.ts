/** Shapes of the sync protocol (shared by the HA WebSocket and the phone gateway). */

export type CollectionName = "members" | "shopping_lists" | "shopping_items";

export interface BaseRecord {
  id: string;
  seq: number;
  created_at: string;
  updated_at: string;
  deleted: boolean;
}

export interface Member extends BaseRecord {
  name: string;
  color: string | null;
  avatar: string | null;
  kind: "adult" | "child";
  birthday: string | null;
  ha_user_id: string | null;
  person_entity_id: string | null;
}

export interface ShoppingList extends BaseRecord {
  name: string;
  icon: string | null;
  position: number | null;
}

export interface ShoppingItem extends BaseRecord {
  list_id: string;
  name: string;
  quantity: number | null;
  unit: string | null;
  note: string | null;
  category: string | null;
  checked: boolean | null;
  added_by: string | null;
  position: number | null;
}

export interface RecordTypes {
  members: Member;
  shopping_lists: ShoppingList;
  shopping_items: ShoppingItem;
}

export type AnyRecord = RecordTypes[CollectionName];

export type Fields = Record<string, unknown>;

export interface PutOp {
  id: string;
  type: "put";
  collection: CollectionName;
  record_id: string;
  fields: Fields;
}

export interface DeleteOp {
  id: string;
  type: "delete";
  collection: CollectionName;
  record_id: string;
}

export type Op = PutOp | DeleteOp;

export interface OpResult {
  id: string;
  status: "applied" | "duplicate" | "ignored" | "rejected";
  error?: string;
}

export interface Change {
  collection: CollectionName;
  record: AnyRecord;
}

export interface SyncResponse {
  results: OpResult[];
  changes: Change[];
  full: boolean;
  cursor: number;
  capabilities?: string[];
}

/** How a replica talks to its server. */
export interface Transport {
  sync(cursor: number | null, ops: Op[]): Promise<SyncResponse>;
  /** Calls back with the server cursor whenever something changed. Returns an unsubscribe. */
  subscribe(onNudge: (cursor: number) => void): Promise<() => void>;
}

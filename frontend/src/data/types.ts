/** Shapes of the sync protocol (shared by the HA WebSocket and the phone gateway). */

export type CollectionName =
  | "members"
  | "shopping_lists"
  | "shopping_items"
  | "tasks"
  | "completions"
  | "points"
  | "rewards"
  | "redemptions";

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
  has_pin: boolean | null;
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

export type Assignment = "fixed" | "rotating" | "open";

export interface Task extends BaseRecord {
  title: string;
  notes: string | null;
  icon: string | null;
  assignees: string[] | null;
  assignment: Assignment | null;
  due: string | null;
  repeat: string | null;
  points: number | null;
  needs_approval: boolean | null;
  position: number | null;
  current_assignee: string | null;
  done: boolean | null;
  created_by: string | null;
}

export interface Completion extends BaseRecord {
  task_id: string;
  member_id: string;
  due: string | null;
  /** null until the server has seen it */
  status: "pending" | "approved" | "rejected" | null;
  points: number | null;
  decided_by: string | null;
}

export interface PointsEntry extends BaseRecord {
  member_id: string;
  delta: number;
  reason: "task" | "reward" | "adjustment" | "reversal";
  ref_id: string | null;
  note: string | null;
  by: string | null;
}

export interface Reward extends BaseRecord {
  title: string;
  icon: string | null;
  cost: number;
  active: boolean | null;
  position: number | null;
}

export interface Redemption extends BaseRecord {
  reward_id: string;
  member_id: string;
  status: "requested" | "approved" | "rejected" | "cancelled" | null;
  cost: number | null;
  decided_by: string | null;
}

export interface RecordTypes {
  members: Member;
  shopping_lists: ShoppingList;
  shopping_items: ShoppingItem;
  tasks: Task;
  completions: Completion;
  points: PointsEntry;
  rewards: Reward;
  redemptions: Redemption;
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

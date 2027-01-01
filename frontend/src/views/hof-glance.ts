import { css, html, LitElement, nothing } from "lit";
import { define } from "../components/define";

import { avatar } from "../components/avatar";
import { picture } from "../components/pictures";
import { avatarStyles, pictureStyles, sharedStyles } from "../components/styles";
import { carriedJobs, dayNumber, formatDay, harvests, jobViews, seasonOn } from "../data/hof";
import { choresDue, groupsOf, headcount, moveDue, stayNow } from "../data/hof-animals";
import { bedsFor } from "../data/hof-beds";
import { localToday } from "../data/recurrence";
import type { Replica } from "../data/replica";
import type { Localize } from "../localize";

/**
 * The Hof at a glance, to read from across the room: what the garden asks
 * for now, what is ready to harvest, where the animals are and what is to
 * do for them today. It shows and changes nothing; the wall tablet has no
 * right to write the Hof.
 */
export class HubbubHofGlance extends LitElement {
  static override properties = {
    replica: { attribute: false },
    localize: { attribute: false },
    revision: { type: Number },
    today: { attribute: false },
  };

  declare replica: Replica;
  declare localize: Localize;
  declare revision: number;
  /** the day to show; today unless a test says otherwise */
  declare today: string | undefined;

  override render() {
    const t = this.localize;
    const day = this.today ?? localToday();
    const season = seasonOn(this.replica, day);
    if (!season) return html`<section class="card"><p class="empty">${t("hof.empty_title")}</p></section>`;
    const now = dayNumber(season.year, day);
    const views = jobViews(this.replica, season, day);
    const open = [...carriedJobs(this.replica, season, day), ...views]
      .filter((v) => v.state === "now")
      .sort((a, b) => a.window.end - b.window.end);
    const next = views.filter((v) => v.state === "next");
    const ripe = harvests(this.replica, season, day);
    const groups = groupsOf(this.replica);
    const chores = choresDue(this.replica, day);
    const areaNames = (ids: string[]) => ids.map((id) => this.replica.get("hof_areas", id)?.name).filter(Boolean).join(", ");
    return html`<div class="grid">
      <section class="card">
        <h2>${t("hof.due")}</h2>
        ${open.length
          ? html`<ul>${open.map((view) => {
              const left = view.window.end - now;
              const of = this.replica.get("hof_seasons", view.job.season_id) ?? season;
              const beds = view.job.kind === "outdoors" ? bedsFor(this.replica, of, view.job).map((b) => b.name) : [];
              const meta = [view.group?.name, beds.length && beds.length <= 2 ? beds.join(", ") : undefined, view.job.note];
              return html`<li>
                <span class="kind ${view.group ? "animals" : view.job.kind}"></span>
                <span class="body"><span class="name">${view.job.title ?? t(`hof.kind.${view.job.kind}`)}</span>
                  <span class="meta">${meta.filter(Boolean).join(" · ")}</span></span>
                <span class="left ${left <= 7 ? "soon" : ""}">${left <= 0
                  ? t("hof.last_day")
                  : left < 14
                    ? t(left === 1 ? "hof.one_day_left" : "hof.days_left", { n: String(left) })
                    : t("hof.weeks_left", { n: String(Math.round(left / 7)) })}</span>
              </li>`;
            })}</ul>`
          : html`<p class="empty">${next.length
              ? t("hof.nothing_due_until", { day: formatDay(season.year, next[0].window.start, undefined) })
              : t("hof.nothing_due")}</p>`}
      </section>
      <div class="side">
        ${ripe.length
          ? html`<section class="card">
              <h2>${t("hof.ripe")}</h2>
              <ul>${ripe.map(
                ({ crop, window }) => html`<li><span class="kind harvest"></span>
                  <span class="body"><span class="name">${crop.name}</span></span>
                  <span class="left">${t("hof.until", { day: formatDay(season.year, window.end, undefined) })}</span></li>`,
              )}</ul>
            </section>`
          : nothing}
        ${groups.length
          ? html`<section class="card">
              <h2>${t("hof.mode.animals")}</h2>
              <ul>${groups.map((group) => {
                const stay = stayNow(this.replica, group.id, day);
                const due = moveDue(this.replica, group, day);
                const where = stay?.areas.length ? areaNames(stay.areas) : "";
                return html`<li>
                  <span class="picture">${group.picture ?? ""}</span>
                  <span class="body"><span class="name">${headcount(group)}</span>
                    <span class="meta">${where}</span></span>
                  ${due && stay
                    ? html`<span class="left soon">${t("hof.move_due")}</span>`
                    : nothing}
                </li>`;
              })}</ul>
              ${chores.length
                ? html`<h3>${t("hof.chores_today")}</h3>
                    <ul>${chores.map(({ task }) => {
                      const assignees =
                        task.assignment === "rotating" && task.current_assignee ? [task.current_assignee] : (task.assignees ?? []);
                      return html`<li>
                        ${picture(task.icon)}
                        <span class="body"><span class="name">${task.title}</span></span>
                        <span class="who">${assignees.map((id) => avatar(this.replica.get("members", id)))}</span>
                      </li>`;
                    })}</ul>`
                : nothing}
            </section>`
          : nothing}
      </div>
    </div>`;
  }

  static override styles = [
    sharedStyles,
    avatarStyles,
    pictureStyles,
    css`
      :host {
        display: block;
        --hof-indoors: #d9962b;
        --hof-outdoors: #5a9a45;
        --hof-harvest: #c9593d;
        --hof-care: var(--secondary-text-color, #727272);
        --hof-animals: #2f9c91;
      }
      .grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
        gap: 20px;
        align-items: start;
      }
      .side {
        display: flex;
        flex-direction: column;
        gap: 20px;
      }
      .card {
        margin: 0;
      }
      h3 {
        margin: 14px 0 2px;
        font-size: 0.9em;
        font-weight: 600;
        color: var(--secondary-text-color, #727272);
      }
      ul {
        list-style: none;
        margin: 6px 0 0;
        padding: 0;
      }
      li {
        display: flex;
        align-items: center;
        gap: 12px;
        min-height: 2.8em;
        padding: 4px 0;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      li:last-child {
        border-bottom: none;
      }
      .body {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
      }
      .name {
        line-height: 1.25;
      }
      .meta {
        font-size: 0.8em;
        color: var(--secondary-text-color, #727272);
      }
      .kind {
        flex: none;
        align-self: stretch;
        width: 5px;
        margin: 4px 0;
        border-radius: 3px;
        background: var(--k);
      }
      .indoors {
        --k: var(--hof-indoors);
      }
      .outdoors {
        --k: var(--hof-outdoors);
      }
      .harvest {
        --k: var(--hof-harvest);
      }
      .care {
        --k: var(--hof-care);
        opacity: 0.5;
      }
      .animals {
        --k: var(--hof-animals);
      }
      .left {
        flex: none;
        font-size: 0.8em;
        white-space: nowrap;
        color: var(--secondary-text-color, #727272);
      }
      .left.soon {
        color: var(--warning-color, #e59400);
        font-weight: 600;
      }
      .picture {
        flex: none;
      }
      .who {
        display: flex;
        flex: none;
      }
      .who .avatar + .avatar {
        margin-left: -6px;
      }
    `,
  ];
}

define("hubbub-hof-glance", HubbubHofGlance);

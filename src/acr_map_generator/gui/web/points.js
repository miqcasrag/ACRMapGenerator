"use strict";
// --- the route's points: those a line follows the roads through. Drag one and only the legs either side of it are
// made again; grab the line anywhere and drag: a new point there. The points beside the changed one stay, and so does
// the rest of the line, as it was drawn or refined. Used while a stage is drawn (line.js: drawing) and on a stage
// there already (P: routePoints). ---
// points: [{p: [lon, lat], leg: [[lon, lat], ...]}], `leg` the way there from the point before, both ends included
// (none for the first)

// the whole line through the points
function lineThrough(pts) {
  const out = [];
  for (const { p, leg } of pts) {
    for (const c of leg.length ? leg : [p]) {
      const q = out.at(-1);
      if (!q || q[0] !== c[0] || q[1] !== c[1]) out.push(c);
    }
  }
  return out;
}

// a leg in two, at its place nearest to `at`
function splitLeg(leg, at) {
  const m = metres(at[1]);
  const xy = ([lon, lat]) => L.point(m({ lon, lat }));
  const line = leg.map(xy),
    q = xy(at);
  let best = 1,
    bd = Infinity;
  for (let i = 1; i < line.length; i++) {
    const d = L.LineUtil.pointToSegmentDistance(q, line[i - 1], line[i]);
    if (d < bd) (bd = d), (best = i);
  }
  const c = L.LineUtil.closestPointOnSegment(q, line[best - 1], line[best]);
  const [a, b] = [line[best - 1], line[best]];
  const f = a.distanceTo(c) / (a.distanceTo(b) || 1);
  const p = [0, 1].map((k) => leg[best - 1][k] + f * (leg[best][k] - leg[best - 1][k]));
  return [[...leg.slice(0, best), p], [p, ...leg.slice(best)]];
}

// the points after a change at i, the legs beside it along the roads (or straight): `to`, where the point i goes
// (null: it is taken out); insert: a new point before i, pulled out of the line at `insert` ([lon, lat]). A leg that
// went the long way round keeps its detour when its point moves; taking the point out lets go of it. -> {pts, onRoads}
async function changePoint(pts, i, to, { insert = null, follow = true } = {}) {
  const before = pts[i - 1],
    after = pts[insert ? i : i + 1];
  const given = [before && before.p, to, after && after.p].filter(Boolean);
  const moved = to ? (before ? 1 : 0) : null;
  // the legs as they were, from the point before and to the one after
  const ways = !to ? null : insert ? splitLeg(pts[i].leg, insert) : [before && pts[i].leg, after && after.leg].filter(Boolean);
  const r = to || given.length > 1 ? await api("draw_through", given, moved, follow, ways) : { points: given, legs: [], on_roads: true };
  const legs = [...r.legs];
  const made = [];
  if (to) made.push({ p: r.points[moved], leg: before ? legs.shift() : [] });
  if (after) made.push({ p: after.p, leg: legs.shift() || [] });
  const out = pts.slice();
  out.splice(i, (insert ? 0 : 1) + (after ? 1 : 0), ...made);
  return { pts: out, onRoads: r.on_roads };
}

// the points on the map, to drag (one set at a time: the line drawn, or the selected stage's)
const pointPins = {
  opts: null,
  lines: [], // a line per leg, at its point's index
  grab: null, // the point under the mouse on the line, to drag a new one out of it
  dragging: false,
  // {layer, pts, colour, on: whether they can be changed now, change(i, to, insert: where the line
  // was grabbed for a new point, null for the point i), remove(i), click(latlng)?,
  // dblclick()?, context()?: a right-click on the line}
  draw(opts) {
    this.clear();
    this.opts = opts;
    const { layer, pts, colour, on } = opts;
    const line = (leg, style) => L.polyline(leg.map(ll), { pane: "lineEdit", interactive: false, ...style }).addTo(layer);
    pts.forEach(({ leg }) => leg.length > 1 && line(leg, { color: "#fff", weight: 7, opacity: 0.9 }));
    this.lines = pts.map(({ leg }) => (leg.length > 1 ? line(leg, { color: colour, weight: 4 }) : null));
    pts.forEach(({ p }, i) => {
      const last = i === pts.length - 1; // while drawing it is under the mouse after each click: no tip over the map
      const end = i === 0 ? " start" : last ? " end" : "";
      const m = this.marker(ll(p), `way${end}`, 14, 2000, last && opts.click ? null : t(on ? "route.points.tip" : "route.points.wait")).addTo(layer);
      this.wire(m, i, false);
      if (on) m.on("contextmenu", (e) => (L.DomEvent.preventDefault(e.originalEvent), opts.remove(i)));
    });
  },
  clear() {
    this.ungrab();
    this.opts = null; // a drag going on ends with its marker, and changes nothing
    this.lines = [];
    this.dragging = false;
  },
  // a change is being made: what was dragged stays as dropped, and nothing more is dragged until the next draw
  wait() {
    if (!this.opts) return;
    this.opts.on = false;
    if (!this.dragging) this.opts.layer.eachLayer((l) => l.dragging && l.dragging.disable());
  },
  marker(at, cls, size, z, tip) {
    const icon = L.divIcon({ className: "", html: `<div class="${cls}"></div>`, iconSize: [size, size], iconAnchor: [size / 2, size / 2] });
    const m = L.marker(at, { icon, draggable: this.opts.on, autoPan: true, zIndexOffset: z });
    return tip ? m.bindTooltip(tip, { direction: "top", offset: [0, -8], className: "vtx-tip" }) : m;
  },
  // dragging point i, or a new one before it: straight to the points beside it until it is dropped
  wire(m, i, insert) {
    const opts = this.opts;
    const { layer, pts, colour, change, click, dblclick } = opts;
    const beside = [pts[i - 1], pts[insert ? i : i + 1]].map((q) => q && ll(q.p));
    let preview = null,
      from = null;
    m.on("dragstart", () => {
      const { lng, lat } = m.getLatLng();
      from = [lng, lat];
      this.dragging = true;
      m.closeTooltip();
      m.unbindTooltip();
      for (const l of [this.lines[i], insert ? null : this.lines[i + 1]]) if (l) l.setStyle({ opacity: 0.3 });
      preview = L.polyline([], { pane: "lineEdit", color: colour, weight: 3, dashArray: "4 6", interactive: false }).addTo(layer);
    });
    m.on("drag", () => preview && preview.setLatLngs([beside[0], m.getLatLng(), beside[1]].filter(Boolean)));
    m.on("dragend", () => {
      const { lng, lat } = m.getLatLng();
      // after the click the browser sends with the mouse let go: the marker is still there to take it, not the map
      setTimeout(() => {
        if (this.opts !== opts) return; // drawn again meanwhile (Ctrl+Z while dragging): other points now
        this.dragging = false;
        change(i, [lng, lat], insert ? from : null);
      }, 0);
    });
    if (click) m.on("click", (e) => click(map.mouseEventToLatLng(e.originalEvent)));
    m.on("dblclick", (e) => {
      L.DomEvent.stop(e.originalEvent); // not the map's zoom
      if (dblclick) dblclick();
    });
  },
  ungrab() {
    if (this.grab) this.grab.remove();
    this.grab = null;
  },
  // the mouse over the map: close to the line, the point to grab it by
  hover(e) {
    if (!this.opts || !this.opts.on || this.dragging || e.buttons) return;
    const { layer, pts } = this.opts;
    if (!map.hasLayer(layer)) return this.ungrab(); // hidden while Space is held
    const at = map.mouseEventToLayerPoint(e);
    let near = null;
    if (!e.target.closest(".leaflet-control") && !pts.some(({ p }) => map.latLngToLayerPoint(ll(p)).distanceTo(at) < 12))
      this.lines.forEach((l, i) => {
        const q = l && l.closestLayerPoint(at);
        if (q && q.distance <= 10 && (!near || q.distance < near.q.distance)) near = { q, i };
      });
    if (!near) return this.ungrab();
    const ll0 = map.layerPointToLatLng(near.q);
    if (this.grab && this.grab.leg === near.i) return void this.grab.setLatLng(ll0);
    this.ungrab();
    this.grab = this.marker(ll0, "way grab", 12, 1500, t("route.points.grabTip")).addTo(layer);
    this.grab.leg = near.i;
    this.wire(this.grab, near.i, true);
    const { context } = this.opts;
    this.grab.on("contextmenu", (ev) => (L.DomEvent.preventDefault(ev.originalEvent), context && context()));
  },
};
map.getContainer().addEventListener("mousemove", (e) => pointPins.hover(e));

// --- the points of a stage there already (P in Route) ---
// The line is what is saved, all of it: the points are only where a change of it starts and ends, and the roads are
// followed again between them only where one is changed. So a line that goes the long way round stays as it is, also
// in another session, whatever shorter way there is. A stage drawn since the app started has the points it was drawn
// with; of any other the line alone is known: it gets a point every WAY_GAP_M, so that a change stays near where it is
// made. Deleting points joins their legs.
const WAY_GAP_M = 500;
const ON_LINE_M = 1; // a point this close to the line is still on it
const routePoints = {
  known: {}, // stage label -> [{line, pts}], the last ones: undo and redo find the points of the line they go back to
  busy: false,
  // the roads around the whole stage, so that the first point dropped does not wait for them
  roads(o) {
    api("draw_roads", o.label)
      .catch((e) => reportError(e.message))
      .finally(() => pollLog(false));
  },
  keep(label, pts, line = lineThrough(pts)) {
    const list = (this.known[label] = this.known[label] || []);
    list.push({ line, pts });
    if (list.length > 50) list.shift();
  },
  of(o) {
    const known = this.known[o.label] || [];
    const k = known.findLast((x) => sameLine(x.line, o.trace));
    if (k) return k.pts;
    const line = o.trace.map((c) => [...c]);
    // the line saved (without the points it does not need) or refined (L): the same points, where they are still on it
    const pts = (known.length && this.refit(known.at(-1).pts, line)) || this.cut(line);
    this.keep(o.label, pts, line);
    return pts;
  },
  // points put on another line, in order, its legs all its own; null when one is not on it
  refit(pts, line) {
    const m = metres(line[0][1]);
    const at = ([lon, lat]) => L.point(m({ lon, lat }));
    const xy = line.map(at);
    const out = [{ p: line[0], leg: [] }];
    let leg = [line[0]],
      i = 0;
    for (const { p } of pts.slice(1, -1)) {
      const q = at(p);
      while (i + 1 < line.length && L.LineUtil.pointToSegmentDistance(q, xy[i], xy[i + 1]) > ON_LINE_M) leg.push(line[++i]);
      if (i + 1 >= line.length) return null;
      out.push({ p, leg: [...leg, p] });
      leg = [p];
    }
    out.push({ p: line.at(-1), leg: [...leg, ...line.slice(i + 1)] });
    return out;
  },
  cut(line) {
    const cum = [0];
    for (let i = 1; i < line.length; i++) cum.push(cum[i - 1] + map.distance(ll(line[i - 1]), ll(line[i])));
    const n = Math.max(1, Math.ceil(cum.at(-1) / WAY_GAP_M));
    const pts = [{ p: line[0], leg: [] }];
    let from = 0;
    for (let k = 1; k <= n; k++) {
      let i = k === n ? line.length - 1 : cum.findIndex((d) => d >= (cum.at(-1) * k) / n);
      if (i <= from) continue; // a long straight: no vertex in between
      pts.push({ p: line[i], leg: line.slice(from, i + 1) });
      from = i;
    }
    return pts;
  },
  draw() {
    const o = state.stage;
    const pts = this.of(o);
    pointPins.draw({
      layer: lineLayer,
      pts,
      colour: "#d93025",
      on: !this.busy,
      change: (i, to, insert) => this.change(o, pts, i, to, insert),
      remove: (i) => pts.length > 2 && this.change(o, pts, i, null, null),
    });
  },
  async change(o, pts, i, to, insert) {
    const here = () => state.lineEdit && state.linePoints && state.stage === o;
    if (this.busy || !here()) return;
    this.busy = true;
    pointPins.wait();
    setStatus(t(drawing.follow ? "route.draw.followingWait" : "route.points.joining"));
    const before = o.trace,
      follow = drawing.follow;
    let r = null;
    try {
      r = await changePoint(pts, i, to, { insert, follow });
    } catch (e) {
      reportError(e.message);
    }
    this.busy = false;
    pollLog(false);
    if (!here()) return;
    const line = r && o.trace === before ? lineThrough(r.pts) : []; // another line: undone meanwhile
    if (line.length < 2) return drawLineHandles(); // as it was
    this.keep(o.label, r.pts, line);
    await commitLineEdit((c) => c.splice(0, c.length, ...line)); // draws the points again, then matches the line to OSM
    if (!here() || this.busy || pointPins.dragging) return; // the next change is under way
    if (o.trace === before) drawLineHandles(); // not taken (its error is shown)
    else setStatus(follow && !r.onRoads ? t("route.points.noRoad") : lineHint());
  },
};

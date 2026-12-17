"use strict";
// --- the road's edges (Route, W): each side one line to edit, as the line in Build (L): points to drag, a faint
// middle point drags in a new one, right-click deletes one; a smooth curve (build.js curveThrough) through them.
// A side not drawn yet shows the edge the last Fetch measured (blue from the aerial imagery, orange from the terrain),
// with points on it taken from it (smoothed, few where it is straight): only a guide to start from. The first change
// makes the side the line drawn (green), all along; Fetch only measures (the guide). Each change is an edit: Save
// writes it into the stage's route file with its line and placemarks (the curve and its points), Revert drops it;
// Build puts it into the Stage IR.

const EDGE_SMOOTH = 5; // measured points (2 m apart) averaged into the guide, against the noise of the measure
const EDGE_TOL = 0.4; // m: how far the guide's points may let the measured edge stray
const EDGE_GAP = 30; // m: longest gap between two points of the guide
const EDGE_COLOURS = { 0: "#ff9f1c", 1: "#2d9cff", 2: "#3ddc84" }; // the DTM, the imagery, drawn
const EDGE_SIDES = ["left", "right"];

const edgeLayer = L.layerGroup().addTo(map);
const edgeEdit = {
  on: false,
  label: null,
  view: null, // road_edges: {left, right, left_source, right_source, drawn}
  drawn: [], // [{side, coords: [[lat, lon], ...], vertices: [[lat, lon], ...]}]
  verts: {}, // side -> [{lat, lon}]: the points to drag
  undoStack: [],

  async toggle(on) {
    const want = on === undefined ? !this.on : on;
    const o = state.stage;
    if (want && !o) return setStatus(t("route.edges.selectFirst"));
    if (want) {
      if (state.edit) toggleEdit(false);
      if (state.lineEdit) toggleLine(false);
      if (measure.on) measure.finish();
    }
    this.on = want;
    map.getContainer().classList.toggle("edge-editing", want);
    this.applyShown(); // the Stage IR view's edges: away while editing them
    if (!want) {
      updateTools();
      const n = this.drawn.filter((e) => e.vertices).length;
      setStatus(n ? t("route.edges.done", { stage: shown(o) }) : "");
      return;
    }
    updateTools();
    await this.load(o);
  },

  async load(o) {
    try {
      const v = await api("road_edges", o.label);
      if (!this.on || state.stage !== o) return;
      if (this.label !== o.label) this.undoStack = [];
      Object.assign(this, { label: o.label, view: v });
      this.take(v.drawn || []);
      this.draw();
      setStatus(
        v.built
          ? t("route.edges.editing", { stage: shown(o) })
          : t("route.edges.notMeasured", { stage: shown(o) })
      );
    } catch (e) {
      reportError(e.message);
    }
  },

  // the lines drawn, and the points of each side: those it was drawn through, else the guide from the measured edge
  take(drawn) {
    this.drawn = drawn;
    this.verts = {};
    if (!this.view || !this.view.built) return;
    for (const side of EDGE_SIDES) {
      const e = this.mine(side);
      const pts = e ? e.vertices : this.guide(side);
      this.verts[side] = pts.map(([lat, lon]) => ({ lat, lon }));
    }
  },

  // the side's line drawn (with the points it was drawn through)
  mine(side) {
    return this.drawn.find((e) => e.side === side && e.vertices);
  },

  // out of the mode: the selected stage's lines drawn show on the map, without their points, in every step (the
  // Stage IR view shows the last build's edges, which are the drawn ones only after Update in Build)
  passive() {
    edgeLayer.clearLayers();
    if (view.roadEdges === false || !state.stage || state.stage.label !== this.label) return; // hidden (the legend)
    for (const e of this.drawn.filter((x) => x.vertices))
      L.polyline(e.coords, { pane: "lineEdit", color: EDGE_COLOURS[2], weight: 3, opacity: 0.95, interactive: false }).addTo(edgeLayer);
  },

  // the legend's road edges toggle (view.roadEdges): the Stage IR view's edges and those drawn out of the mode; while
  // editing, the lines edited show and the Stage IR's do not
  applyShown() {
    const shown = view.roadEdges !== false;
    const ir = typeof build !== "undefined" && build.irRoad;
    if (ir) this.on || !shown ? ir.group.removeLayer(ir.layer) : ir.group.addLayer(ir.layer);
    if (!this.on) this.passive();
  },

  // a stage selected: its lines drawn (as saved, or edited since), in place of the one before's
  async showFor(o) {
    if (this.on || o.label === this.label) return this.passive();
    edgeLayer.clearLayers();
    try {
      const v = await api("road_edges", o.label);
      if (this.on || state.stage !== o) return;
      Object.assign(this, { label: o.label, view: v, undoStack: [] });
      this.take(v.drawn || []);
      this.passive();
      if (typeof boxes !== "undefined") boxes.legend(); // its road edges drawn box
    } catch (e) {
      reportError(e.message);
    }
  },

  // the measured edge, smoothed (a moving average) and simplified as the line in Build
  guide(side) {
    const pts = this.view[side];
    const h = EDGE_SMOOTH >> 1;
    const avg = pts.map((_, i) => {
      const a = Math.max(0, i - h),
        b = Math.min(pts.length - 1, i + h);
      let la = 0,
        lo = 0;
      for (let j = a; j <= b; j++) [la, lo] = [la + pts[j][0], lo + pts[j][1]];
      return { lat: la / (b - a + 1), lon: lo / (b - a + 1) };
    });
    avg[0] = { lat: pts[0][0], lon: pts[0][1] };
    avg[avg.length - 1] = { lat: pts.at(-1)[0], lon: pts.at(-1)[1] };
    return simplify(avg, EDGE_TOL, EDGE_GAP).map((p) => [p.lat, p.lon]);
  },

  draw() {
    edgeLayer.clearLayers();
    if (!this.on || !this.view || !this.view.built) return;
    const bounds = map.getBounds().pad(0.3);
    const vIcon = L.divIcon({ className: "", html: '<div class="vtx edge"></div>', iconSize: [12, 12], iconAnchor: [6, 6] });
    const mIcon = L.divIcon({ className: "", html: '<div class="mid edge"></div>', iconSize: [10, 10], iconAnchor: [5, 5] });
    for (const side of EDGE_SIDES) {
      const verts = this.verts[side];
      const line = (coords, colour, dash) =>
        L.polyline(coords, { pane: "lineEdit", color: colour, weight: 3, opacity: 0.95, dashArray: dash, interactive: false }).addTo(edgeLayer);
      let poly;
      if (this.mine(side)) poly = line(this.mine(side).coords, EDGE_COLOURS[2]);
      else {
        // as measured, in runs of one source each
        const pts = this.view[side],
          src = this.view[`${side}_source`];
        let a = 0;
        for (let i = 1; i <= pts.length; i++) {
          if (i < pts.length && src[i] === src[a]) continue;
          line(pts.slice(a, Math.min(i + 1, pts.length)), EDGE_COLOURS[src[a] === 2 ? 0 : src[a]]);
          a = i;
        }
        poly = line(curveThrough(verts), "#ffffff", "4 6"); // the guide: where the points' curve would go
        poly.setStyle({ weight: 1.5, opacity: 0.8 });
      }
      const changed = (change) => {
        const vs = verts.map((p) => ({ ...p }));
        change(vs);
        return vs;
      };
      const moveTo = (i, q) => (vs) => Object.assign(vs[i], { lat: q.lat, lon: q.lng });
      const insertAt = (i, q) => (vs) => vs.splice(i + 1, 0, { lat: q.lat, lon: q.lng });
      const preview = (vs) => poly.setLatLngs(curveThrough(vs));
      const near = (p) => bounds.contains([p.lat, p.lon]);
      verts.forEach((p, i) => {
        if (!near(p)) return;
        const v = L.marker([p.lat, p.lon], { icon: vIcon, draggable: true, zIndexOffset: 2000, title: t(`route.edges.${side}Tip`) });
        v.on("drag", (e) => preview(changed(moveTo(i, e.latlng))));
        v.on("dragend", () => this.commit(side, changed(moveTo(i, v.getLatLng()))));
        v.on("contextmenu", (e) => {
          L.DomEvent.preventDefault(e.originalEvent);
          if (verts.length > 2) this.commit(side, changed((vs) => vs.splice(i, 1)));
        });
        v.addTo(edgeLayer);
      });
      for (let i = 0; i + 1 < verts.length; i++) {
        const a = verts[i],
          b = verts[i + 1];
        if (!near(a) && !near(b)) continue;
        const m = L.marker([(a.lat + b.lat) / 2, (a.lon + b.lon) / 2], { icon: mIcon, draggable: true, zIndexOffset: 1500, title: t("route.line.midTip") });
        m.on("drag", (e) => preview(changed(insertAt(i, e.latlng))));
        m.on("dragend", () => this.commit(side, changed(insertAt(i, m.getLatLng()))));
        m.addTo(edgeLayer);
      }
    }
  },

  // a side's points changed: the side is the line drawn through them, all along
  commit(side, vs) {
    const coords = curveThrough(vs);
    const d = this.drawn.filter((e) => e.side !== side);
    d.push({ side, coords, vertices: vs.map((p) => [p.lat, p.lon]) });
    this.undoStack.push(this.drawn);
    return this.save(d);
  },

  async undo() {
    if (!this.undoStack.length) return setStatus(t("route.edges.noUndo"));
    await this.save(this.undoStack.pop());
  },

  async save(d) {
    const o = state.stage;
    if (!o) return;
    this.take(d);
    this.draw();
    try {
      await api("set_road_edges", o.label, d);
      await refreshOutline(o); // an edit: Save keeps it
    } catch (e) {
      reportError(e.message);
    }
  },
};
// the points are drawn where the map shows
map.on("moveend", () => edgeEdit.on && edgeEdit.draw());
// another language (Settings) while the edges are edited: their points' tips in it
onLanguage(() => edgeEdit.on && edgeEdit.draw());

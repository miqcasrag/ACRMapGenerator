// The weather in the game (weather.py): which of the game's regions the project's stages draw their weather from.
// The Location panel picks it (auto: by the place's climate), with each region's figures as the game's tables have
// them; Install's Weather column shows the region of each stage, its figures on hover.
"use strict";

// [kind, its name's key (map.json), colour]: t() when drawn
const WX_KINDS = [
  ["clear", "map.wx.clear", "#e0a100"],
  ["clouds", "map.wx.clouds", "#9a9a96"],
  ["rain", "map.wx.rain", "#2f7fd8"],
  ["fog", "map.wx.fog", "#18a888"],
  ["snow", "map.wx.snow", "#7a62e0"],
];

function wxInfo() {
  return state.file && state.file.weather;
}

function wxTemp(r) {
  const n = (v) => `${v < 0 ? "−" : ""}${Math.abs(v)}`;
  return `${n(r.temp[0])} – ${n(r.temp[1])} °C`;
}

// a region's weather as one bar: each kind's share of the time
function wxBar(r) {
  return el(
    "span",
    { className: "wx-bar" },
    ...WX_KINDS.filter(([k]) => r[k] > 0).map(([k, name, c]) => el("span", { style: `width:${r[k]}%;background:${c}`, title: `${t(name)} ${Math.round(r[k])}%` }))
  );
}

// a region's figures, kind by kind: the hover card
function wxCard(key, note) {
  const w = wxInfo();
  const r = w && w.regions[key];
  if (!r) return el("span");
  return el(
    "span",
    { className: "wx-card" },
    el("b", { textContent: r.name + (note ? ` · ${note}` : "") }),
    ...WX_KINDS.map(([k, name, c]) =>
      el(
        "span",
        { className: "wx-line" },
        el("i", { style: `background:${c}` }),
        el("span", { textContent: t(name) }),
        el("span", { className: "wx-track" }, el("span", { style: `width:${r[k]}%;background:${c}` })),
        el("span", { className: "wx-pct", textContent: `${Math.round(r[k])}%` })
      )
    ),
    el("span", { className: "muted", textContent: `${t("map.wx.midday")} ${wxTemp(r)} · ${t(r.snow > 0 ? "map.wx.snowCanFall" : "map.wx.neverSnows")}` })
  );
}

// Install's Weather cell: the region's bar and name, its figures on hover
function wxCell(key) {
  const w = wxInfo();
  if (!key || !w || !w.regions[key]) return el("span", { className: "muted", textContent: key || "" });
  const note = w.choice === "auto" ? t("map.wx.autoNote") : "";
  return el("span", { className: "wx-cell" }, wxBar(w.regions[key]), ` ${w.regions[key].name}`, wxCard(key, note));
}

// The Location panel's weather: Auto and each region, the one in use marked; a click keeps it in the project file
function renderWeather() {
  const box = $("loc-weather");
  const w = wxInfo();
  box.hidden = !w;
  if (!w) return;
  const legend = el(
    "div",
    { className: "wx-legend" },
    ...WX_KINDS.map(([, name, c]) => el("span", {}, el("i", { style: `background:${c}` }), t(name))),
    el("span", { className: "wx-legend-t", textContent: t("map.wx.midday") })
  );
  const row = (key, label, r, side, title) => {
    const b = el(
      "button",
      { type: "button", className: "wx-row" + (w.choice === key ? " on" : ""), title },
      el("span", { className: "wx-name", textContent: label }),
      wxBar(r),
      el("span", { className: "wx-t muted", textContent: side })
    );
    b.onclick = () => setWeather(key);
    return b;
  };
  const auto = w.regions[w.auto];
  const rows = [
    row("auto", t("map.wx.auto"), auto, `→ ${auto.name}`, t("map.wx.auto.title", { region: auto.name })),
    ...Object.entries(w.regions).map(([k, r]) =>
      row(
        k,
        r.name,
        r,
        wxTemp(r),
        WX_KINDS.map(([kk, name]) => `${t(name)} ${Math.round(r[kk])}%`).join(", ") + (k === w.template ? ` · ${t("map.wx.template")}` : "")
      )
    ),
  ];
  const error = w.error ? el("div", { className: "error small", textContent: t("map.wx.error", { error: w.error }) }) : "";
  box.replaceChildren(error, legend, ...rows);
}

async function setWeather(key) {
  if (wxInfo().choice === key) return;
  try {
    const r = await api("set_weather", key);
    state.file = r.file;
    renderWeather();
    const w = wxInfo();
    setStatus(t(w.choice === "auto" ? "map.wx.setAuto" : "map.wx.set", { region: w.regions[w.region].name, step: `${STEP.install} · ${t("steps.install")}` }));
    if (state.stepNo === STEP.install) inst.refresh();
  } catch (e) {
    reportError(e.message);
  }
}

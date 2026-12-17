// The app's colours, light or dark (Settings, Theme): the system's unless one is chosen. style.css gives each colour as
// light-dark(), which follows the page's color-scheme, so choosing one only sets that. Loaded in the page's head: the
// choice is kept here too (localStorage), so the window opens in it; settings.json has the last word (wiring.js).
"use strict";
const THEME_KEY = "acrmg.theme";
function setTheme(theme) {
  document.documentElement.style.colorScheme = theme === "light" || theme === "dark" ? theme : "";
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch (_) {} // no storage: the settings have it
}
try {
  setTheme(localStorage.getItem(THEME_KEY) || "system");
} catch (_) {}

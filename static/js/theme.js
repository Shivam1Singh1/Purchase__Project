(() => {
  "use strict";

  const KEY = "prs.theme";
  const MODES = ["auto", "light", "dark"];

  const LABELS = { auto: "Auto", light: "Day", dark: "Night" };
  const ICONS = { auto: "icon-auto", light: "icon-sun", dark: "icon-moon" };
  const HINTS = {
    auto: "Following your system theme. Switch to day.",
    light: "Day theme. Switch to night.",
    dark: "Night theme. Follow your system instead.",
  };

  const CHROME = { light: "#f3efe9", dark: "#0a0c11" };

  const XLINK_NS = "http://www.w3.org/1999/xlink";
  const root = document.documentElement;
  const systemNight = window.matchMedia
    ? window.matchMedia("(prefers-color-scheme: dark)")
    : null;

  function readPreference() {
    try {
      const stored = localStorage.getItem(KEY);
      return MODES.includes(stored) ? stored : "auto";
    } catch {
      // Storage can be blocked outright (private windows, hardened settings).
      return "auto";
    }
  }

  function writePreference(mode) {
    try {
      localStorage.setItem(KEY, mode);
    } catch {
      // The choice is lost on reload, but this session still themes correctly.
    }
  }

  let mode = readPreference();

  function resolve() {
    if (mode !== "auto") return mode;
    return systemNight && systemNight.matches ? "dark" : "light";
  }

  function paint() {
    const theme = resolve();

    if (theme === "dark") root.setAttribute("data-theme", "dark");
    else root.removeAttribute("data-theme");

    const chrome = document.querySelector('meta[name="theme-color"]');
    if (chrome) chrome.setAttribute("content", CHROME[theme]);
  }

  paint();

  function syncButton(button) {
    const use = button.querySelector("use");
    if (use) {
      use.setAttribute("href", `#${ICONS[mode]}`);
      use.setAttributeNS(XLINK_NS, "xlink:href", `#${ICONS[mode]}`);
    }

    const label = button.querySelector(".theme-toggle__label");
    if (label) label.textContent = LABELS[mode];

    button.setAttribute("title", HINTS[mode]);
    button.setAttribute("aria-label", `Theme: ${LABELS[mode]}. ${HINTS[mode]}`);
  }

  function bind() {
    const button = document.getElementById("themeToggle");
    if (!button) return;

    syncButton(button);

    button.addEventListener("click", () => {
      mode = MODES[(MODES.indexOf(mode) + 1) % MODES.length];
      writePreference(mode);
      paint();
      syncButton(button);
    });

    // Only has an effect while on "auto": follow the system over at dusk.
    if (systemNight) {
      const onSystemChange = () => {
        if (mode === "auto") paint();
      };
      if (systemNight.addEventListener) {
        systemNight.addEventListener("change", onSystemChange);
      } else if (systemNight.addListener) {
        systemNight.addListener(onSystemChange); // Safari < 14
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind, { once: true });
  } else {
    bind();
  }
})();

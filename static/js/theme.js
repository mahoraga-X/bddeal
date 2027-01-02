(function () {
  const STORAGE_KEY = "bdeal-theme";

  function applyTheme(theme) {
    const root = document.documentElement;
    if (theme === "dark") {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
    const toggleButtons = document.querySelectorAll("[data-theme-toggle]");
    toggleButtons.forEach((btn) => {
      btn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
      btn.setAttribute("title", theme === "dark" ? "Switch to light mode" : "Switch to dark mode");
      const icon = btn.querySelector("[data-theme-icon]");
      if (icon) {
        icon.textContent = theme === "dark" ? "light_mode" : "dark_mode";
      }
    });
  }

  function getPreferredTheme() {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "dark" || saved === "light") {
      return saved;
    }
    // Dark mode is the default per BDeal homepage spec
    return "dark";
  }

  applyTheme(getPreferredTheme());

  document.addEventListener("DOMContentLoaded", function () {
    applyTheme(getPreferredTheme());
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", function () {
        const next = document.documentElement.classList.contains("dark") ? "light" : "dark";
        localStorage.setItem(STORAGE_KEY, next);
        applyTheme(next);
      });
    });
  });
})();

(function () {
  document.addEventListener("DOMContentLoaded", function () {
    // Auto-dismiss transient toast alerts
    document.querySelectorAll("[data-toast-dismiss]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const toast = btn.closest("[data-toast]");
        if (toast) toast.remove();
      });
    });

    // Progressive enhancement: browser Web Speech API voice search
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    document.querySelectorAll("[data-voice-search]").forEach((btn) => {
      if (!SpeechRec) {
        btn.hidden = true;
        return;
      }
      btn.hidden = false;
      btn.addEventListener("click", function () {
        const inputId = btn.getAttribute("data-voice-target");
        const input = inputId ? document.getElementById(inputId) : null;
        if (!input) return;
        const rec = new SpeechRec();
        rec.lang = "en-US";
        rec.interimResults = false;
        btn.classList.add("text-light-primary", "dark:text-dark-primary");
        rec.onresult = function (event) {
          const transcript = event.results?.[0]?.[0]?.transcript || "";
          if (transcript) {
            input.value = transcript;
            if (input.form) input.form.submit();
          }
        };
        rec.onerror = function () {
          btn.classList.remove("text-light-primary", "dark:text-dark-primary");
        };
        rec.onend = function () {
          btn.classList.remove("text-light-primary", "dark:text-dark-primary");
        };
        rec.start();
      });
    });

    // Modal open/close helpers
    document.querySelectorAll("[data-modal-open]").forEach((trigger) => {
      trigger.addEventListener("click", () => {
        const modal = document.getElementById(trigger.getAttribute("data-modal-open"));
        if (modal) modal.hidden = false;
      });
    });
    document.querySelectorAll("[data-modal-close]").forEach((closer) => {
      closer.addEventListener("click", () => {
        const modal = closer.closest("[data-modal]");
        if (modal) modal.hidden = true;
      });
    });
  });
})();

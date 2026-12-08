export function initUserGuidanceAndConveniences({ getCurrentUser, showToast, navigateTo }) {
  const helpDialog = document.querySelector("#help-guide-dialog");
  const openHelpButtons = document.querySelectorAll("[data-open-help-guide]");
  const closeHelpButtons = [
    document.querySelector("#help-guide-close"),
    document.querySelector("#help-guide-close-top")
  ].filter(Boolean);
  const tryExampleButton = document.querySelector("#help-guide-try-example");

  function openHelpDialog() {
    if (!helpDialog) return;
    if (typeof helpDialog.showModal === "function") {
      if (!helpDialog.open) helpDialog.showModal();
    } else {
      helpDialog.setAttribute("open", "");
    }
  }

  function closeHelpDialog() {
    if (!helpDialog) return;
    if (typeof helpDialog.close === "function" && helpDialog.open) {
      helpDialog.close();
    } else {
      helpDialog.removeAttribute("open");
    }
  }

  for (const button of openHelpButtons) {
    button.addEventListener("click", openHelpDialog);
  }
  for (const button of closeHelpButtons) {
    button.addEventListener("click", closeHelpDialog);
  }
  if (helpDialog) {
    helpDialog.addEventListener("click", (event) => {
      if (event.target === helpDialog) closeHelpDialog();
    });
  }
  if (tryExampleButton) {
    tryExampleButton.addEventListener("click", async () => {
      closeHelpDialog();
      if (!getCurrentUser()) {
        showToast("Спершу увійдіть або створіть обліковий запис, щоб спробувати приклад.");
        await navigateTo("/login");
        return;
      }
      await navigateTo("/new");
      const fillBtn = document.querySelector("#fill-example");
      if (fillBtn) fillBtn.click();
    });
  }

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      for (const tip of document.querySelectorAll(".inline-tip[aria-expanded='true']")) {
        tip.setAttribute("aria-expanded", "false");
      }
      return;
    }
    if (event.key !== "?" || event.ctrlKey || event.metaKey || event.altKey) return;
    const tag = event.target instanceof HTMLElement ? event.target.tagName : "";
    const editable = event.target instanceof HTMLElement && event.target.isContentEditable;
    if (editable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    event.preventDefault();
    openHelpDialog();
  });

  // Accessible click/tap toggle for contextual "?" tooltips
  for (const tip of document.querySelectorAll(".inline-tip")) {
    tip.setAttribute("aria-expanded", "false");
    tip.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const isOpen = tip.getAttribute("aria-expanded") === "true";
      for (const other of document.querySelectorAll(".inline-tip[aria-expanded='true']")) {
        other.setAttribute("aria-expanded", "false");
      }
      tip.setAttribute("aria-expanded", isOpen ? "false" : "true");
    });
  }
  document.addEventListener("click", () => {
    for (const tip of document.querySelectorAll(".inline-tip[aria-expanded='true']")) {
      tip.setAttribute("aria-expanded", "false");
    }
  });

  // Dismissible 4-step onboarding strip on dashboard
  const onboardingKey = "tripplanner:onboarding_dismissed";
  const onboardingGuide = document.querySelector("#dashboard-onboarding-guide");
  const dismissOnboarding = document.querySelector("#dismiss-onboarding-guide");
  if (onboardingGuide) {
    try {
      if (localStorage.getItem(onboardingKey) === "1") {
        onboardingGuide.hidden = true;
      }
    } catch {
      // ignore storage errors
    }
    if (dismissOnboarding) {
      dismissOnboarding.addEventListener("click", () => {
        onboardingGuide.hidden = true;
        try {
          localStorage.setItem(onboardingKey, "1");
        } catch {
          // ignore storage errors
        }
        showToast("Підказку сховано. Її завжди можна відкрити через кнопку «Довідка» зверху.");
      });
    }
  }

  // Smooth scroll-to-top button for long multi-day itineraries
  const scrollTopButton = document.querySelector("#scroll-top-button");
  if (scrollTopButton) {
    const syncScrollTop = () => {
      scrollTopButton.hidden = window.scrollY < 360;
    };
    window.addEventListener("scroll", syncScrollTop, {passive: true});
    scrollTopButton.addEventListener("click", () => {
      window.scrollTo({top: 0, behavior: "smooth"});
    });
    syncScrollTop();
  }
}

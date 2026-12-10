/* Sliding indicator controller for header top-nav and segmented tab bars. */
(function () {
  "use strict";

  function attachSlidingIndicator(container) {
    const items = Array.from(container.querySelectorAll("a.nav-btn, button.beui-tab"));
    if (!items.length) return;

    const slider = document.createElement("span");
    slider.className = "beui-pill-slider";
    slider.setAttribute("aria-hidden", "true");
    container.insertBefore(slider, container.firstChild);
    container.classList.add("has-slider");

    const reduceMotion =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function getActive() {
      return container.querySelector(".active") || items[0];
    }

    let currentTarget = getActive();

    function positionSlider(el, animate) {
      if (!el || el.classList.contains("hidden") || el.offsetWidth === 0) return;
      if (animate && !reduceMotion) {
        slider.classList.add("animate");
      } else {
        slider.classList.remove("animate");
      }
      slider.style.width = el.offsetWidth + "px";
      slider.style.height = el.offsetHeight + "px";
      slider.style.transform = `translate3d(${el.offsetLeft}px, ${el.offsetTop}px, 0)`;
      slider.classList.add("ready");

      for (let i = 0; i < items.length; i++) {
        items[i].classList.toggle("slider-target", items[i] === el);
      }
      currentTarget = el;
    }

    positionSlider(getActive(), false);

    items.forEach(function (item) {
      item.addEventListener("mouseenter", function () {
        positionSlider(item, true);
      });
      item.addEventListener("focus", function () {
        positionSlider(item, true);
      });
      if (item.classList.contains("beui-tab")) {
        item.addEventListener("click", function () {
          items.forEach(function (other) {
            other.classList.toggle("active", other === item);
          });
          positionSlider(item, true);
        });
      }
    });

    container.addEventListener("mouseleave", function () {
      positionSlider(getActive(), true);
    });

    window.addEventListener("resize", function () {
      positionSlider(currentTarget, false);
    });

    // Reposition cleanly if parent visibility or active tab class changes programmatically
    const obs = new MutationObserver(function () {
      const nextActive = getActive();
      if (nextActive && (nextActive !== currentTarget || !slider.classList.contains("ready"))) {
        positionSlider(nextActive, true);
      }
    });
    obs.observe(container, { attributes: true, subtree: true, attributeFilter: ["class"] });
    const adminPanel = document.getElementById("admin-panel");
    if (adminPanel) {
      obs.observe(adminPanel, { attributes: true, attributeFilter: ["class"] });
    }
  }

  function attachGlassSheen(el) {
    if (!el || el.dataset.glassSheenBound) return;
    el.dataset.glassSheenBound = "1";
    el.addEventListener(
      "pointermove",
      function (e) {
        const rect = el.getBoundingClientRect();
        el.style.setProperty("--mx", (e.clientX - rect.left).toFixed(1) + "px");
        el.style.setProperty("--my", (e.clientY - rect.top).toFixed(1) + "px");
        el.style.setProperty("--m-active", "1");
      },
      { passive: true }
    );
    el.addEventListener(
      "pointerleave",
      function () {
        el.style.setProperty("--m-active", "0");
      },
      { passive: true }
    );
  }

  function initAll() {
    document.querySelectorAll("nav.top-nav, .beui-tabs-list").forEach(attachSlidingIndicator);
    document
      .querySelectorAll(
        "body.dark-surface header, body.dark-surface .panel, body.dark-surface .card, body.dark-surface .stat-box, body.dark-surface .person-card"
      )
      .forEach(attachGlassSheen);

    // Attach cursor sheen to dynamically rendered cards (e.g., #person-grid cards)
    const personGrid = document.getElementById("person-grid");
    if (personGrid) {
      const gridObs = new MutationObserver(function () {
        personGrid.querySelectorAll(".person-card, .card").forEach(attachGlassSheen);
      });
      gridObs.observe(personGrid, { childList: true, subtree: true });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAll);
  } else {
    initAll();
  }
})();

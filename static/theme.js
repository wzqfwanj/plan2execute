/* 主题：首次访问跟随系统，手动切换后记在 localStorage。
   放在 head 里同步执行，避免页面先闪一下再变色。 */
(function () {
  "use strict";

  var KEY = "p2e-theme";
  var root = document.documentElement;

  function saved() {
    try {
      var value = localStorage.getItem(KEY);
      return value === "dark" || value === "light" ? value : null;
    } catch (err) {
      return null;
    }
  }

  function preferred() {
    var stored = saved();
    if (stored) {
      return stored;
    }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  function apply(mode) {
    root.setAttribute("data-theme", mode);
  }

  function toggle() {
    var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    apply(next);
    try {
      localStorage.setItem(KEY, next);
    } catch (err) {
      /* 隐私模式下存不了也没关系 */
    }
  }

  apply(preferred());
  window.toggleTheme = toggle;

  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("theme-toggle");
    if (button) {
      button.addEventListener("click", toggle);
    }
  });

  if (window.matchMedia) {
    var media = window.matchMedia("(prefers-color-scheme: dark)");
    var onChange = function (event) {
      if (!saved()) {
        apply(event.matches ? "dark" : "light");
      }
    };
    if (media.addEventListener) {
      media.addEventListener("change", onChange);
    } else if (media.addListener) {
      media.addListener(onChange);
    }
  }
})();

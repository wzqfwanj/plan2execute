/* 计划 · Plan2Execute —— 前端逻辑（原生 JS，无依赖） */
(function () {
  "use strict";

  var form = document.getElementById("add-form");
  var input = document.getElementById("new-plan");
  var list = document.getElementById("plans");
  var empty = document.getElementById("empty");
  var counter = document.getElementById("counter");
  var errorBox = document.getElementById("error");

  var items = [];
  var busy = false;
  var errorTimer = 0;

  function showError(message) {
    errorBox.textContent = message || "";
    if (errorTimer) {
      clearTimeout(errorTimer);
    }
    if (message) {
      errorTimer = setTimeout(function () {
        errorBox.textContent = "";
      }, 4000);
    }
  }

  function request(path, options) {
    var config = Object.assign({ headers: {} }, options || {});
    if (config.body) {
      config.headers["Content-Type"] = "application/json";
    }
    return fetch(path, config).then(function (response) {
      if (response.status === 401) {
        location.href = "login";
        throw new Error("未登录");
      }
      return response
        .json()
        .catch(function () {
          return {};
        })
        .then(function (data) {
          if (!response.ok) {
            throw new Error(data.error || "请求失败，请重试");
          }
          return data;
        });
    });
  }

  function sorted() {
    return items.sort(function (a, b) {
      if (a.done !== b.done) {
        return a.done ? 1 : -1;
      }
      return b.id - a.id;
    });
  }

  function render() {
    list.textContent = "";

    sorted().forEach(function (item) {
      var row = document.createElement("li");
      row.className = "plan" + (item.done ? " done" : "");
      row.dataset.id = String(item.id);

      var label = document.createElement("label");
      label.className = "check";

      var checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = item.done;
      checkbox.setAttribute("aria-label", item.done ? "标记为未完成" : "标记为已完成");
      checkbox.addEventListener("change", function () {
        toggleDone(item, checkbox);
      });

      var box = document.createElement("span");
      box.className = "box";

      label.appendChild(checkbox);
      label.appendChild(box);

      var text = document.createElement("span");
      text.className = "text";
      text.textContent = item.text;

      var remove = document.createElement("button");
      remove.type = "button";
      remove.className = "del";
      remove.title = "删除";
      remove.setAttribute("aria-label", "删除这条计划");
      remove.textContent = "×";
      remove.addEventListener("click", function () {
        removeItem(item);
      });

      row.appendChild(label);
      row.appendChild(text);
      row.appendChild(remove);
      list.appendChild(row);
    });

    var total = items.length;
    var done = items.filter(function (item) {
      return item.done;
    }).length;
    counter.textContent = total ? done + " / " + total : "";
    empty.hidden = total > 0;
  }

  function toggleDone(item, checkbox) {
    var next = checkbox.checked;
    checkbox.disabled = true;
    request("api/plans/" + item.id, {
      method: "PATCH",
      body: JSON.stringify({ done: next }),
    })
      .then(function (data) {
        item.done = data.item.done;
        render();
      })
      .catch(function (err) {
        checkbox.checked = !next;
        showError(err.message);
      })
      .then(function () {
        checkbox.disabled = false;
      });
  }

  function removeItem(item) {
    if (!window.confirm("删除「" + item.text + "」？")) {
      return;
    }
    request("api/plans/" + item.id, { method: "DELETE" })
      .then(function () {
        items = items.filter(function (entry) {
          return entry.id !== item.id;
        });
        render();
      })
      .catch(function (err) {
        showError(err.message);
      });
  }

  function addPlan(text) {
    if (busy) {
      return;
    }
    busy = true;
    request("api/plans", {
      method: "POST",
      body: JSON.stringify({ text: text }),
    })
      .then(function (data) {
        items.push(data.item);
        render();
        input.value = "";
        showError("");
      })
      .catch(function (err) {
        showError(err.message);
      })
      .then(function () {
        busy = false;
        input.focus();
      });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var text = input.value.trim();
    if (!text) {
      input.focus();
      return;
    }
    addPlan(text);
  });

  request("api/plans")
    .then(function (data) {
      items = data.items || [];
      render();
    })
    .catch(function (err) {
      showError(err.message);
      empty.hidden = false;
    });
})();

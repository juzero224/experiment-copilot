// The analysis report's interactive parts (docs/IMPLEMENTATION_PLAN.md §10.2.3, D-66):
// styled tooltips and a day crosshair on the charts, sortable tables, and metric buttons.
// report.html carries this file in its own script element; the local screen loads it and
// calls expcopilotReport(element) after putting a report in the page. Everything it shows
// is already in the page, so without it nothing is missing. It makes no request and keeps
// nothing in the browser.
(function () {
  "use strict";

  var DATE = /^\d{4}-\d{2}-\d{2}/;
  var NUMBER = /^[+-]?\d[\d,]*(\.\d+)?/;

  // SVG <title> elements become data-tip, shown by one tooltip instead of the browser's.
  function tips(container) {
    container.querySelectorAll("svg title").forEach(function (title) {
      var parent = title.parentNode;
      if (parent && !parent.hasAttribute("data-tip")) {
        parent.setAttribute("data-tip", title.textContent);
        title.remove();
      }
    });
  }

  function listen(container) {
    var tip = document.createElement("div");
    tip.className = "viz-tip";
    tip.setAttribute("role", "tooltip");
    tip.hidden = true;
    container.appendChild(tip);

    function crosses(keep) {
      container.querySelectorAll(".viz-cross").forEach(function (line) {
        if (line !== keep) line.remove();
      });
    }

    function hide() {
      tip.hidden = true;
      crosses(null);
    }

    container.addEventListener("pointermove", function (event) {
      if (!tip.isConnected) container.appendChild(tip); // the screen replaces its contents
      var target = event.target.closest ? event.target.closest("[data-tip]") : null;
      if (!target || !container.contains(target)) {
        hide();
        return;
      }
      tip.textContent = target.getAttribute("data-tip");
      tip.hidden = false;
      var box = tip.getBoundingClientRect();
      var x = event.clientX + 14;
      var y = event.clientY + 14;
      if (x + box.width > window.innerWidth - 8) x = event.clientX - box.width - 14;
      if (y + box.height > window.innerHeight - 8) y = event.clientY - box.height - 14;
      tip.style.left = Math.max(8, x) + "px";
      tip.style.top = Math.max(8, y) + "px";
      crosses(cross(target));
    });
    container.addEventListener("pointerleave", hide);
  }

  // A vertical line through the day under the pointer, on the time charts.
  function cross(target) {
    var svg = target.ownerSVGElement;
    if (!svg || !target.classList.contains("viz-hit")) return null;
    var line = svg.querySelector(".viz-cross");
    if (!line) {
      line = document.createElementNS(svg.namespaceURI, "line");
      line.setAttribute("class", "viz-cross");
      svg.appendChild(line);
    }
    var x = target.getAttribute("data-x");
    var top = Number(target.getAttribute("y"));
    line.setAttribute("x1", x);
    line.setAttribute("x2", x);
    line.setAttribute("y1", String(top));
    line.setAttribute("y2", String(top + Number(target.getAttribute("height"))));
    return line;
  }

  // Dates sort as dates, numbers (with %, pp, +, − and thousands commas) as numbers,
  // anything else as text after them.
  function key(cell) {
    var text = (cell ? cell.textContent : "").trim().replace(/−/g, "-");
    if (DATE.test(text)) return [1, text];
    var match = text.match(NUMBER);
    if (match) return [0, parseFloat(match[0].replace(/,/g, ""))];
    return [2, text];
  }

  function compare(a, b) {
    if (a[0] !== b[0]) return a[0] - b[0];
    if (a[0] === 0) return a[1] - b[1];
    return a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0;
  }

  // Tables with a header and at least two rows sort by a column when its header is
  // pressed; pressing again reverses the order.
  function sortable(container) {
    container.querySelectorAll("table").forEach(function (table) {
      var head = table.tHead;
      var body = table.tBodies[0];
      if (table.hasAttribute("data-viz-sort") || !head || !body || body.rows.length < 2) return;
      var cells = head.rows[0].cells;
      var named = Array.prototype.some.call(cells, function (th) {
        return th.textContent.trim() !== "";
      });
      if (!named) return;
      table.setAttribute("data-viz-sort", "");
      Array.prototype.forEach.call(cells, function (th, column) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "viz-sort";
        while (th.firstChild) button.appendChild(th.firstChild);
        th.appendChild(button);
        button.addEventListener("click", function () {
          var descending = th.getAttribute("aria-sort") === "ascending";
          Array.prototype.forEach.call(cells, function (other) {
            other.removeAttribute("aria-sort");
          });
          th.setAttribute("aria-sort", descending ? "descending" : "ascending");
          var rows = Array.prototype.slice.call(body.rows);
          rows.sort(function (a, b) {
            var order = compare(key(a.cells[column]), key(b.cells[column]));
            return descending ? -order : order;
          });
          rows.forEach(function (row) {
            body.appendChild(row);
          });
        });
      });
    });
  }

  // With two or more metrics, buttons over each block of charts show one metric's
  // figures; every block follows the same choice. Figures with no metric always show.
  function pickers(container) {
    var roots = Array.prototype.slice.call(container.querySelectorAll(".viz-root"));
    var names = [];
    roots.forEach(function (root) {
      root.querySelectorAll("[data-metric]").forEach(function (figure) {
        var name = figure.getAttribute("data-metric");
        if (names.indexOf(name) < 0) names.push(name);
      });
    });
    if (names.length < 2) return;

    function show(choice) {
      container.querySelectorAll(".viz-root [data-metric]").forEach(function (figure) {
        figure.hidden = choice !== "" && figure.getAttribute("data-metric") !== choice;
      });
      container.querySelectorAll(".viz-picker button").forEach(function (button) {
        button.setAttribute("aria-pressed", String(button.getAttribute("data-choice") === choice));
      });
    }

    roots.forEach(function (root) {
      if (root.querySelector(":scope > .viz-picker") || !root.querySelector("[data-metric]")) {
        return;
      }
      var bar = document.createElement("div");
      bar.className = "viz-picker";
      bar.setAttribute("role", "group");
      bar.setAttribute("aria-label", root.getAttribute("data-label") || "");
      [""].concat(names).forEach(function (name) {
        var button = document.createElement("button");
        button.type = "button";
        button.setAttribute("data-choice", name);
        button.textContent = name || root.getAttribute("data-all") || "";
        button.addEventListener("click", function () {
          show(name);
        });
        bar.appendChild(button);
      });
      root.insertBefore(bar, root.firstChild);
    });
    show("");
  }

  // Printing shows what is folded (D-73), then folds it again.
  var unfolded = [];
  window.addEventListener("beforeprint", function () {
    unfolded = Array.prototype.slice.call(document.querySelectorAll("details:not([open])"));
    unfolded.forEach(function (part) {
      part.setAttribute("open", "");
    });
  });
  window.addEventListener("afterprint", function () {
    unfolded.forEach(function (part) {
      part.removeAttribute("open");
    });
    unfolded = [];
  });

  window.expcopilotReport = function (container) {
    if (!container) return;
    tips(container);
    sortable(container);
    pickers(container);
    if (!container.hasAttribute("data-viz-listening")) {
      container.setAttribute("data-viz-listening", "");
      listen(container);
    }
  };
})();

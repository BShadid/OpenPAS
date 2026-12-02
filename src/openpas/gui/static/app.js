// Adds and removes rows in table editors, and shows or hides optional sections.
(function () {
  var next = 1000;
  document.querySelectorAll("form").forEach(function (form) {
    var table = form.querySelector("[data-rows] tbody");
    var template = form.querySelector("template[data-row-template]");
    function renumber() {
      if (!table) return;
      table.querySelectorAll("td.idx").forEach(function (td, i) { td.textContent = i + 1; });
    }
    form.addEventListener("click", function (e) {
      if (e.target.matches("[data-remove]")) {
        e.target.closest("tr").remove();
        renumber();
      } else if (e.target.matches("[data-add]") && table && template) {
        var html = template.innerHTML.split("__i__").join(String(next++));
        table.insertAdjacentHTML("beforeend", html);
        renumber();
        var first = table.lastElementChild.querySelector("input:not([type=hidden]), select");
        if (first) first.focus();
      }
    });
    renumber();
    var toggle = form.querySelector("[data-toggle]");
    if (toggle) {
      var target = document.getElementById(toggle.dataset.toggle);
      toggle.addEventListener("change", function () { target.hidden = !toggle.checked; });
    }
  });
})();

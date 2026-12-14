(function () {
  var form = document.querySelector("#book-form");
  if (!form) return;

  var select = form.querySelector("[name=format]");
  var cards = document.querySelectorAll(".format");
  var picked = document.querySelector("#picked");
  var status = document.querySelector("#form-status");
  var result = document.querySelector("#result");
  var reset = document.querySelector("#result-reset");
  var button = form.querySelector("[type=submit]");
  var buttonLabel = button.textContent;

  function titleFor(value) {
    var card = document.querySelector('.format[data-format="' + CSS.escape(value) + '"]');
    if (!card) return "";
    var node = card.querySelector(".format-title");
    return node ? node.textContent.trim() : "";
  }

  function highlight(value) {
    cards.forEach(function (card) {
      var on = card.dataset.format === value;
      card.classList.toggle("is-selected", on);
      if (on) card.setAttribute("aria-current", "true");
      else card.removeAttribute("aria-current");
    });
    var title = titleFor(value);
    if (title) {
      picked.textContent = "Выбрано: " + title;
      picked.hidden = false;
    } else {
      picked.textContent = "";
      picked.hidden = true;
    }
  }

  cards.forEach(function (card) {
    card.addEventListener("click", function () {
      select.value = card.dataset.format;
      highlight(select.value);
    });
  });

  select.addEventListener("change", function () {
    highlight(select.value);
  });

  function fieldOf(name) {
    return form.querySelector('[data-for="' + name + '"]');
  }

  function clearErrors() {
    form.querySelectorAll(".err").forEach(function (node) {
      node.textContent = "";
    });
    form.querySelectorAll(".has-error").forEach(function (node) {
      node.classList.remove("has-error");
    });
    status.textContent = "";
  }

  function showErrors(errors) {
    var first = null;
    Object.keys(errors).forEach(function (name) {
      var slot = fieldOf(name);
      if (!slot) {
        status.textContent = errors[name];
        return;
      }
      slot.textContent = errors[name];
      var label = slot.closest("label");
      if (label) label.classList.add("has-error");
      if (!first) first = label || slot;
    });
    if (!Object.keys(errors).length) {
      status.textContent = "Не удалось отправить заявку. Попробуйте ещё раз.";
    }
    if (first && first.scrollIntoView) first.scrollIntoView({ block: "center" });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    clearErrors();
    button.disabled = true;
    button.textContent = "Отправляю…";

    var payload = {
      name: form.elements.name.value,
      phone: form.elements.phone.value,
      email: form.elements.email.value,
      format: select.value,
      day: form.elements.day.value,
      time_slot: form.elements.time_slot.value,
      comment: form.elements.comment.value,
      consent: form.elements.consent.checked ? "yes" : "",
      gotcha: form.elements.gotcha.value
    };

    fetch("/api/bookings", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload)
    })
      .then(function (response) {
        return response.json().then(function (data) {
          return { ok: response.ok, status: response.status, data: data };
        });
      })
      .then(function (resultPack) {
        var data = resultPack.data || {};
        if (!resultPack.ok || !data.ok) {
          showErrors(data.errors || {});
          if (resultPack.status === 429) {
            status.textContent = "Слишком много заявок подряд. Напишите чуть позже.";
          }
          return;
        }
        form.hidden = true;
        result.hidden = false;
      })
      .catch(function () {
        status.textContent = "Нет связи с сервером. Откройте сайт через python3 server.py, а не как файл.";
      })
      .finally(function () {
        button.disabled = false;
        button.textContent = buttonLabel;
      });
  });

  var dayInput = form.elements.day;
  if (dayInput && dayInput.type === "date") {
    var start = new Date();
    var end = new Date();
    end.setDate(end.getDate() + 60);
    var iso = function (moment) {
      var month = String(moment.getMonth() + 1).padStart(2, "0");
      var date = String(moment.getDate()).padStart(2, "0");
      return moment.getFullYear() + "-" + month + "-" + date;
    };
    dayInput.min = iso(start);
    dayInput.max = iso(end);
  }

  if (reset) {
    reset.addEventListener("click", function () {
      form.reset();
      highlight("");
      clearErrors();
      result.hidden = true;
      form.hidden = false;
      var name = form.querySelector("[name=name]");
      if (name) name.focus();
    });
  }
})();

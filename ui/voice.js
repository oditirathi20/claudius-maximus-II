// Voice for the web page. Uses the browser's own speech features (Chrome or Edge);
// nothing here is sent to our server except the text you end up with.
(function () {
  var form = document.getElementById("askform");
  var input = document.getElementById("q");
  var mic = document.getElementById("mic");
  var auto = document.getElementById("autosend");
  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  if (mic) {
    if (!Recognition) {
      mic.disabled = true;
      mic.title = "Voice input needs Chrome or Edge";
    } else {
      var listening = null;
      mic.addEventListener("click", function () {
        if (listening) {
          listening.stop();
          return;
        }
        var heard = "";
        listening = new Recognition();
        listening.lang = "en-US";
        listening.interimResults = true;
        listening.continuous = false;
        mic.classList.add("live");
        mic.textContent = "Listening… (click to stop)";
        listening.onresult = function (event) {
          heard = "";
          for (var i = 0; i < event.results.length; i++) heard += event.results[i][0].transcript;
          input.value = heard;
        };
        listening.onerror = function (event) {
          mic.title = "Voice problem: " + event.error;
        };
        listening.onend = function () {
          listening = null;
          mic.classList.remove("live");
          mic.textContent = "🎤 Speak";
          if (heard.trim() && auto && auto.checked) {
            var mode = document.createElement("input");
            mode.type = "hidden";
            mode.name = "mode";
            mode.value = "auto";
            form.appendChild(mode);
            form.submit();
          }
        };
        listening.start();
      });
    }
  }

  var buttons = document.querySelectorAll("[data-say]");
  Array.prototype.forEach.call(buttons, function (button) {
    if (!window.speechSynthesis) {
      button.style.display = "none";
      return;
    }
    button.addEventListener("click", function () {
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(new SpeechSynthesisUtterance(button.getAttribute("data-say")));
    });
  });
})();

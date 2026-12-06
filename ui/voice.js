// Voice for the web page. Uses the browser's own speech features; nothing is sent to
// our server except the text you end up with. Problems are shown next to the button.
(function () {
  var form = document.getElementById("askform");
  var input = document.getElementById("q");
  var mic = document.getElementById("mic");
  var auto = document.getElementById("autosend");
  var note = document.getElementById("micnote");
  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  function say(text) {
    if (note) note.textContent = text || "";
  }

  var reasons = {
    "not-allowed": "The microphone is blocked. Click the lock icon in the address bar, allow the microphone, then try again.",
    "service-not-allowed": "The browser's speech service is blocked. Allow the microphone in the address bar.",
    "network": "Chrome's speech service needs an internet connection and could not be reached.",
    "no-speech": "I did not hear anything. Check your microphone and try again.",
    "audio-capture": "No microphone was found. Plug one in or choose it in the browser settings.",
    "language-not-supported": "This browser does not support that language for speech.",
    "aborted": ""
  };

  if (mic) {
    var host = location.hostname;
    var local = host === "localhost" || host === "127.0.0.1" || host === "[::1]" || location.protocol === "https:";
    if (!Recognition) {
      mic.disabled = true;
      say("Voice needs Chrome or Edge (not Firefox, Safari or Brave). You can still type.");
    } else if (!local) {
      mic.disabled = true;
      say("Voice only works when the page is opened as http://localhost:8765. You can still type.");
    } else {
      var listening = null;
      mic.addEventListener("click", function () {
        if (listening) {
          listening.stop();
          return;
        }
        var heard = "";
        var failed = false;
        say("");
        try {
          listening = new Recognition();
        } catch (error) {
          say("Voice could not start in this browser. You can still type.");
          listening = null;
          return;
        }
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
          failed = true;
          var text = reasons[event.error];
          say(text === undefined ? "Voice problem (" + event.error + "). You can still type." : text);
        };
        listening.onend = function () {
          listening = null;
          mic.classList.remove("live");
          mic.textContent = "🎤 Speak";
          if (!heard.trim() && !failed) say("I did not catch anything. Try again, or type.");
          if (heard.trim() && auto && auto.checked) {
            var mode = document.createElement("input");
            mode.type = "hidden";
            mode.name = "mode";
            mode.value = "auto";
            form.appendChild(mode);
            form.submit();
          }
        };
        try {
          listening.start();
        } catch (error) {
          listening = null;
          mic.classList.remove("live");
          mic.textContent = "🎤 Speak";
          say("Voice could not start. Reload the page and try again.");
        }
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

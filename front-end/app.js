/* AI Photo Album frontend.
 * Uses the API Gateway generated SDK (apigClient) for:
 *   GET /search?q=...          -> LF2 (Lex + OpenSearch)
 *   PUT /photos/{object}       -> S3 proxy into the photos bucket (B2),
 *                                 custom labels in x-amz-meta-customLabels
 * Extra credit: voice search with the browser's speech recognition (Web Speech API).
 */
(function () {
  "use strict";

  var cfg = window.APP_CONFIG || {};

  // The generated SDK deep-copies request bodies, which breaks binary uploads.
  // Pass Blobs / ArrayBuffers through untouched.
  var sdkCopy = apiGateway.core.utils.copy;
  apiGateway.core.utils.copy = function (obj) {
    if (obj instanceof Blob || obj instanceof ArrayBuffer) return obj;
    return sdkCopy(obj);
  };
  var apigClient = apigClientFactory.newClient({ apiKey: cfg.apiKey });

  var $ = function (id) { return document.getElementById(id); };
  var searchForm = $("search-form");
  var searchInput = $("search-input");
  var resultsEl = $("results");
  var resultsTitle = $("results-title");
  var keywordsEl = $("keywords");

  // ---------------------------------------------------------------- search
  function search(query) {
    query = (query || "").trim();
    if (!query) return;
    resultsTitle.textContent = "Searching…";
    keywordsEl.textContent = "";

    apigClient.searchGet({ q: query }, {}, {})
      .then(function (res) {
        var data = typeof res.data === "string" ? JSON.parse(res.data) : res.data;
        render(query, data.results || [], data.keywords || []);
      })
      .catch(function (err) {
        console.error(err);
        resultsTitle.textContent = "Search failed";
        resultsEl.innerHTML = '<p class="empty">Something went wrong. Please try again.</p>';
      });
  }

  function render(query, results, keywords) {
    resultsTitle.textContent = results.length + (results.length === 1 ? " photo" : " photos") + " for “" + query + "”";
    keywordsEl.textContent = keywords.length ? "Keywords from Lex: " + keywords.join(", ") : "";
    resultsEl.innerHTML = "";
    if (!results.length) {
      resultsEl.innerHTML = '<p class="empty">No photos matched. Try another word or upload a photo with that label.</p>';
      return;
    }
    var stems = keywords.map(stem);
    results.forEach(function (photo) {
      var card = document.createElement("figure");
      card.className = "photo";
      var img = document.createElement("img");
      img.src = photo.url;
      img.loading = "lazy";
      img.alt = (photo.labels || []).slice(0, 5).join(", ");
      card.appendChild(img);

      var labels = document.createElement("div");
      labels.className = "labels";
      (photo.labels || []).forEach(function (label) {
        var chip = document.createElement("span");
        chip.className = "chip";
        if (stems.some(function (s) { return label.toLowerCase().split(/\s+/).map(stem).indexOf(s) !== -1; })) {
          chip.className += " match";
        }
        chip.textContent = label;
        labels.appendChild(chip);
      });
      card.appendChild(labels);

      var name = document.createElement("figcaption");
      name.className = "name";
      name.textContent = decodeURIComponent(photo.url.split("/").pop());
      card.appendChild(name);
      resultsEl.appendChild(card);
    });
  }

  function stem(word) {
    word = word.toLowerCase();
    if (/ies$/.test(word)) return word.slice(0, -3) + "y";
    if (/(ches|shes|xes|ses)$/.test(word)) return word.slice(0, -2);
    if (/s$/.test(word) && !/ss$/.test(word)) return word.slice(0, -1);
    return word;
  }

  searchForm.addEventListener("submit", function (e) {
    e.preventDefault();
    search(searchInput.value);
  });

  // ---------------------------------------------------------- voice search
  var micBtn = $("mic-btn");
  var voiceStatus = $("voice-status");
  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  var recognizer = null;
  var listening = false;

  if (!Recognition) {
    micBtn.title = "Voice search is not supported in this browser (use Chrome or Edge)";
  }

  micBtn.addEventListener("click", function () {
    if (!Recognition) {
      voiceStatus.textContent = "Voice search needs a browser with speech recognition (Chrome, Edge or Safari).";
      return;
    }
    if (listening) { recognizer.stop(); return; }

    recognizer = new Recognition();
    recognizer.lang = "en-US";
    recognizer.interimResults = true;
    recognizer.maxAlternatives = 1;

    recognizer.onstart = function () {
      listening = true;
      micBtn.classList.add("listening");
      voiceStatus.textContent = "Listening… say something like “show me dogs and cats”";
    };
    recognizer.onresult = function (event) {
      var transcript = "";
      var isFinal = false;
      for (var i = event.resultIndex; i < event.results.length; i++) {
        transcript += event.results[i][0].transcript;
        if (event.results[i].isFinal) isFinal = true;
      }
      searchInput.value = transcript;
      if (isFinal) {
        voiceStatus.textContent = "Heard: “" + transcript + "”";
        search(transcript);
      }
    };
    recognizer.onerror = function (event) {
      voiceStatus.textContent = event.error === "not-allowed"
        ? "Microphone access was blocked. Allow it in the browser to use voice search."
        : "Voice error: " + event.error;
    };
    recognizer.onend = function () {
      listening = false;
      micBtn.classList.remove("listening");
    };
    recognizer.start();
  });

  // ---------------------------------------------------------------- upload
  var uploadForm = $("upload-form");
  var fileInput = $("file-input");
  var preview = $("preview");
  var dropText = $("drop-text");
  var dropZone = $("drop-zone");
  var chipBox = $("chip-box");
  var labelInput = $("label-input");
  var uploadBtn = $("upload-btn");
  var uploadStatus = $("upload-status");
  var customLabels = [];

  function showPreview(file) {
    if (!file) return;
    preview.src = URL.createObjectURL(file);
    preview.hidden = false;
    dropText.hidden = true;
  }
  fileInput.addEventListener("change", function () { showPreview(fileInput.files[0]); });
  ["dragenter", "dragover"].forEach(function (t) {
    dropZone.addEventListener(t, function () { dropZone.classList.add("dragover"); });
  });
  ["dragleave", "drop"].forEach(function (t) {
    dropZone.addEventListener(t, function () { dropZone.classList.remove("dragover"); });
  });
  dropZone.addEventListener("drop", function () { setTimeout(function () { showPreview(fileInput.files[0]); }, 0); });

  function renderChips() {
    Array.prototype.slice.call(chipBox.querySelectorAll(".chip")).forEach(function (c) { c.remove(); });
    customLabels.forEach(function (label, i) {
      var chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = label;
      var x = document.createElement("button");
      x.type = "button";
      x.setAttribute("aria-label", "Remove " + label);
      x.textContent = "×";
      x.addEventListener("click", function () { customLabels.splice(i, 1); renderChips(); });
      chip.appendChild(x);
      chipBox.insertBefore(chip, labelInput);
    });
  }
  function addLabelsFromInput() {
    labelInput.value.split(",").forEach(function (raw) {
      var label = raw.trim();
      if (label && customLabels.indexOf(label) === -1) customLabels.push(label);
    });
    labelInput.value = "";
    renderChips();
  }
  labelInput.addEventListener("keydown", function (e) {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addLabelsFromInput(); }
    if (e.key === "Backspace" && !labelInput.value && customLabels.length) { customLabels.pop(); renderChips(); }
  });
  labelInput.addEventListener("blur", addLabelsFromInput);

  function setStatus(text, kind) {
    uploadStatus.textContent = text;
    uploadStatus.className = "status" + (kind ? " " + kind : "");
  }

  uploadForm.addEventListener("submit", function (e) {
    e.preventDefault();
    addLabelsFromInput();
    var file = fileInput.files[0];
    if (!file) { setStatus("Choose a photo first.", "err"); return; }

    var safeName = file.name.replace(/[^A-Za-z0-9._-]/g, "_");
    var objectKey = Date.now() + "-" + safeName;
    var contentType = file.type || "image/jpeg";
    var params = {
      object: objectKey,
      "Content-Type": contentType,
      "x-amz-meta-customLabels": customLabels.join(", ")
    };

    uploadBtn.disabled = true;
    setStatus("Uploading…");
    // The generated SDK drops bodies with no own enumerable keys (true for every
    // File/Blob), so tag the file with one; axios still sends the raw binary.
    file.sdkBinaryBody = true;
    Promise.resolve(file)
      .then(function (body) {
        return apigClient.photosObjectPut(params, body, {});
      })
      .then(function () {
        setStatus("Uploaded " + objectKey + ". Indexing takes a few seconds.", "ok");
        uploadForm.reset();
        customLabels = [];
        renderChips();
        preview.hidden = true;
        dropText.hidden = false;
      })
      .catch(function (err) {
        console.error(err);
        setStatus("Upload failed: " + (err && err.status ? err.status : "network error"), "err");
      })
      .then(function () { uploadBtn.disabled = false; });
  });
})();

// The preview and the saved figure use the same Agent C compositor.
(() => {
  const byId = (id) => document.getElementById(id);
  const dialog = byId("paperFigure");
  const list = byId("paperSources");
  const sourceSearch = byId("paperSourceSearch");
  const selectionCount = byId("paperSelectionCount");
  const noSources = byId("paperNoSources");
  let preview = byId("paperPreview");
  const draft = byId("paperDraft");
  const rows = new Map();
  const panels = new Map();
  let dragged, pendingPreview;
  const download = byId("paperDownload");
  const save = byId("paperSave");
  const status = byId("paperStatus");
  let sessionId, files, request, timer, url, revision = 0, saving = false;
  let selected = [];
  let customLabels = new Map(), previewHash = "", history = [], zoom = 100, opening = 0;
  let previewBlob, pngSnapshot;
  let preserveSources = new Set();
  const controls = [...byId("paperControls").querySelectorAll("select, input")];
  const labelMode = byId("paperLabels");
  const canvas = byId("paperCanvas");
  const textLayer = byId("paperTextLayer");
  const textSelect = byId("paperTextSelect");
  const textEditor = byId("paperTextEditor");
  const textFields = [...textEditor.querySelectorAll("select, input, textarea, button")];
  const fonts = {
    sans: "Arial, 'Noto Sans CJK SC', sans-serif",
    serif: "'Times New Roman', 'Noto Serif CJK SC', serif",
    helvetica: "Helvetica, Arial, 'Noto Sans CJK SC', sans-serif",
    noto_sans: "'Noto Sans CJK SC', 'Noto Sans', sans-serif",
    noto_serif: "'Noto Serif CJK SC', 'Noto Serif', serif",
    mono: "'Courier New', 'Noto Sans Mono CJK SC', monospace",
  };
  let annotations = [], activeText = -1;
  byId("paperTextFont").append(...[...byId("paperFont").options].map(option => option.cloneNode(true)));
  const gap = byId("paperGap");
  const undo = byId("paperUndo");
  const png = byId("paperPng");

  function remember() {
    const entry = JSON.stringify([selected, [...customLabels], controls.map(el => el.value), annotations, [...preserveSources]]);
    if (entry !== history.at(-1)) {
      history.push(entry);
      if (history.length > 60) history.shift();
    }
    undo.disabled = saving || history.length < 2;
  }

  function undoLayout() {
    if (saving || history.length < 2) return;
    history.pop();
    const [sources, labels, values, texts, preserved] = JSON.parse(history.at(-1));
    preserveSources = new Set(preserved || []);
    annotations = texts;
    activeText = Math.min(activeText, annotations.length - 1);
    drawTextEditor();
    selected = sources;
    customLabels = new Map(labels);
    controls.forEach((el, i) => { el.value = values[i]; });
    drawList();
    refresh();
    undo.disabled = history.length < 2;
  }

  function setZoom(value) {
    zoom = Math.min(300, Math.max(50, value));
    canvas.style.setProperty("--paper-zoom", zoom + "%");
    byId("paperScale").value = zoom + "%";
    byId("paperZoomOut").disabled = zoom === 50;
    byId("paperZoomIn").disabled = zoom === 300;
  }

  function automaticLabel(index, mode) {
    return mode === "num" ? String(index + 1) : String.fromCharCode((mode === "lower" ? 97 : 65) + index);
  }

  function clearPreview() {
    clearTimeout(timer);
    pendingPreview = null;
    draft.hidden = true;
    textLayer.replaceChildren();
    revision += 1;
    save.disabled = true;
    preview.hidden = download.hidden = png.hidden = byId("paperZoom").hidden = true;
    preview.removeAttribute("src");
    download.removeAttribute("href");
    if (url) URL.revokeObjectURL(url);
    url = null;
    previewBlob = pngSnapshot = null;
    previewHash = "";
  }

  function payload() {
    return {
      sources: selected.slice(),
      cols: Number(byId("paperCols").value) || null,
      font_pt: Number(byId("paperSize").value),
      font_family: byId("paperFont").value,
      label_mode: labelMode.value,
      custom_labels: labelMode.value === "custom"
        ? Object.fromEntries(selected.filter(name => customLabels.has(name)).map(name => [name, customLabels.get(name)]))
        : undefined,
      label_font_size: Number(byId("paperSize").value) * 300 / 72,
      annotations: structuredClone(annotations),
      preserve_sources: selected.filter(name => preserveSources.has(name)),
      gap: gap.value !== "" ? Math.round(Number(gap.value) * 300 / 25.4) : undefined,
    };
  }

  async function post(body, persist, signal) {
    const query = new URLSearchParams({ save: String(persist) });
    if (persist && previewHash) query.set("preview_hash", previewHash);
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/paper-figure?${query}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body), signal,
    });
    if (!res.ok) {
      const detail = (await res.json().catch(() => ({}))).detail;
      const error = new Error(typeof detail === "string" ? detail : t("err.requestFailed", { status: res.status }));
      error.status = res.status;
      throw error;
    }
    return res;
  }

  // This layout uses the original panels while the server applies print fonts.
  // Keep their image nodes alive when labels or panel order change.
  function showDraft(body) {
    const count = body.sources.length;
    const cols = Math.min(count, body.cols || (count <= 5 ? 2 : Math.ceil(Math.sqrt(count))));
    // Mirror the 180 mm page and 9 pt margins of the print compositor.
    const pageWidth = 180 * 72 / 25.4;
    const innerWidth = pageWidth - 18;
    const gutter = (body.gap ?? 24) * 72 / 300;
    draft.style.setProperty("--panel-gap", (gutter / innerWidth * 100) + "%");
    const cellPercent = (innerWidth - (cols - 1) * gutter) / cols / innerWidth * 100;
    draft.style.setProperty("--panel-width", cellPercent + "%");
    draft.style.setProperty("--panel-height", (cellPercent * 1.3) + "cqw");
    draft.style.fontFamily = fonts[body.font_family];
    const pt = body.label_font_size == null ? body.font_pt + 1 : body.label_font_size * 72 / 300;
    draft.style.setProperty("--label-size", (pt / innerWidth * 100) + "cqw");
    for (const [name, panel] of panels) {
      if (!selected.includes(name)) {
        panel.remove();
        panels.delete(name);
      }
    }
    body.sources.forEach((name, i) => {
      let panel = panels.get(name);
      if (!panel) {
        panel = document.createElement("div");
        const img = document.createElement("img");
        img.decoding = "async";
        img.alt = name.split("/").pop();
        img.src = workspaceFileUrl(sessionId, name);
        panel.append(document.createElement("b"), img);
        panels.set(name, panel);
      }
      const label = panel.firstElementChild;
      label.hidden = body.label_mode === "none";
      label.textContent = body.custom_labels?.[name] ?? automaticLabel(i, body.label_mode);
      if (draft.children[i] !== panel) draft.insertBefore(panel, draft.children[i] || null);
    });
    draft.hidden = byId("paperZoom").hidden = false;
    drawTextLayer();
  }

  function drawTextEditor() {
    textSelect.replaceChildren(new Option(t("paper.chooseText"), "-1"));
    annotations.forEach((item, i) => textSelect.add(new Option(
      `${i + 1}. ${item.text.slice(0, 35) || t("paper.blankText")}`, String(i))));
    textSelect.value = String(activeText);
    textSelect.disabled = saving || !annotations.length;
    byId("paperAddText").disabled = saving || annotations.length >= 30 || !selected.length;
    textEditor.hidden = activeText < 0;
    textFields.forEach(field => { field.disabled = saving; });
    if (activeText < 0) return;
    const item = annotations[activeText];
    byId("paperTextContent").value = item.text;
    byId("paperTextFont").value = item.font_family;
    byId("paperTextSize").value = item.font_pt;
    byId("paperTextColor").value = item.color;
  }

  function selectText(index) {
    activeText = index;
    drawTextEditor();
    drawTextLayer();
  }

  function drawTextLayer() {
    const focused = document.activeElement?.closest(".paper-annotation");
    const focusIndex = focused ? Number(focused.dataset.index) : -1;
    textLayer.replaceChildren();
    if (!selected.length) return;
    annotations.forEach((item, i) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "paper-annotation";
      button.classList.toggle("selected", i === activeText);
      button.dataset.index = i;
      button.textContent = item.text || t("paper.blankText");
      button.setAttribute("aria-label", t("paper.editText", { n: i + 1 }));
      button.style.left = item.x * 100 + "%";
      button.style.top = item.y * 100 + "%";
      button.style.fontFamily = fonts[item.font_family];
      button.style.fontSize = (item.font_pt / (180 * 72 / 25.4) * 100) + "cqw";
      button.style.color = item.color;
      button.disabled = saving;
      button.onclick = () => selectText(i);
      button.onkeydown = event => {
        const directions = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        if (!directions[event.key] || saving) return;
        event.preventDefault();
        const [dx, dy] = directions[event.key];
        item.x = Math.min(.98, Math.max(0, item.x + dx * .005));
        item.y = Math.min(.98, Math.max(0, item.y + dy * .005));
        activeText = i;
        remember();
        refresh();
        textLayer.children[i]?.focus({ preventScroll: true });
      };
      textLayer.append(button);
    });
    if (focusIndex >= 0) textLayer.children[focusIndex]?.focus({ preventScroll: true });
  }

  byId("paperAddText").onclick = () => {
    if (saving || annotations.length >= 30) return;
    annotations.push({ text: t("paper.newText"), x: .08, y: .08,
      font_family: byId("paperFont").value, font_pt: Number(byId("paperSize").value), color: "#222222" });
    activeText = annotations.length - 1;
    drawTextEditor();
    remember();
    refresh();
    byId("paperTextContent").focus();
    byId("paperTextContent").select();
  };
  textSelect.onchange = () => selectText(Number(textSelect.value));
  function deleteSelectedText() {
    if (saving || activeText < 0) return;
    annotations.splice(activeText, 1);
    activeText = Math.min(activeText, annotations.length - 1);
    drawTextEditor();
    remember();
    refresh();
    (textLayer.children[activeText] || canvas).focus({ preventScroll: true });
  }
  byId("paperDeleteText").onclick = deleteSelectedText;
  textEditor.addEventListener("input", () => {
    if (saving || activeText < 0) return;
    const size = Number(byId("paperTextSize").value);
    if (!byId("paperTextSize").checkValidity() || size < 6 || size > 36) {
      clearPreview();
      showDraft(payload());
      status.textContent = t("paper.textInvalid");
      return;
    }
    Object.assign(annotations[activeText], { text: byId("paperTextContent").value,
      font_family: byId("paperTextFont").value, font_pt: size, color: byId("paperTextColor").value });
    textSelect.options[activeText + 1].textContent = `${activeText + 1}. ${annotations[activeText].text.slice(0, 35)}`;
    refresh("", true);
  });
  textEditor.addEventListener("change", remember);

  // Capture on the layer so a pointer drag survives replacing the draft nodes.
  let textDrag;
  textLayer.addEventListener("pointerdown", event => {
    const button = event.target.closest(".paper-annotation");
    if (!button || saving || event.button !== 0) return;
    event.preventDefault();
    activeText = Number(button.dataset.index);
    drawTextEditor();
    const item = annotations[activeText];
    const bounds = canvas.getBoundingClientRect();
    textDrag = { x: event.clientX, y: event.clientY, left: item.x, top: item.y, bounds, moved: false };
    textLayer.setPointerCapture(event.pointerId);
  });
  textLayer.addEventListener("pointermove", event => {
    if (!textDrag) return;
    if (!textDrag.moved && Math.hypot(event.clientX - textDrag.x, event.clientY - textDrag.y) < 3) return;
    if (!textDrag.moved) {
      textDrag.moved = true;
      // Disable exports at the first movement, with immediate local feedback.
      clearPreview();
      showDraft(payload());
    }
    const item = annotations[activeText];
    item.x = Math.max(0, Math.min(.98, textDrag.left + (event.clientX - textDrag.x) / textDrag.bounds.width));
    item.y = Math.max(0, Math.min(.98, textDrag.top + (event.clientY - textDrag.y) / textDrag.bounds.height));
    const button = textLayer.children[activeText];
    button.style.left = item.x * 100 + "%";
    button.style.top = item.y * 100 + "%";
  });
  function finishTextDrag() {
    if (!textDrag) return;
    const moved = textDrag.moved;
    textDrag = null;
    drawTextLayer();
    if (moved) { remember(); refresh(); }
    textLayer.children[activeText]?.focus({ preventScroll: true });
  }
  textLayer.addEventListener("pointerup", finishTextDrag);
  textLayer.addEventListener("pointercancel", finishTextDrag);

  async function renderLatestPreview() {
    if (request || !pendingPreview) return;
    const { body, seq, notice } = pendingPreview;
    pendingPreview = null;
    const controller = new AbortController();
    request = controller;
    let candidateUrl;
    try {
      const res = await post(body, false, controller.signal);
      const blob = await res.blob();
      if (seq !== revision || currentSessionId !== sessionId) return;
      // Decode offscreen so a subsequent edit cannot interrupt this image's
      // decoder and hold the next network request behind it.
      request = null;
      const next = preview.cloneNode(false);
      candidateUrl = URL.createObjectURL(blob);
      next.src = candidateUrl;
      await next.decode();
      if (seq !== revision || currentSessionId !== sessionId) return;
      preview.replaceWith(next);
      preview = next;
      previewHash = res.headers.get("X-Preview-Hash");
      previewBlob = blob;
      url = candidateUrl;
      candidateUrl = null;
      draft.hidden = true;
      preview.hidden = download.hidden = png.hidden = byId("paperZoom").hidden = false;
      download.href = url;
      save.disabled = false;
      drawTextLayer();
      const fixed = (res.headers.get("X-Panel-Text") || "").split(",")
        .flatMap((value, i) => value === "0" ? [body.sources[i].split("/").pop()] : []);
      const description = fixed.length ? t("paper.originalSummary", { count: selected.length, originalCount: fixed.length })
        : t("paper.ready", { count: selected.length });
      status.textContent = notice ? notice + " " + description : description;
    } catch (err) {
      if (seq === revision && err.name !== "AbortError") status.textContent = err.message;
    } finally {
      if (candidateUrl) URL.revokeObjectURL(candidateUrl);
      if (request === controller) {
        request = null;
        void renderLatestPreview();
      }
    }
  }

  function refresh(notice = "", typing = false) {
    clearPreview();
    byId("paperAddText").disabled = saving || annotations.length >= 30 || !selected.length;
    const body = payload();
    byId("paperEmpty").hidden = selected.length !== 0;
    status.textContent = "";
    if (!selected.length) return;
    if (selected.length > 12) {
      status.textContent = t("paper.tooMany");
      return;
    }
    if (!gap.checkValidity()) {
      status.textContent = t("paper.spacingInvalid");
      return;
    }
    if (!byId("paperSize").checkValidity() || body.font_pt < 6 || body.font_pt > 14) {
      status.textContent = t("paper.sizeInvalid");
      return;
    }
    showDraft(body);
    if (activeText >= 0 && (!byId("paperTextSize").checkValidity()
        || Number(byId("paperTextSize").value) < 6 || Number(byId("paperTextSize").value) > 36)) {
      status.textContent = t("paper.textInvalid");
      return;
    }
    if (selected.length === 1) {
      status.textContent = t("paper.oneMore");
      return;
    }
    status.textContent = t("paper.refining");
    const seq = revision;
    timer = setTimeout(() => {
      pendingPreview = { body, seq, notice };
      void renderLatestPreview();
    }, typing ? 120 : 0);
  }

  function updateSourceView() {
    const query = sourceSearch.value.trim().toLocaleLowerCase();
    let visible = 0;
    for (const [name, entry] of rows) {
      const matches = name.toLocaleLowerCase().includes(query);
      entry.row.hidden = !matches;
      if (matches) visible += 1;
    }
    selectionCount.textContent = t("paper.selectedCount", { count: selected.length });
    noSources.hidden = visible > 0;
  }

  function drawList(focusRel) {
    function movePanel(name, destination) {
      const from = selected.indexOf(name);
      if (saving || from < 0 || destination < 0 || destination >= selected.length || from === destination) return;
      selected.splice(from, 1);
      selected.splice(destination, 0, name);
      remember();
      drawList(name);
      refresh();
    }
    const names = [...selected, ...files.filter(name => !selected.includes(name))];
    const container = list.childElementCount ? list : document.createDocumentFragment();
    let cursor = container.firstElementChild;
    for (const [index, name] of names.entries()) {
      const i = index < selected.length ? index : -1;
      let entry = rows.get(name);
      if (!entry) {
        const row = document.createElement("div");
        row.className = "paper-source";
        const label = document.createElement("label");
        const check = document.createElement("input");
        check.type = "checkbox";
        check.onchange = () => {
          if (check.checked) selected.push(name);
          else selected.splice(selected.indexOf(name), 1);
          remember();
          drawList(name);
          refresh();
        };
        const thumb = document.createElement("img");
        thumb.src = workspaceFileUrl(sessionId, name);
        thumb.loading = "lazy";
        thumb.decoding = "async";
        thumb.alt = "";
        const title = document.createElement("span");
        label.title = name;
        label.append(check, thumb, title);
        row.append(label);
        entry = { row, check, thumb, title };
        rows.set(name, entry);
      }
      const { row, check, thumb, title } = entry;
      if (row !== cursor) container.insertBefore(row, cursor);
      cursor = row.nextElementSibling;
      if (name === focusRel) check.focus({ preventScroll: true });
      row.classList.toggle("is-selected", i >= 0);
      check.disabled = saving || (i < 0 && selected.length >= 12);
      // Unselected rows never need editing controls. Keep the entire gallery
      // and its decoded thumbnails intact during ordinary layout changes.
      const state = i < 0 ? "off" : JSON.stringify([i, i === selected.length - 1, saving,
        labelMode.value === "custom", customLabels.get(name), preserveSources.has(name)]);
      if (entry.state === state) continue;
      entry.state = state;
      check.checked = i >= 0;
      thumb.draggable = i >= 0 && !saving;
      title.textContent = (i < 0 ? "" : (i + 1) + ". ") + name.split("/").pop();
      if (name.includes("/")) {
        const folder = document.createElement("small");
        folder.className = "paper-source-path";
        folder.textContent = name.slice(0, name.lastIndexOf("/"));
        title.append(folder);
      }
      while (row.children.length > 1) row.lastChild.remove();
      thumb.ondragstart = thumb.ondragend = row.ondragover = row.ondragleave = row.ondrop = null;
      thumb.title = "";
      if (i >= 0) {
        thumb.title = t("paper.drag");
        thumb.ondragstart = event => {
          dragged = name;
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/plain", name);
        };
        thumb.ondragend = () => {
          dragged = null;
          list.querySelectorAll(".paper-drop").forEach(el => el.classList.remove("paper-drop"));
        };
        row.ondragover = event => {
          if (!dragged || dragged === name) return;
          event.preventDefault();
          event.dataTransfer.dropEffect = "move";
          row.classList.add("paper-drop");
        };
        row.ondragleave = event => {
          if (!row.contains(event.relatedTarget)) row.classList.remove("paper-drop");
        };
        row.ondrop = event => {
          if (!dragged) return;
          event.preventDefault();
          row.classList.remove("paper-drop");
          movePanel(dragged, i);
        };
        for (const step of [-1, 1]) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "secondary-btn";
          btn.textContent = step < 0 ? "↑" : "↓";
          btn.title = t(step < 0 ? "paper.up" : "paper.down", { file: name });
          btn.setAttribute("aria-label", btn.title);
          const dest = i + step;
          btn.disabled = saving || dest < 0 || dest >= selected.length;
          btn.onclick = () => movePanel(name, dest);
          row.append(btn);
        }
        const style = document.createElement("label");
        style.className = "paper-source-style";
        const uniform = document.createElement("input");
        uniform.type = "checkbox";
        uniform.checked = !preserveSources.has(name);
        uniform.disabled = saving;
        uniform.setAttribute("aria-label", t("paper.uniformPanel", { file: name }));
        uniform.onchange = () => {
          if (uniform.checked) preserveSources.delete(name);
          else preserveSources.add(name);
          remember();
          drawList();
          refresh();
        };
        style.append(uniform, document.createTextNode(t("paper.applyFont")));
        row.append(style);
        if (labelMode.value === "custom") {
          const field = document.createElement("input");
          field.type = "text";
          field.className = "paper-custom";
          field.setAttribute("aria-label", t("paper.panelLabel", { file: name }));
          field.placeholder = t("image.mergeLabelNone");
          field.value = customLabels.get(name) ?? automaticLabel(i, "upper");
          field.disabled = saving;
          field.oninput = () => {
            customLabels.set(name, field.value);
            refresh("", true);
          };
          field.onchange = remember;
          row.append(field);
        }
      }
    }
    if (container !== list) list.append(container);
    updateSourceView();
  }

  function loadRecipe(recipe) {
    // The old canvas stored selected/cols/labels at the top level. Chat and
    // paper figures store sources and an options object.
    const canvas = Array.isArray(recipe.selected) && !Array.isArray(recipe.sources);
    const sources = canvas ? recipe.selected : recipe.sources;
    if (!Array.isArray(sources) || !sources.length || !sources.every(name => typeof name === "string")) {
      throw new Error(t("paper.recipeInvalid"));
    }
    selected = [...new Set(sources)];
    const opt = canvas ? recipe : (recipe.options || {});
    const cols = Number(opt.cols);
    if (Number.isInteger(cols) && cols > 0) {
      const select = byId("paperCols");
      if (![...select.options].some(item => item.value === String(cols))) {
        const item = new Option(String(cols), String(cols));
        item.dataset.recipeOption = "1";
        select.add(item);
      }
      select.value = String(cols);
    }
    byId("paperSize").value = opt.font_pt ?? 8;
    byId("paperFont").value = opt.font_family || "sans";
    const mode = (canvas ? opt.labels : opt.label_mode) || "upper";
    const overrides = (canvas ? opt.customLabels : opt.custom_labels) || {};
    // Direct text edits and deleted labels in the old canvas lived in nodes.
    const nodes = canvas && Array.isArray(recipe.nodes) ? recipe.nodes : [];
    const painted = new Map(nodes.filter(n => n?.type === "label").map(n => [n.rel, n.text]));
    const panels = new Set(nodes.filter(n => n?.type === "panel").map(n => n.rel));
    selected.forEach((name, i) => {
      const text = overrides[i] ?? overrides[name];
      if (text != null && (!canvas || mode === "custom")) customLabels.set(name, String(text));
      if (mode !== "none" && panels.has(name)) {
        const displayed = String(painted.get(name) ?? "");
        if (displayed !== (customLabels.get(name) ?? automaticLabel(i, mode))) customLabels.set(name, displayed);
      }
    });
    labelMode.value = mode;
    if (mode !== "none" && mode !== "custom" && customLabels.size) {
      // Historical recipes can override some automatic labels.
      selected.forEach((name, i) => {
        if (!customLabels.has(name)) {
          customLabels.set(name, automaticLabel(i, mode));
        }
      });
      labelMode.value = "custom";
    }
    preserveSources = new Set(opt.preserve_sources || []);
    annotations = structuredClone(opt.annotations || []);
    activeText = -1;
    drawTextEditor();
    if (opt.gap != null) gap.value = (Number(opt.gap) * 25.4 / 300).toFixed(3);
    byId("paperImportNote").hidden = !canvas;
  }

  window.openPaperFigureEditor = async (rel = null, { asPanel = false } = {}) => {
    if (!currentSessionId || isSharedView || saving) return;
    const token = ++opening;
    const owner = currentSessionId;
    sessionId = owner;
    sourceSearch.value = "";
    resetEditorView();
    files = paperSourceFiles.slice();
    preserveSources = new Set(files);
    selected = [];
    customLabels = new Map();
    annotations = [];
    activeText = -1;
    drawTextEditor();
    history = [];
    byId("paperImportNote").hidden = true;
    dialog.querySelector("[data-recipe-option]")?.remove();
    byId("paperCols").value = "";
    byId("paperSize").value = 8;
    byId("paperFont").value = "sans";
    labelMode.value = "upper";
    gap.value = "";
    setZoom(100);
    if (asPanel && rel) {
      selected = [rel];
      preserveSources.add(rel);
      if (!files.includes(rel)) files.push(rel);
    } else if (rel) {
      try {
        const res = await fetch(workspaceFileUrl(owner, rel.replace(/\.(svg|png)$/i, ".merge.json")));
        if (!res.ok) throw new Error(t("image.mergeAgentNeedSidecar"));
        const recipe = await res.json();
        if (token !== opening || owner !== currentSessionId) return;
        loadRecipe(recipe);
      } catch (err) {
        if (token === opening && owner === currentSessionId) setStatus(err.message);
        return;
      }
    }
    files = [...new Set([...files, ...selected])];
    remember();
    drawList();
    refresh();
    if (!dialog.open) dialog.showModal();
  };

  async function printPng(blob) {
    // pHYs, 11811 pixels/metre on each axis (300 dpi), including its PNG CRC.
    // Canvas encoders can omit this chunk or write the screen density.
    const density = Uint8Array.of(0, 0, 0, 9, 112, 72, 89, 115,
      0, 0, 46, 35, 0, 0, 46, 35, 1, 0x78, 0xa5, 0x3f, 0x76);
    const reader = new TextDecoder();
    let start = 33; // PNG signature and IHDR
    let end = start;
    while (start + 12 <= blob.size) {
      const header = await blob.slice(start, start + 8).arrayBuffer();
      const type = reader.decode(new Uint8Array(header, 4));
      end = start;
      if (type === "IDAT") break;
      end += 12 + new DataView(header).getUint32(0);
      if (type === "pHYs") break;
      start = end;
    }
    return new Blob([blob.slice(0, start), density, blob.slice(end)], { type: "image/png" });
  }

  async function renderPreviewPng() {
    if (pngSnapshot) return pngSnapshot;
    const seq = revision;
    const source = preview;
    const svg = previewBlob;
    const output = document.createElement("canvas");
    output.width = Math.round(180 * 300 / 25.4);
    const header = await svg.slice(0, 2048).text();
    const viewBox = header.match(/<svg\b[^>]*\bviewBox="([^"]+)"/)?.[1].trim().split(/\s+/).map(Number);
    const ratio = viewBox ? viewBox[3] / viewBox[2] : source.naturalHeight / source.naturalWidth;
    output.height = Math.round(output.width * ratio);
    if (seq !== revision) throw new DOMException("Preview changed", "AbortError");
    output.getContext("2d").drawImage(source, 0, 0, output.width, output.height);
    const blob = await new Promise(resolve => output.toBlob(resolve, "image/png"));
    if (!blob) throw new Error(t("paper.pngFailed"));
    const printable = await printPng(blob);
    if (seq !== revision) throw new DOMException("Preview changed", "AbortError");
    pngSnapshot = printable;
    return printable;
  }

  async function downloadPng() {
    if (!url || preview.hidden || png.disabled) return;
    const seq = revision;
    png.disabled = true;
    try {
      const printable = await renderPreviewPng();
      if (seq !== revision) return;
      const link = document.createElement("a");
      const downloadUrl = URL.createObjectURL(printable);
      link.href = downloadUrl;
      link.download = "paper_figure.png";
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(downloadUrl), 30000);
    } catch (err) {
      if (seq === revision && err.name !== "AbortError") status.textContent = t("paper.pngFailed");
    } finally { png.disabled = saving; }
  }

  function resetEditorView() {
    clearPreview();
    request?.abort();
    request = null;
    rows.clear();
    panels.clear();
    list.replaceChildren();
    draft.replaceChildren();
    dragged = null;
    textLayer.replaceChildren();
    textDrag = null;
  }

  sourceSearch.addEventListener("input", updateSourceView);
  window.MassI18n.onLangChange(updateSourceView);
  byId("openPaperFigure").onclick = () => window.openPaperFigureEditor();
  byId("paperControls").addEventListener("input", event => {
    if (event.target === labelMode) drawList();
    refresh("", event.target.tagName === "INPUT");
  });
  byId("paperControls").addEventListener("change", remember);
  undo.onclick = undoLayout;
  png.onclick = downloadPng;
  byId("paperZoomOut").onclick = () => setZoom(zoom - 25);
  byId("paperZoomIn").onclick = () => setZoom(zoom + 25);
  byId("paperFit").onclick = () => setZoom(100);
  dialog.addEventListener("keydown", event => {
    if (event.key === "Delete" && !event.repeat && !event.isComposing && activeText >= 0 && !saving
        && !event.target.closest("input, textarea, select, [contenteditable]")) {
      event.preventDefault();
      deleteSelectedText();
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z"
        && !event.shiftKey && !event.target.closest("input, textarea")) {
      event.preventDefault();
      undoLayout();
    }
  });
  byId("paperClose").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { if (!dialog.open) resetEditorView(); });
  dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });

  save.onclick = async () => {
    if (save.disabled || !url || sessionId !== currentSessionId) return;
    const body = payload();
    const owner = sessionId;
    let savedName;
    saving = true;
    status.textContent = t("paper.saving");
    save.disabled = byId("paperClose").disabled = true;
    undo.disabled = true;
    controls.forEach(el => { el.disabled = true; });
    drawTextEditor();
    drawTextLayer();
    drawList();
    try {
      const snapshot = await renderPreviewPng();
      body.preview_png = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error(t("paper.pngFailed")));
        reader.readAsDataURL(snapshot);
      });
      const data = await (await post(body, true)).json();
      savedName = data.file.name;
      dialog.close();
    } catch (err) {
      if (err.status === 409 && dialog.open) refresh(t("paper.changed"));
      else if (dialog.open) status.textContent = err.message;
      else setStatus(err.message);
    } finally {
      saving = byId("paperClose").disabled = false;
      controls.forEach(el => { el.disabled = false; });
      drawTextEditor();
      drawTextLayer();
      undo.disabled = history.length < 2;
      if (dialog.open) {
        save.disabled = !url;
        drawList();
      }
    }
    if (savedName && currentSessionId === owner) {
      setStatus(t("image.saved", { name: savedName }));
      await loadWorkspaceFiles(owner, sessionViewToken);
    }
  };
})();

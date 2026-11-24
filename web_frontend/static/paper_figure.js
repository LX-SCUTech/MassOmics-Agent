// The preview and the saved figure use the same Agent C compositor.
(() => {
  const byId = (id) => document.getElementById(id);
  const dialog = byId("paperFigure");
  const list = byId("paperSources");
  const preview = byId("paperPreview");
  const download = byId("paperDownload");
  const save = byId("paperSave");
  const status = byId("paperStatus");
  let sessionId, files, request, timer, url, revision = 0, saving = false;
  let selected = [];
  let customLabels = new Map(), previewHash = "", history = [], zoom = 100, opening = 0;
  let previewBlob;
  const controls = [...byId("paperControls").querySelectorAll("select, input")];
  const labelMode = byId("paperLabels");
  const labelSize = byId("paperLabelSize");
  const gap = byId("paperGap");
  const undo = byId("paperUndo");
  const png = byId("paperPng");

  function remember() {
    const entry = JSON.stringify([selected, [...customLabels], controls.map(el => el.value)]);
    if (entry !== history.at(-1)) {
      history.push(entry);
      if (history.length > 60) history.shift();
    }
    undo.disabled = saving || history.length < 2;
  }

  function undoLayout() {
    if (saving || history.length < 2) return;
    history.pop();
    const [sources, labels, values] = JSON.parse(history.at(-1));
    selected = sources;
    customLabels = new Map(labels);
    controls.forEach((el, i) => { el.value = values[i]; });
    drawList();
    refresh();
    undo.disabled = history.length < 2;
  }

  function setZoom(value) {
    zoom = Math.min(300, Math.max(50, value));
    preview.style.setProperty("--paper-zoom", zoom + "%");
    byId("paperScale").value = zoom + "%";
    byId("paperZoomOut").disabled = zoom === 50;
    byId("paperZoomIn").disabled = zoom === 300;
  }

  function automaticLabel(index, mode) {
    return mode === "num" ? String(index + 1) : String.fromCharCode((mode === "lower" ? 97 : 65) + index);
  }

  function clearPreview() {
    clearTimeout(timer);
    request?.abort();
    revision += 1;
    save.disabled = true;
    preview.hidden = download.hidden = png.hidden = byId("paperZoom").hidden = true;
    preview.removeAttribute("src");
    download.removeAttribute("href");
    if (url) URL.revokeObjectURL(url);
    url = null;
    previewBlob = null;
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
      label_font_size: labelMode.value !== "none" && labelSize.value !== "" ? Number(labelSize.value) * 300 / 72 : undefined,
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

  function refresh(notice = "") {
    clearPreview();
    labelSize.disabled = saving || labelMode.value === "none";
    const body = payload();
    byId("paperEmpty").hidden = selected.length >= 2;
    status.textContent = "";
    if (selected.length < 2) return;
    if (selected.length > 12) {
      status.textContent = t("paper.tooMany");
      return;
    }
    if (!gap.checkValidity() || !labelSize.checkValidity()) {
      status.textContent = t("paper.spacingInvalid");
      return;
    }
    if (!byId("paperSize").checkValidity() || body.font_pt < 6 || body.font_pt > 14) {
      status.textContent = t("paper.sizeInvalid");
      return;
    }
    status.textContent = t("paper.loading");
    const seq = revision;
    timer = setTimeout(async () => {
      request = new AbortController();
      try {
        const res = await post(body, false, request.signal);
        const blob = await res.blob();
        if (seq !== revision || currentSessionId !== sessionId) return;
        previewHash = res.headers.get("X-Preview-Hash");
        previewBlob = blob;
        url = URL.createObjectURL(blob);
        preview.src = url;
        await preview.decode();
        if (seq !== revision || currentSessionId !== sessionId) return;
        preview.hidden = download.hidden = png.hidden = byId("paperZoom").hidden = false;
        download.href = url;
        save.disabled = false;
        const fixed = (res.headers.get("X-Panel-Text") || "").split(",")
          .flatMap((value, i) => value === "0" ? [body.sources[i].split("/").pop()] : []);
        const description = fixed.length ? t("paper.original", { panels: fixed.join(", ") })
          : t("paper.ready", { count: selected.length });
        status.textContent = notice ? notice + " " + description : description;
      } catch (err) {
        if (seq === revision && err.name !== "AbortError") status.textContent = err.message;
      }
    }, 150);
  }

  function drawList(focusRel) {
    list.replaceChildren();
    let dragged;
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
    names.forEach((name) => {
      const i = selected.indexOf(name);
      const row = document.createElement("div");
      row.className = "paper-source";
      const label = document.createElement("label");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.checked = i >= 0;
      check.disabled = saving || (i < 0 && selected.length >= 12);
      check.onchange = () => {
        if (check.checked) selected.push(name);
        else selected.splice(i, 1);
        remember();
        drawList(name);
        refresh();
      };
      const thumb = document.createElement("img");
      thumb.src = workspaceFileUrl(sessionId, name);
      thumb.loading = "lazy";
      thumb.alt = "";
      thumb.draggable = i >= 0 && !saving;
      const title = document.createElement("span");
      title.textContent = (i < 0 ? "" : (i + 1) + ". ") + name.split("/").pop();
      label.title = name;
      label.append(check, thumb, title);
      row.append(label);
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
            refresh();
          };
          field.onchange = remember;
          row.append(field);
        }
      }
      list.append(row);
      if (name === focusRel) check.focus();
    });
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
    const labelPixels = canvas ? opt.labelFontSize : opt.label_font_size;
    if (labelPixels != null) labelSize.value = Math.min(36, Math.max(6, Number(labelPixels) * 72 / 300)).toFixed(3);
    if (opt.gap != null) gap.value = (Number(opt.gap) * 25.4 / 300).toFixed(3);
    byId("paperImportNote").hidden = !canvas;
  }

  window.openPaperFigureEditor = async (rel = null, { asPanel = false } = {}) => {
    if (!currentSessionId || isSharedView || saving) return;
    const token = ++opening;
    const owner = currentSessionId;
    sessionId = owner;
    files = paperSourceFiles.slice();
    selected = [];
    customLabels = new Map();
    history = [];
    byId("paperImportNote").hidden = true;
    dialog.querySelector("[data-recipe-option]")?.remove();
    byId("paperCols").value = "";
    byId("paperSize").value = 8;
    byId("paperFont").value = "sans";
    labelMode.value = "upper";
    labelSize.value = gap.value = "";
    setZoom(100);
    if (asPanel && rel) {
      selected = [rel];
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

  async function downloadPng() {
    if (!url || preview.hidden || png.disabled) return;
    const seq = revision;
    png.disabled = true;
    try {
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(180 * 300 / 25.4);
      // Use the print viewBox, independent of browser zoom and CSS pixels.
      const header = await previewBlob.slice(0, 2048).text();
      if (seq !== revision) return;
      const viewBox = header.match(/<svg\b[^>]*\bviewBox="([^"]+)"/)?.[1].trim().split(/\s+/).map(Number);
      const ratio = viewBox ? viewBox[3] / viewBox[2] : preview.naturalHeight / preview.naturalWidth;
      canvas.height = Math.round(canvas.width * ratio);
      const ctx = canvas.getContext("2d");
      ctx.drawImage(preview, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
      if (!blob) throw new Error(t("paper.pngFailed"));
      const printable = await printPng(blob);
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
      if (seq === revision) status.textContent = t("paper.pngFailed");
    } finally { png.disabled = false; }
  }

  byId("openPaperFigure").onclick = () => window.openPaperFigureEditor();
  byId("paperControls").addEventListener("input", event => {
    if (event.target === labelMode) drawList();
    refresh();
  });
  byId("paperControls").addEventListener("change", remember);
  undo.onclick = undoLayout;
  png.onclick = downloadPng;
  byId("paperZoomOut").onclick = () => setZoom(zoom - 25);
  byId("paperZoomIn").onclick = () => setZoom(zoom + 25);
  byId("paperFit").onclick = () => setZoom(100);
  dialog.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z"
        && !event.shiftKey && !event.target.closest("input, textarea")) {
      event.preventDefault();
      undoLayout();
    }
  });
  byId("paperClose").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { if (!dialog.open) clearPreview(); });
  dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });

  save.onclick = async () => {
    if (save.disabled || !url || sessionId !== currentSessionId) return;
    const body = payload();
    const owner = sessionId;
    let savedName;
    saving = true;
    save.disabled = byId("paperClose").disabled = true;
    undo.disabled = true;
    controls.forEach(el => { el.disabled = true; });
    drawList();
    try {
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
      labelSize.disabled = labelMode.value === "none";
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

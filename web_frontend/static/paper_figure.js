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
  let inherited = {}, previewHash = "";

  function clearPreview() {
    clearTimeout(timer);
    request?.abort();
    revision += 1;
    save.disabled = true;
    preview.hidden = download.hidden = true;
    preview.removeAttribute("src");
    download.removeAttribute("href");
    if (url) URL.revokeObjectURL(url);
    url = null;
    previewHash = "";
  }

  function payload() {
    return {
      ...inherited,
      sources: selected.slice(),
      cols: Number(byId("paperCols").value) || null,
      font_pt: Number(byId("paperSize").value),
      font_family: byId("paperFont").value,
      label_mode: byId("paperLabels").value,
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
    const body = payload();
    byId("paperEmpty").hidden = selected.length >= 2;
    status.textContent = "";
    if (selected.length < 2) return;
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
        url = URL.createObjectURL(blob);
        preview.src = url;
        await preview.decode();
        if (seq !== revision || currentSessionId !== sessionId) return;
        preview.hidden = download.hidden = false;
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
        drawList(name);
        refresh();
      };
      const thumb = document.createElement("img");
      thumb.src = workspaceFileUrl(sessionId, name);
      thumb.loading = "lazy";
      thumb.alt = "";
      const title = document.createElement("span");
      title.textContent = (i < 0 ? "" : (i + 1) + ". ") + name.split("/").pop();
      label.title = name;
      label.append(check, thumb, title);
      row.append(label);
      if (i >= 0) {
        for (const step of [-1, 1]) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "secondary-btn";
          btn.textContent = step < 0 ? "↑" : "↓";
          btn.title = t(step < 0 ? "paper.up" : "paper.down", { file: name });
          btn.setAttribute("aria-label", btn.title);
          const dest = i + step;
          btn.disabled = saving || dest < 0 || dest >= selected.length;
          btn.onclick = () => {
            selected.splice(i, 1);
            selected.splice(dest, 0, name);
            drawList(name);
            refresh();
          };
          row.append(btn);
        }
      }
      list.append(row);
      if (name === focusRel) check.focus();
    });
  }

  window.openPaperFigureEditor = async (rel = null) => {
    if (!currentSessionId || isSharedView) return;
    sessionId = currentSessionId;
    selected = [];
    inherited = {};
    dialog.querySelectorAll("[data-recipe-option]").forEach(el => el.remove());
    files = paperSourceFiles.slice();
    byId("paperCols").value = "";
    byId("paperSize").value = 8;
    byId("paperFont").value = "sans";
    byId("paperLabels").value = "upper";
    if (rel) {
      const owner = sessionId;
      try {
        const res = await fetch(workspaceFileUrl(owner, rel.replace(/\.svg$/, ".merge.json")));
        if (!res.ok) throw new Error(t("image.mergeAgentNeedSidecar"));
        const recipe = await res.json();
        if (owner !== currentSessionId) return;
        selected = recipe.sources.slice();
        const opt = recipe.options;
        const restoreOption = (id, value, label) => {
          const select = byId(id);
          if (![...select.options].some(item => item.value === String(value))) {
            const item = new Option(label, value);
            item.dataset.recipeOption = "1";
            select.add(item);
          }
          select.value = value;
        };
        restoreOption("paperCols", opt.cols || "", String(opt.cols));
        restoreOption("paperLabels", opt.label_mode || "upper", t("image.mergeLabelCustom"));
        if (opt.gap != null) inherited.gap = opt.gap;
        if (opt.label_font_size != null) inherited.label_font_size = opt.label_font_size;
        if (opt.custom_labels) {
          inherited.custom_labels = {};
          selected.forEach((name, i) => {
            const text = opt.custom_labels[i] ?? opt.custom_labels[name];
            if (text != null) inherited.custom_labels[name] = text;
          });
        }
        byId("paperSize").value = opt.font_pt;
        byId("paperFont").value = opt.font_family;
      } catch (err) {
        setStatus(err.message);
        return;
      }
    }
    drawList();
    refresh();
    if (!dialog.open) dialog.showModal();
  };
  byId("openPaperFigure").onclick = () => window.openPaperFigureEditor();
  byId("paperControls").addEventListener("input", () => refresh());
  byId("paperClose").onclick = () => dialog.close();
  dialog.addEventListener("close", clearPreview);
  dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });

  save.onclick = async () => {
    if (save.disabled || !url || sessionId !== currentSessionId) return;
    const body = payload();
    saving = true;
    save.disabled = byId("paperClose").disabled = true;
    const controls = byId("paperControls").querySelectorAll("select, input");
    controls.forEach(el => { el.disabled = true; });
    drawList();
    try {
      const data = await (await post(body, true)).json();
      dialog.close();
      if (currentSessionId === sessionId) {
        setStatus(t("image.saved", { name: data.file.name }));
        await loadWorkspaceFiles(sessionId);
      }
    } catch (err) {
      if (err.status === 409 && dialog.open) refresh(t("paper.changed"));
      else if (dialog.open) status.textContent = err.message;
      else setStatus(err.message);
    } finally {
      saving = byId("paperClose").disabled = false;
      controls.forEach(el => { el.disabled = false; });
      if (dialog.open) {
        save.disabled = !url;
        drawList();
      }
    }
  };
})();

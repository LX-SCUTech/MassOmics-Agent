(() => {
  const el = id => document.getElementById(id);
  const dialog = el("requestedPlot");
  const table = el("requestedTable");
  const goal = el("requestedGoal");
  const run = el("requestedRun");
  const status = el("requestedStatus");
  const result = el("requestedResult");
  const schema = el("requestedSchema");
  const use = el("requestedUse");
  let editorView = null;
  let revision = 0, owner = "", profile = null, lastExample = "";
  let tableRequest = null;
  const jobs = new Map();

  function showResult(data) {
    el("requestedImage").src = workspaceFileUrl(owner, data.preview);
    el("requestedImage").alt = goal.value.trim();
    el("requestedSvg").href = workspaceFileUrl(owner, data.figure);
    el("requestedSource").href = workspaceFileUrl(owner, data.code);
    el("requestedCode").textContent = JSON.stringify(data.program, null, 2);
    result.hidden = false;
    status.textContent = t("custom.done", {n: data.rows});
  }

  async function watch(token, job) {
    if (!current(token)) return;
    table.disabled = goal.disabled = true;
    status.textContent = t(job ? "custom.running" : "custom.waiting");
    updateActions();
    if (job) {
      await job.finished;
      if (!current(token)) return;
      if (job.conflict === "running") return watch(token, null);
    } else {
      // Another tab or a page reload may have lost the original response.
      try {
        while (current(token)) {
          const res = await sessionFetch(`/api/sessions/${encodeURIComponent(owner)}/requested-plot/status`);
          if (!res.ok) throw new Error(t("err.requestFailed", {status: res.status}));
          if (!(await res.json()).running) break;
          await new Promise(resolve => setTimeout(resolve, 1500));
        }
      } catch (err) {
        if (current(token)) showError(err);
        return;
      }
      if (!current(token)) return;
      void loadWorkspaceFiles(owner);
    }
    table.disabled = !table.options.length;
    goal.disabled = false;
    if (job?.conflict === "table") {
      await readTable(true);
      if (current(token + 1) && profile) {
        jobs.delete(editorView.key);
        showError(job.error);
      }
      return;
    }
    if (job?.error) showError(job.error);
    else if (job?.data) showResult(job.data);
    else {
      if (table.value && !profile) {
        await readTable(true);
        if (!current(token + 1) || !profile) return;
      }
      status.textContent = t("custom.finished");
    }
    updateActions();
  }

  function current(token) {
    return editorView === activeView && dialog.open && token === revision && owner === currentSessionId;
  }

  // These are editable requests. The model still writes the program for each submission.
  function example(columns) {
    const find = (pattern, pool = columns) => pool.find(c => pattern.test(c.name.trim()))?.name;
    const numbers = columns.filter(c => c.numeric);
    const vip = find(/^vip(?:[ _-]?score)?$/i, numbers);
    const label = find(/^(?:feature(?:[ _-]?id)?|metabolite|特征(?:编号|ID)?)$/i);
    if (vip && label) return t("custom.vipPrompt", {value: vip, label});
    const group = find(/^(?:group|class|condition|分组|组别)$/i);
    const x = find(/^pc[ _-]?1$/i, numbers);
    const y = find(/^pc[ _-]?2$/i, numbers);
    if (x && y) return [t("custom.scorePrompt", {x, y}), group && t("custom.centers", {group})].filter(Boolean).join(" ");
    const value = find(/^(?:area|peak[ _-]?area|intensity|abundance|峰面积|丰度)$/i, numbers)
      || numbers.find(c => c.name !== group && !/^(?:id|row_id|index)$/i.test(c.name))?.name;
    if (value && group) return t("custom.groupPrompt", {value, group});
    if (value) return t("custom.histPrompt", {value});
    return t("custom.countPrompt", {label: group || label || columns[0].name});
  }

  function updateActions() {
    run.disabled = !profile || !goal.value.trim() || goal.disabled;
    const suggestion = el("requestedSuggestion").textContent;
    const applied = profile && goal.value.trim() === suggestion;
    use.disabled = !profile || goal.disabled || applied || suggestion.length > goal.maxLength;
    use.textContent = t(applied ? "custom.applied" : goal.value.trim() ? "custom.replace" : "custom.apply");
    run.textContent = t(status.classList.contains("is-error") && profile ? "custom.retry" : "custom.run");
  }

  function showError(err) {
    status.textContent = err.message;
    status.classList.add("is-error");
    updateActions();
  }

  function showProfile() {
    schema.hidden = !profile;
    if (!profile) return;
    el("requestedDimensions").textContent = t("custom.dimensions", {rows: profile.rows, cols: profile.columns.length});
    const fields = profile.columns.map(({name, numeric}) => {
      const field = document.createElement("li");
      const type = document.createElement("small");
      type.textContent = t(numeric ? "custom.number" : "custom.category");
      field.append(name, type);
      return field;
    });
    el("requestedFields").replaceChildren(...fields);
    el("requestedSuggestion").textContent = example(profile.columns);
  }

  async function readTable(keepGoal = false) {
    const token = ++revision;
    tableRequest?.abort();
    tableRequest = new AbortController();
    profile = null;
    if (!keepGoal) {
      if (lastExample && lastExample === goal.value) goal.value = "";
      lastExample = "";
    }
    result.hidden = true;
    showProfile();
    updateActions();
    status.classList.remove("is-error");
    status.textContent = t("custom.reading");
    const [source_kind, source_rel] = JSON.parse(table.value);
    const params = new URLSearchParams({source_kind, source_rel});
    try {
      const res = await sessionFetch(`/api/sessions/${encodeURIComponent(owner)}/requested-plot/table?${params}`, {signal: tableRequest.signal});
      const data = await res.json();
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : t("err.requestFailed", {status: res.status}));
      if (!current(token)) return;
      profile = data;
      showProfile();
      status.textContent = "";
      updateActions();
    } catch (err) { if (current(token)) showError(err); }
  }

  el("openRequestedPlot").onclick = async () => {
    if (!currentSessionId || isSharedView) return;
    const token = ++revision;
    if (sessionLocked()) return;
    editorView = activeView;
    owner = currentSessionId;
    profile = null;
    lastExample = "";
    result.hidden = schema.hidden = true;
    schema.querySelector("details").open = false;
    table.replaceChildren();
    status.classList.remove("is-error");
    status.textContent = t("custom.loading");
    goal.value = "";
    goal.disabled = false;
    table.disabled = true;
    updateActions();
    dialog.showModal();
    const key = editorView.key;
    try {
      const res = await sessionFetch(`/api/sessions/${encodeURIComponent(owner)}/workspace-files`);
      if (!res.ok) throw new Error(t("err.requestFailed", {status: res.status}));
      const files = await res.json();
      if (!current(token)) return;
      for (const [kind, list] of [["output", files.outputs], ["input", files.inputs]]) {
        const group = document.createElement("optgroup");
        group.label = t("custom." + kind);
        for (const file of list || []) {
          if (/\.(csv|tsv)$/i.test(file.name)) {
            group.append(new Option(file.name, JSON.stringify([kind, file.name])));
          }
        }
        if (group.children.length) table.append(group);
      }
      const job = jobs.get(key);
      if (job) {
        goal.value = job.goal;
        table.value = job.table;
        profile = table.value ? job.profile : null;
        showProfile();
        return watch(token, job);
      }
      const state = await sessionFetch(`/api/sessions/${encodeURIComponent(owner)}/requested-plot/status`);
      if (!state.ok) throw new Error(t("err.requestFailed", {status: state.status}));
      const running = (await state.json()).running;
      if (!current(token)) return;
      if (running) return watch(token, null);
      table.disabled = !table.options.length;
      if (table.disabled) status.textContent = t("custom.none");
      else await readTable();
    } catch (err) { if (current(token)) showError(err); }
  };
  el("requestedClose").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { revision++; tableRequest?.abort(); });
  table.onchange = () => { jobs.delete(editorView.key); readTable(); };
  goal.oninput = () => {
    jobs.delete(editorView.key);
    result.hidden = true;
    if (profile) {
      status.classList.remove("is-error");
      status.textContent = "";
    }
    updateActions();
  };
  use.onclick = () => {
    lastExample = el("requestedSuggestion").textContent;
    goal.value = lastExample;
    goal.oninput();
    goal.focus();
  };
  MassI18n.onLangChange(() => { showProfile(); updateActions(); });
  el("requestedForm").onsubmit = async (event) => {
    event.preventDefault();
    if (run.disabled || !table.value || !current(revision)) return;
    const token = ++revision;
    const session = owner;
    const [source_kind, source_rel] = JSON.parse(table.value);
    const key = editorView.key;
    const job = {goal: goal.value, table: table.value, profile};
    jobs.set(key, job);
    result.hidden = true;
    status.classList.remove("is-error");
    job.finished = (async () => {
      try {
        const res = await sessionFetch(`/api/sessions/${encodeURIComponent(session)}/requested-plot`, {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({source_kind, source_rel, source_sha256: job.profile.sha256,
            instruction: job.goal.trim(), model: getEffectiveModelId(), ...getClientLlmPayload()}),
        });
        const data = await res.json();
        if (!res.ok) {
          job.conflict = res.headers.get("X-MOA-Conflict");
          if (job.conflict === "running") jobs.delete(key);
          throw new Error(typeof data.detail === "string" ? data.detail : t("err.requestFailed", {status: res.status}));
        }
        job.data = data;
        if (activeView?.key === key) void loadWorkspaceFiles(session);
      } catch (err) { job.error = err; }
    })();
    await watch(token, job);
  };
})();

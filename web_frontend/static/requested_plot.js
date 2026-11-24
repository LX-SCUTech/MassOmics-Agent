(() => {
  const el = id => document.getElementById(id);
  const dialog = el("requestedPlot");
  const table = el("requestedTable");
  const goal = el("requestedGoal");
  const run = el("requestedRun");
  const status = el("requestedStatus");
  const result = el("requestedResult");
  let revision = 0, owner = "";

  function current(token) {
    return dialog.open && token === revision && owner === currentSessionId;
  }

  el("openRequestedPlot").onclick = async () => {
    if (!currentSessionId || isSharedView) return;
    const token = ++revision;
    owner = currentSessionId;
    result.hidden = true;
    table.replaceChildren();
    run.disabled = true;
    status.textContent = "";
    goal.value = "";
    table.disabled = goal.disabled = false;
    dialog.showModal();
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(owner)}/workspace-files`);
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
      run.disabled = !table.options.length;
      if (run.disabled) status.textContent = t("custom.none");
    } catch (err) { if (current(token)) status.textContent = err.message; }
  };
  el("requestedClose").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { revision++; });
  el("requestedForm").addEventListener("input", () => {
    result.hidden = true;
    status.textContent = "";
  });
  el("requestedForm").onsubmit = async (event) => {
    event.preventDefault();
    if (run.disabled || !table.value || !current(revision)) return;
    const token = ++revision;
    const session = owner;
    const [source_kind, source_rel] = JSON.parse(table.value);
    result.hidden = true;
    run.disabled = table.disabled = goal.disabled = true;
    status.textContent = t("custom.running");
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(session)}/requested-plot`, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({source_kind, source_rel, instruction: goal.value.trim(),
          model: getEffectiveModelId(), ...getClientLlmPayload()}),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : t("err.requestFailed", {status: res.status}));
      if (session === currentSessionId) await loadWorkspaceFiles(session);
      if (!current(token)) return;
      el("requestedImage").src = workspaceFileUrl(session, data.figure);
      el("requestedImage").alt = goal.value.trim();
      el("requestedSvg").href = el("requestedImage").src;
      el("requestedSource").href = workspaceFileUrl(session, data.code);
      el("requestedCode").textContent = JSON.stringify(data.program, null, 2);
      result.hidden = false;
      status.textContent = t("custom.done", {n: data.rows});
    } catch (err) { if (current(token)) status.textContent = err.message; }
    finally { if (current(token)) run.disabled = table.disabled = goal.disabled = false; }
  };
})();

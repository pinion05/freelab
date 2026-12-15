// Automation: the sidebar page for running JavaScript on a schedule.
"use strict";
(() => {
  if (typeof ICONS !== "undefined") {
    ICONS.automation = "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3.5 2";
  }
  const when = (ts) => (ts ? new Date(ts * 1000).toLocaleString() : "");

  async function openAutomations() {
    let data = null, loadError = "";
    try { data = await api("/api/automation"); } catch (err) { loadError = err.message; }
    await openDialog((box, done) => {
      const state = { data, error: loadError, editor: null, busy: false, confirming: null };
      const head = el("div", "ext-head");
      head.append(el("h2", "", "Automation"));
      head.append(el("span", "grow"));
      const close = el("button", "icon ext-close");
      close.type = "button";
      close.title = "Close (Esc)";
      close.setAttribute("aria-label", "Close");
      close.append(icon("close"));
      close.addEventListener("click", () => done(null));
      head.append(close);
      const body = el("div", "ext-body");
      box.append(head, body);

      const reload = async () => {
        try { state.data = await api("/api/automation"); state.error = ""; }
        catch (err) { state.error = err.message; }
        draw();
      };

      const post = async (payload, okText) => {
        if (state.busy) return false;
        state.busy = true;
        state.error = "";
        draw();
        let ok = false;
        try {
          const res = await api("/api/automation", payload);
          if (res && res.snapshot) state.data = res.snapshot;
          else if (res && res.automations) state.data = res;
          if (payload.action === "run" && res && res.result) {
            toast(res.result.ok ? "Ran successfully" : `Run failed (exit ${res.result.exit_code})`);
          } else if (okText) toast(okText);
          ok = true;
        } catch (err) {
          state.error = err.message;
        }
        state.busy = false;
        draw();
        return ok;
      };

      const openEditor = (item) => {
        state.confirming = null;
        state.error = "";
        state.editor = item ? JSON.parse(JSON.stringify(item)) : {
          name: "", schedule: "*/5 * * * *", timeout_s: 30, enabled: true,
          code: "// Runs on the schedule. `event` has trigger, time and the automation.\nconsole.log(\"automation ran\", new Date().toISOString());\n",
        };
        draw();
      };

      const drawEditor = () => {
        const draft = state.editor;
        const form = el("form", "ext-form");
        form.append(el("h3", "", (draft.id ? "Edit " : "New ") + "automation"));
        const label = (text, input) => { const l = el("label", "", text); l.append(input); return l; };
        const name = el("input");
        name.type = "text";
        name.value = draft.name || "";
        name.placeholder = "Nightly cleanup";
        name.required = true;
        form.append(label("Name", name));
        const schedule = el("input");
        schedule.type = "text";
        schedule.value = draft.schedule || "";
        schedule.placeholder = "*/5 * * * * or every 10m";
        schedule.required = true;
        schedule.spellcheck = false;
        form.append(label("Schedule (5-field cron, or every 30s / 5m / 1h / 1d)", schedule));
        const grid = el("div", "ext-grid");
        const timeout = el("input");
        timeout.type = "number";
        timeout.min = "1";
        timeout.max = "600";
        timeout.value = String(draft.timeout_s || 30);
        grid.append(label("Timeout (seconds)", timeout));
        const checkLabel = el("label", "ext-check");
        const enabled = el("input");
        enabled.type = "checkbox";
        enabled.checked = draft.enabled !== false;
        checkLabel.append(enabled, el("span", "", "Enabled"));
        grid.append(checkLabel);
        form.append(grid);
        const code = el("textarea", "ext-code");
        code.rows = 12;
        code.spellcheck = false;
        code.value = draft.code || "";
        code.required = true;
        form.append(label("JavaScript (Node.js)", code));
        form.append(el("p", "ext-hint",
          "Runs with Node.js on this machine. `event` = {trigger, time, iso, automation}. console.log / console.error output is kept with the last run."));
        const row = el("div", "row");
        const cancel = el("button", "btn", "Cancel");
        cancel.type = "button";
        cancel.addEventListener("click", () => { state.editor = null; state.error = ""; draw(); });
        const save = el("button", "btn ink", state.busy ? "Saving…" : "Save");
        save.type = "submit";
        save.disabled = state.busy;
        row.append(cancel, save);
        form.append(row);
        form.addEventListener("submit", async (event) => {
          event.preventDefault();
          const item = { ...draft, name: name.value, schedule: schedule.value, code: code.value,
            timeout_s: Number(timeout.value) || 30, enabled: enabled.checked };
          const ok = await post({ action: "save", item }, "Saved");
          if (ok) { state.editor = null; draw(); }
        });
        body.append(form);
        setTimeout(() => name.focus(), 0);
      };

      const drawList = () => {
        const items = state.data.automations || [];
        const intro = el("div", "ext-intro");
        intro.append(el("p", "ext-lede",
          "Run JavaScript (Node.js) on a schedule. `event` is available in the script; stdout and stderr are kept with the last run."));
        const add = el("button", "btn ink", "New automation");
        add.type = "button";
        add.addEventListener("click", () => openEditor(null));
        intro.append(add);
        body.append(intro);
        if (!items.length) {
          body.append(el("p", "ext-empty", "No automations yet."));
          return;
        }
        for (const item of items) {
          const card = el("div", "ext-card");
          const chead = el("div", "ext-card-head");
          chead.append(el("span", "ext-name", item.name || "(unnamed)"));
          const meta = `${item.schedule || ""}${item.enabled && item.next_run ? ` · next ${when(item.next_run)}` : ""}${item.enabled ? "" : " · paused"}`;
          chead.append(el("span", "ext-meta", meta));
          const actions = el("div", "ext-actions");
          if (state.confirming === item.id) {
            const q = el("span", "ext-meta", "Delete this?");
            const no = el("button", "btn", "Cancel");
            const yes = el("button", "btn danger", "Delete");
            no.type = yes.type = "button";
            no.disabled = state.busy;
            yes.disabled = state.busy;
            no.addEventListener("click", () => { state.confirming = null; draw(); });
            yes.addEventListener("click", async () => {
              state.confirming = null;
              await post({ action: "delete", id: item.id }, "Deleted");
            });
            actions.append(q, no, yes);
          } else {
            const toggle = el("button", "btn", item.enabled ? "Pause" : "Enable");
            toggle.type = "button";
            toggle.disabled = state.busy;
            toggle.addEventListener("click", () => post({ action: "toggle", id: item.id, enabled: !item.enabled },
              item.enabled ? "Paused" : "Enabled"));
            const run = el("button", "btn", item.running ? "Running…" : "Run now");
            run.type = "button";
            run.disabled = state.busy || item.running;
            run.addEventListener("click", () => post({ action: "run", id: item.id }));
            const edit = el("button", "btn", "Edit");
            edit.type = "button";
            edit.disabled = state.busy;
            edit.addEventListener("click", () => openEditor(item));
            const del = el("button", "btn danger", "Delete");
            del.type = "button";
            del.disabled = state.busy;
            del.addEventListener("click", () => { state.confirming = item.id; draw(); });
            actions.append(toggle, run, edit, del);
          }
          chead.append(actions);
          card.append(chead);
          card.append(el("div", "ext-meta ext-last", item.last_run
            ? `last run: ${item.last_status || "ok"} · ${when(item.last_run)} · ${item.last_duration_ms || 0} ms`
              + (item.last_trigger ? ` · ${item.last_trigger}` : "")
            : "never run"));
          const out = [item.last_stdout, item.last_stderr].map((s) => (s || "").trimEnd()).filter(Boolean).join("\n");
          if (out) {
            const pre = el("pre", "ext-output");
            pre.textContent = out.length > 4000 ? "…" + out.slice(-4000) : out;
            card.append(pre);
          }
          body.append(card);
        }
      };

      const draw = () => {
        body.replaceChildren();
        if (state.data && state.data.node === false) {
          body.append(el("p", "ext-error", "Node.js was not found on PATH: scripts cannot run until it is installed."));
        }
        if (state.error) body.append(el("p", "ext-error", state.error));
        if (!state.data) { body.append(el("p", "ext-empty", "Loading…")); return; }
        if (state.editor) drawEditor(); else drawList();
      };

      draw();
      if (!state.data) reload();
    }, "ext-dialog");
  }

  const init = () => {
    const btn = $("automation");
    if (!btn) return;
    btn.replaceChildren(icon("automation"), el("span", "", "Automation"));
    btn.addEventListener("click", () => { openAutomations().catch((err) => toast(err.message)); });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();

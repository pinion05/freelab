// HTTP Hook: the sidebar page for running JavaScript on an incoming HTTP request.
"use strict";
(() => {
  if (typeof ICONS !== "undefined") {
    ICONS.httphook = "M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1.5 1.5M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1.5-1.5";
  }
  const when = (ts) => (ts ? new Date(ts * 1000).toLocaleString() : "");
  const copyText = (text, said) => {
    if (typeof copy === "function") { copy(text, said); return; }
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(() => typeof toast === "function" && toast(said));
  };

  async function openHttpHooks() {
    let data = null, loadError = "";
    try { data = await api("/api/httphook"); } catch (err) { loadError = err.message; }
    await openDialog((box, done) => {
      const state = { data, error: loadError, editor: null, busy: false, confirming: null };
      const head = el("div", "ext-head");
      head.append(el("h2", "", "HTTP Hook"));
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
        try { state.data = await api("/api/httphook"); state.error = ""; }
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
          const res = await api("/api/httphook", payload);
          if (res && res.snapshot) state.data = res.snapshot;
          else if (res && res.httphooks) state.data = res;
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
          name: "", slug: "", method: "POST", timeout_s: 30, enabled: true,
          code: "// Runs when this hook receives a request. `event` has method, query, headers and body.\nconsole.log(event.method, JSON.stringify(event.body));\n",
        };
        draw();
      };

      const drawEditor = () => {
        const draft = state.editor;
        const form = el("form", "ext-form");
        form.append(el("h3", "", (draft.id ? "Edit " : "New ") + "HTTP hook"));
        const label = (text, input) => { const l = el("label", "", text); l.append(input); return l; };
        const name = el("input");
        name.type = "text";
        name.value = draft.name || "";
        name.placeholder = "GitHub ping";
        name.required = true;
        form.append(label("Name", name));
        const grid = el("div", "ext-grid");
        const slug = el("input");
        slug.type = "text";
        slug.value = draft.slug || "";
        slug.placeholder = "my-webhook (auto if blank)";
        slug.spellcheck = false;
        const method = el("select");
        for (const m of ["POST", "GET", "ANY"]) {
          const o = el("option", "", m);
          o.value = m;
          if ((draft.method || "POST") === m) o.selected = true;
          method.append(o);
        }
        grid.append(label("Path: /httphook/ (slug)", slug), label("Method", method));
        form.append(grid);
        const grid2 = el("div", "ext-grid");
        const timeout = el("input");
        timeout.type = "number";
        timeout.min = "1";
        timeout.max = "600";
        timeout.value = String(draft.timeout_s || 30);
        grid2.append(label("Timeout (seconds)", timeout));
        const checkLabel = el("label", "ext-check");
        const enabled = el("input");
        enabled.type = "checkbox";
        enabled.checked = draft.enabled !== false;
        checkLabel.append(enabled, el("span", "", "Enabled"));
        grid2.append(checkLabel);
        form.append(grid2);
        const code = el("textarea", "ext-code");
        code.rows = 12;
        code.spellcheck = false;
        code.value = draft.code || "";
        code.required = true;
        form.append(label("JavaScript (Node.js)", code));
        form.append(el("p", "ext-hint",
          "Runs with Node.js on this machine. `event` = {trigger, method, path, query, headers, body, raw_body, httphook}. The HTTP response carries the run result as JSON."));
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
          const item = { ...draft, name: name.value, slug: slug.value.trim(), method: method.value,
            timeout_s: Number(timeout.value) || 30, enabled: enabled.checked, code: code.value };
          const ok = await post({ action: "save", item }, "Saved");
          if (ok) { state.editor = null; draw(); }
        });
        body.append(form);
        setTimeout(() => name.focus(), 0);
      };

      const drawList = () => {
        const items = state.data.httphooks || [];
        const intro = el("div", "ext-intro");
        intro.append(el("p", "ext-lede",
          "Run JavaScript (Node.js) when an HTTP request reaches /httphook/<slug>. Send GET or POST; `event` carries method, query, headers and body."));
        const add = el("button", "btn ink", "New HTTP hook");
        add.type = "button";
        add.addEventListener("click", () => openEditor(null));
        intro.append(add);
        body.append(intro);
        if (!items.length) {
          body.append(el("p", "ext-empty", "No HTTP hooks yet."));
          return;
        }
        for (const item of items) {
          const card = el("div", "ext-card");
          const chead = el("div", "ext-card-head");
          chead.append(el("span", "ext-name", item.name || "(unnamed)"));
          const meta = `${item.method || "POST"} · /httphook/${item.slug || ""}${item.enabled ? "" : " · paused"}`;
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
          const url = `${location.origin}/httphook/${item.slug || ""}`;
          const urlRow = el("div", "ext-url-row");
          urlRow.append(el("code", "ext-url", url));
          const copyBtn = el("button", "btn", "Copy URL");
          copyBtn.type = "button";
          copyBtn.addEventListener("click", () => copyText(url, "HTTP hook URL copied"));
          urlRow.append(copyBtn);
          card.append(urlRow);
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
    const btn = $("httphook");
    if (!btn) return;
    btn.replaceChildren(icon("httphook"), el("span", "", "HTTP Hook"));
    btn.addEventListener("click", () => { openHttpHooks().catch((err) => toast(err.message)); });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();

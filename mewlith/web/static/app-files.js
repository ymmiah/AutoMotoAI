// @ts-check
// Files page (MEW-02): workspace browser, previews and archive actions.
import { $, $$, h, frag, iconNode, setIcon } from "./app-dom.js";
import { state, PAGES, BRAND_SHORT } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, page, openModal, uploadFile, renderAttachments, renderRoute) @returns {any} */

export function createFiles(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const page = (...a) => ctx.page(...a);
  const mwDialog = (...a) => ctx.mwDialog(...a);
  const dialogContent = (...a) => ctx.dialogContent(...a);
  const uploadFile = (...a) => ctx.uploadFile(...a);
  const renderAttachments = (...a) => ctx.renderAttachments(...a);
  const renderRoute = (...a) => ctx.renderRoute(...a);
  PAGES.files = async () => {
    page("Files", `Your ${BRAND_SHORT} workspace. Upload Office files, PDFs, CSV/JSON/YAML data, logs and ZIP/tar archives (for example WordPress plugins and themes) for the agent; preview, extract, re-pack and download what it made. Uploads are checked (size, zip-slip, symlinks, zip bombs, XXE) and macros are never run.`, frag(
      h("div", "toolbar",
        h("span", { id: "fBreadcrumb", class: "muted" }),
        h("span", { style: "flex:1" }),
        h("input", { type: "file", id: "fUpload", multiple: true, hidden: true,
          accept: ".docx,.doc,.odt,.rtf,.xlsx,.xls,.ods,.csv,.tsv,.pptx,.ppt,.odp,.pdf,.md,.txt,.log,.json,.jsonl,.yaml,.yml,.toml,.xml,.parquet,.sqlite,.db,.zip,.tar,.gz,.tgz,.bz2,.xz,.7z,.rar,image/*" }),
        h("button", { class: "btn", id: "fRefresh" }, iconNode("refresh"), " Refresh"),
        h("button", { class: "btn primary", id: "fUploadBtn" }, iconNode("upload"), " Upload")),
      h("div", { id: "fNote", class: "muted", style: "font-size:13px;margin:6px 0 12px" }),
      h("section", { id: "managedRetention", class: "card", hidden: true }),
      h("div", { class: "grid files-grid", id: "fList" })));
    const focus = sessionStorage.getItem("mewlith_focus_file");
    sessionStorage.removeItem("mewlith_focus_file");
    let dir = focus ? (focus.includes("/") ? focus.split("/").slice(0, -1).join("/") : ".") : (sessionStorage.getItem("mewlith_files_dir") || ".");
    const fmt = (n) => n == null ? "" : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1048576).toFixed(1)} MB`;
    const retention = $("#managedRetention");
    async function drawRetention(message = "") {
      if (!retention?.isConnected) return;
      let inventory;
      try { inventory = await api("/api/files/managed-retention"); } catch { return; }
      if (!retention.isConnected || inventory.enabled !== true) return;
      retention.hidden = false;
      const status = h("p", {role:"status", class:"muted"}, message);
      const list = h("div", {class:"row",style:"flex-wrap:wrap;align-items:center;gap:8px"});
      const reviewBox = h("div", {"aria-live":"polite",style:"border-top:1px solid var(--line);padding-top:10px;margin-top:12px"});
      retention.replaceChildren(h("h3",null,"Managed chat copies"),
        h("p","muted","Review retained copies from deleted chats. Workspace originals and shared copies stay intact."),
        status, list, reviewBox);
      list.append(h("span",{class:"muted",style:"margin-right:8px"},inventory.total ? inventory.total+" deleted conversation(s) have retained copies." : "No retained copies from deleted chats."));
      for (const scope of inventory.scopes || []) {
        const button=h("button",{type:"button",class:"btn sm"},"Review "+scope);
        button.onclick=async()=>{
          button.disabled=true;reviewBox.replaceChildren(h("p","muted","Checking exact retained copies…"));
          try {
            const plan=await api("/api/files/managed-retention/review",{scope},"POST");
            if(!reviewBox.isConnected)return;
            const names=h("ul",{style:"max-height:180px;overflow:auto;margin:8px 0"},...plan.files.map(file=>h("li",null,file.name+" ("+file.state+")")));
            reviewBox.replaceChildren(h("h4",null,"Review deleted conversation "+scope),
              h("p",null,plan.records+" managed copies · "+plan.revisions+" revisions · "+fmt(plan.exclusive_bytes)+" exclusive storage"),
              h("p","muted",plan.shared_blobs+" shared blob(s) will be preserved. "+plan.pending+" pending cleanup item(s)."),
              names);
            if(plan.blocked||!plan.review_token){
              reviewBox.append(h("p","muted","A task is still active or generating; no removal is available."));return;
            }
            const remove=h("button",{class:"btn danger",type:"button"},"Permanently remove managed copies");
            const cancel=h("button",{class:"btn",type:"button"},"Cancel");
            cancel.onclick=()=>reviewBox.replaceChildren();
            remove.onclick=async()=>{
              remove.disabled=true;cancel.disabled=true;
              try {
                const result=await api("/api/files/managed-retention/remove",{scope,review_token:plan.review_token,confirmation:"REMOVE_MANAGED_COPIES"},"POST");
                await drawRetention(result.records_removed+" managed copy record(s) removed; "+result.blobs_removed+" exclusive blob(s) removed. "+result.pending+" pending. Workspace originals unchanged.");
              } catch(e) {
                await drawRetention(e.message+" No further action was taken; review again.");
              }
            };
            reviewBox.append(h("p","muted","Originals, downloads and backups stay intact. Not forensic erasure. Review expires in five minutes."),
              h("div","row",remove,cancel));
          } catch(e) {reviewBox.replaceChildren(h("p","muted",e.message));}
          finally {button.disabled=false;}
        };
        list.append(button);
      }
      if(inventory.truncated) list.append(h("p","muted","Showing the first 100 deleted conversations; review remaining scopes after cleanup."));
    }
    drawRetention();
    const prevUrl = (p) => `/api/files/preview?path=${encodeURIComponent(p)}&page=1`;
    const dlUrl = (p) => `/api/files/download?path=${encodeURIComponent(p)}`;
    async function draw() {
      let d;
      try { d = await api(`/api/files?dir=${encodeURIComponent(dir)}`); }
      catch (e) { if (dir !== ".") { dir = "."; return draw(); } $("#fList").replaceChildren(h("div", "card", e.message)); return; }
      dir = d.dir; sessionStorage.setItem("mewlith_files_dir", dir);
      const crumbs = dir === "." ? [] : dir.split("/");
      $("#fBreadcrumb").replaceChildren(...[h("a", { href: "#", dataset: { dir: "." } }, "workspace"),
        ...crumbs.map((c, i) => h("a", { href: "#", dataset: { dir: crumbs.slice(0, i + 1).join("/") } }, c))]
        .flatMap((a, i) => i ? [" / ", a] : [a]));
      $("#fNote").textContent = d.libreoffice ? "Previews are rendered with LibreOffice (macros disabled)." : "Install LibreOffice (free) for document/spreadsheet/slides previews and PDF export.";
      const fBtn = (dataset, ico, label, title) =>
        h("button", { class: "btn", dataset, title }, iconNode(ico), " " + label);
      $("#fList").replaceChildren(...(d.items.length ? d.items.map((it) => it.dir
        ? h("div", "card file-card dir",
            h("button", { class: "linkish", dataset: { dir: it.path } }, iconNode("folder"), h("b", null, it.name)),
            h("button", { class: "btn sm", dataset: { pack: it.path },
              title: `Make ${it.name}.zip (deterministic, .git/node_modules/.env left out)` }, iconNode("archive"), " Zip"))
        : h("div", "card file-card",
            it.preview
              ? h("div", "fprev", h("img", { loading: "lazy", src: prevUrl(it.path), alt: `First page of ${it.name}` }))
              : h("div", "fprev none", iconNode("file")),
            h("div", "fmeta", h("b", { title: it.path }, it.name), h("span", "muted", fmt(it.size))),
            h("div", "factions",
              h("a", { class: "btn", href: dlUrl(it.path), download: true }, iconNode("download"), " Download"),
              fBtn({ ask: it.path }, "chat", "Ask agent"),
              /\.(png|jpe?g|webp|bmp|gif)$/i.test(it.name) ? fBtn({ studioImage: it.path }, "edit", "Edit layers") : null,
              /\.design\.json$/i.test(it.name) ? fBtn({ studioDraft: it.path }, "edit", "Open layers") : null,
              /\.(docx|pdf|pptx|xlsx|md|txt)$/i.test(it.name) || /\.document\.json$/i.test(it.name)
                ? fBtn({ openDocument: it.path }, "file", "Open in Documents") : null,
              it.view ? fBtn({ view: it.path }, "eye", "View") : null,
              it.view === "archive" ? frag(
                fBtn({ extract: it.path }, "folder", "Extract"),
                fBtn({ repack: it.path }, "archive", "Clean zip", "Re-pack as a clean zip (drops __MACOSX, .DS_Store, .git, .env…)")) : null)))
        : [h("div", "card muted", "Empty folder. Upload a file or ask the agent to create a document.")]));
      $$(".fprev img").forEach((im) => im.addEventListener("error", () => { im.parentNode.classList.add("none"); setIcon(im.parentNode, "file"); }));
      $$("[data-dir]").forEach((a) => a.onclick = (e) => { e.preventDefault(); dir = a.dataset.dir; draw(); });
      $$("[data-ask]").forEach((b) => b.onclick = () => { state.files = [b.dataset.ask]; location.hash = "#/new"; setTimeout(renderAttachments, 50); });
      $$("[data-view]").forEach((b) => b.onclick = () => viewFile(b.dataset.view));
      // Mount the editor immediately and preserve browser history. This route
      // is explicit rather than relying on a delayed hashchange event.
      const openInVisual = (intent, value) => {
        sessionStorage.setItem(intent, value);
        history.pushState(null, "", "#/visual");
        Promise.resolve(renderRoute()).catch(err => toast("Could not open Visual Studio: " + err.message, "bad"));
      };
      $$("[data-open-document]").forEach((b) => b.onclick = () => {
        sessionStorage.setItem("mewlith_document_open_path", b.dataset.openDocument);
        history.pushState(null, "", "#/documents/advanced");
        Promise.resolve(renderRoute()).catch(err => toast("Could not open Document Assistant: " + err.message, "bad"));
      });
      $$("[data-studio-image]").forEach((b) => b.onclick = () =>
        openInVisual("mewlith_visual_open_image", b.dataset.studioImage));
      $$("[data-studio-draft]").forEach((b) => b.onclick = () =>
        openInVisual("mewlith_visual_open_draft", b.dataset.studioDraft));
      const act = async (action, path, verb) => {
        try { const r = await api("/api/files/archive", { action, path }); toast(`${verb} ${r.path}${r.files != null ? ` (${r.files} files)` : ""}`); draw(); }
        catch (e) { toast(e.message, "bad"); }
      };
      $$("[data-extract]").forEach((b) => b.onclick = () => act("extract", b.dataset.extract, "Extracted to"));
      $$("[data-repack]").forEach((b) => b.onclick = () => act("repack", b.dataset.repack, "Wrote"));
      $$("[data-pack]").forEach((b) => b.onclick = () => act("pack", b.dataset.pack, "Wrote"));
    }
    async function viewFile(path) {
      let d;
      try { d = await api(`/api/files/inspect?path=${encodeURIComponent(path)}`); } catch (e) { toast(e.message, "bad"); return; }
      let body;
      if (d.kind === "archive") {
        const r = d.report;
        body = frag(
          h("p", null,
            r.safe ? h("span", "pill st-live", "safe to extract") : h("span", "pill bad", "unsafe"),
            ` ${r.format} · ${r.files} files · ${fmt(r.unpacked_bytes)} unpacked${r.encrypted ? ` · ${r.encrypted} encrypted` : ""}`),
          [...r.problems, ...r.warnings].map((x) => h("div", "muted", "• " + x)),
          h("div", "tree",
            d.entries.map((e) => {
              const depth = e.name.replace(/\/$/, "").split("/").length - 1;
              const label = e.name.split("/").filter(Boolean).pop() + (e.kind === "dir" ? "/" : "");
              return h("div", { class: "tree-row" + (e.problem ? " bad" : ""), style: `padding-left:${Math.max(0, depth) * 16}px` },
                iconNode(e.kind === "dir" ? "folder" : "file"), h("span", null, label),
                h("span", "muted", (e.kind === "dir" ? "" : fmt(e.size)) + (e.encrypted ? " · encrypted" : "") + (e.problem ? " · " + e.problem : "")));
            }),
            d.truncated ? h("div", "muted", "… more entries") : null));
      } else if (d.kind === "table") {
        const info = d.info || {};
        body = frag(
          h("p", "muted", `${d.total_rows.toLocaleString()} rows · ${d.columns.length} columns`,
            info.delimiter ? frag(" · delimiter ", h("code", null, info.delimiter === "\t" ? "tab" : info.delimiter)) : null,
            (info.encoding ? ` · ${info.encoding}` : "") + ` · first ${d.rows.length} shown`),
          h("div", "table-wrap", h("table", "data",
            h("thead", null, h("tr", null, d.columns.map((c) => h("th", null, c)))),
            h("tbody", null, d.rows.map((r) => h("tr", null,
              r.map((v) => h("td", null, v == null ? h("span", "muted", "-") : String(v)))))))));
      } else if (d.kind === "data") {
        body = h("pre", "code", d.outline.join("\n"));
      } else {
        body = frag(h("p", "muted", "Last 200 lines"), h("pre", "code", d.text));
      }
      mwDialog({ content: dialogContent(frag(
        h("h3", null, iconNode("eye"), " " + path.split("/").pop()),
        h("div", "viewer", body),
        h("div", { class: "toolbar", style: "margin-top:12px" },
          h("span", { style: "flex:1" }),
          h("a", { class: "btn", href: dlUrl(path), download: true }, iconNode("download"), " Download"),
          h("button", { class: "btn primary", dataset: { close: "" } }, "Close")))), label: `View ${path}`, onMount: (m, close) => { $("[data-close]", m).onclick = close; } });
    }
    $("#fRefresh").onclick = draw;
    $("#fUploadBtn").onclick = () => $("#fUpload").click();
    $("#fUpload").onchange = async (e) => {
      for (const f of [...e.target.files]) {
        try { const r = await uploadFile(f, dir === "." ? "uploads" : dir); toast(`Uploaded ${r.path}${r.notes?.length ? " - " + r.notes.join("; ") : ""}`); }
        catch (err) { toast(`${f.name}: ${err.message}`, "bad"); }
      }
      e.target.value = ""; draw();
    };
    await draw();
    if (focus && $("#fList")) {
      const match = $$("[data-view]", $("#fList")).find((b) => b.dataset.view === focus);
      if (match) await viewFile(focus);
      else toast(`File located in ${dir}: ${focus.split("/").pop()} — use Download to open it on your device.`);
    }
  };

  return {};
}

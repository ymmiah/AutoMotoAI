// @ts-check
// Mewlith Doctor page (MEW-02): system checks, issues and one-click fixes.
import { $, $$, h, iconNode } from "./app-dom.js";
import { mwBanner, mwCopyBtn } from "./ui-kit.js";
import { PAGES } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, copyText) @returns {any} */

export function createDoctor(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const copyText = (...a) => ctx.copyText(...a);

  // ---------------------------------------------------------------- Mewlith Doctor (dedicated full-authority panel)
  PAGES.doctor = async function renderDoctor() {
    $("#pageTitle").textContent = "Mewlith Doctor";
    const view = $("#view");
    const headBtn = (id, ico, label, cls = "btn sm", disabled = false) =>
      h("button", { type: "button", class: cls, id, disabled }, h("span", null, iconNode(ico)), label);
    const panel = (titleId, title, body) => h("section", { class: "doctor-panel", "aria-labelledby": titleId },
      h("h3", { id: titleId }, title), body);
    view.replaceChildren(h("div", "page", h("div", "page-inner doctor-page",
      h("header", "doctor-head",
        h("div", "doctor-head-text",
          h("h2", null, "Mewlith Doctor"),
          h("p", "lead", "Checks your offline engine, GGUF models, downloads, ports, settings, and online AI providers, and fixes what it can in one click."),
          h("p", { class: "doctor-summary", id: "doctorStatusBar", role: "status", "aria-live": "polite" },
            h("span", { class: "doctor-dot", id: "doctorOverallDot", dataset: { state: "scan" }, "aria-hidden": "true" }),
            h("b", { id: "doctorOverallPill" }, "Checking"),
            h("span", { class: "doctor-summary-sep", "aria-hidden": "true" }, "·"),
            h("span", { id: "doctorSummaryText" }, "Checking local engine, models, downloads, processes, settings, online providers, and disk space…"))),
        h("div", "doctor-head-acts",
          headBtn("doctorRunScan", "refresh", "Run check"),
          headBtn("doctorCopyReport", "copy", "Copy report"),
          headBtn("doctorFixAll", "shield", "Fix all", "btn sm primary", true))),
      h("div", { id: "doctorBanner", class: "doctor-banner", role: "status", hidden: true }),
      panel("doctorChecksTitle", "System checks",
        h("div", { class: "doctor-list", id: "doctorGrid", role: "list" }, h("p", "doctor-empty muted", "Running diagnostics…"))),
      h("section", { class: "doctor-panel", id: "doctorIssuesWrap", "aria-labelledby": "doctorIssuesTitle" },
        h("h3", { id: "doctorIssuesTitle" }, "Issues and fixes"),
        h("div", { id: "doctorIssuesList", class: "doctor-list", role: "list" }, h("p", "doctor-empty muted", "Running diagnostics…"))))));
    let lastScan = null;
    const pill = $("#doctorOverallPill", view);
    const sumText = $("#doctorSummaryText", view);
    const grid = $("#doctorGrid", view);
    const list = $("#doctorIssuesList", view);
    const fixAllBtn = $("#doctorFixAll", view);
    const scanBtn = $("#doctorRunScan", view);
    const copyBtn = $("#doctorCopyReport", view);
    const banner = $("#doctorBanner", view);
    const showBanner = (msg, kind = "info") => {
      banner.hidden = false;
      banner.className = "doctor-banner";
      banner.replaceChildren(mwBanner(msg, kind, { copy: kind === "bad" ? msg : false }));
    };

    function renderScan(data) {
      lastScan = data;
      const statusMap = {
        healthy: { cls: "ok", label: "All Systems Healthy" },
        warning: { cls: "warn", label: "Needs Attention" },
        critical: { cls: "bad", label: "Action Required" },
      };
      const st = statusMap[data.status] || statusMap.warning;
      pill.textContent = st.label;
      const dot = $("#doctorOverallDot", view);
      if (dot) dot.dataset.state = st.cls;
      sumText.textContent = data.summary || "";
      fixAllBtn.disabled = !(data.auto_fixable_count > 0);

      // Update sidebar badge
      const badge = $("#doctorBadge");
      if (badge) {
        if (data.issue_count > 0) { badge.textContent = String(data.issue_count); badge.hidden = false; }
        else { badge.hidden = true; }
      }

      const cardStatus = { ok: ["ok", "Healthy"], warning: ["warn", "Warning"], critical: ["bad", "Issue"] };
      const checkRows = (data.checks || []).map((c) => {
        const [cls, lbl] = cardStatus[c.status] || ["scan", c.status];
        return h("div", { class: `doctor-row doctor-check doctor-check-${c.status}`, role: "listitem", dataset: { check: c.category || "" } },
          h("span", { class: "doctor-dot", dataset: { state: cls }, "aria-hidden": "true" }),
          h("div", "doctor-row-main", h("b", "doctor-row-title", c.label), h("p", "doctor-row-detail", c.summary)),
          h("span", { class: "doctor-row-state", dataset: { state: cls } }, lbl));
      });
      grid.replaceChildren(...(checkRows.length ? checkRows : [h("p", "doctor-empty muted", "No checks reported.")]));
      const issues = data.issues || [];
      if (!issues.length) {
        list.replaceChildren(h("div", { class: "doctor-row doctor-all-good", role: "listitem" },
          h("span", { class: "doctor-dot", dataset: { state: "ok" }, "aria-hidden": "true" }),
          h("div", "doctor-row-main", h("b", "doctor-row-title", "No issues found"),
            h("p", "doctor-row-detail", "Engine, models, downloads, routing, and system checks all passed."))));
        return;
      }
      list.replaceChildren(...issues.map((iss) => {
        const state = iss.severity === "critical" ? "bad" : "warn";
        return h("div", { class: `doctor-row doctor-issue doctor-issue-${iss.severity}`, role: "listitem", dataset: { issueId: iss.id } },
          h("span", { class: "doctor-dot", dataset: { state }, "aria-hidden": "true" }),
          h("div", "doctor-row-main",
            h("div", "doctor-issue-head",
              h("b", "doctor-row-title", iss.title),
              h("span", { class: "doctor-row-state", dataset: { state } }, iss.severity === "critical" ? "Issue" : "Warning"),
              h("code", "doctor-row-meta", iss.code)),
            h("p", "doctor-row-detail", iss.cause),
            iss.detail && iss.detail !== iss.cause ? h("p", "doctor-row-detail doctor-row-sub", iss.detail) : null),
          h("div", "doctor-issue-acts", iss.auto_fixable && iss.fix_id
            ? h("button", { type: "button", class: "btn sm", dataset: { fixId: iss.fix_id }, title: iss.fix_label || "Fix" }, "Fix")
            : h("a", { class: "btn sm ghost", href: "#/settings" }, "Open Settings")));
      }));
      $$("[data-fix-id]", list).forEach((btn) => {
        btn.onclick = () => runFix({ fix_id: btn.dataset.fixId }, btn);
      });
    }

    async function runScan(quick = true) {
      scanBtn.disabled = true;
      try {
        const data = await api("/api/doctor/scan", { quick });
        renderScan(data);
      } catch (err) {
        toast(`Doctor scan failed: ${err.message}`, "bad");
      } finally {
        scanBtn.disabled = false;
      }
    }

    async function runFix(payload, triggerBtn) {
      if (triggerBtn) triggerBtn.disabled = true;
      fixAllBtn.disabled = true;
      showBanner("Mewlith Doctor is repairing detected issues and re-verifying…", "info");
      try {
        const res = await api("/api/doctor/fix", payload);
        const msgs = (res.applied || []).map((a) => a.action);
        showBanner(msgs.length ? msgs.join(" · ") : "No changes were needed.", res.ok ? "ok" : "warn");
        if (res.scan) renderScan(res.scan);
        else await runScan(true);
        toast(res.ok ? "Mewlith Doctor completed repairs." : "Some fixes could not be applied.", res.ok ? "ok" : "warn");
      } catch (err) {
        showBanner(`Auto-fix failed: ${err.message}`, "bad");
        toast(err.message, "bad");
      } finally {
        if (triggerBtn) triggerBtn.disabled = false;
      }
    }

    scanBtn.onclick = () => runScan(false);
    fixAllBtn.onclick = () => runFix({ fix_all: true }, fixAllBtn);
    copyBtn.replaceWith(mwCopyBtn({ getText: () => lastScan?.report_text || "Mewlith Doctor report unavailable.",
      label: "Doctor report", labelText: "Copy report", small: true }));

    await runScan(true);
  };

  return {};
}

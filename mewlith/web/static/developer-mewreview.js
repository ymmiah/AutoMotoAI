import { copyText as sharedCopyText } from "./copy.js";
/* Mewlith Review v3 panel — Developer Studio (own code).
 *
 * Safety: every string from a report, a diff or a model is rendered
 * with textContent only. No markup injection surface, no inline
 * handlers. Large print, 48px targets, focus rings, dark/light
 * themes, copy buttons on copyable text.
 *
 * Host use: mountDeveloperMewReview({api, host, getProject, status})
 * mounts beside the pulls panel (dsMewReviewRoot) through the app's
 * authenticated api() wrapper.
 * If an element with [data-mewreview-root] exists, it auto-mounts.
 * Options: endpoint, feedbackEndpoint, fetchImpl, copyImpl, theme.
 */
(function () {
  "use strict";

  var SEVERITIES = ["critical", "high", "medium", "low", "info"];
  var DEFAULT_ENDPOINT = "/api/developer/studio/mewreview/review";
  var DEFAULT_FEEDBACK_ENDPOINT = "/api/developer/studio/mewreview/feedback";

  function asText(value) {
    return typeof value === "string" ? value : "";
  }
  function asArray(value) {
    return Array.isArray(value) ? value : [];
  }
  function asNumber(value) {
    return typeof value === "number" && isFinite(value) ? value : 0;
  }
  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function labelled(labelText, control) {
    var wrap = el("label", "mewreview-field");
    wrap.appendChild(el("span", "mewreview-label", labelText));
    wrap.appendChild(control);
    return wrap;
  }
  function selectWith(options) {
    var select = el("select", "mewreview-input");
    options.forEach(function (pair) {
      var option = el("option", "", pair[1]);
      option.value = pair[0];
      select.appendChild(option);
    });
    return select;
  }
  function reportAsText(report) {
    var lines = [];
    lines.push("Mewlith Review: " + (asText(report.verdict) || "no verdict"));
    var triage = report.triage || {};
    lines.push("Risk " + asNumber(triage.risk_score) + "/100, lane " +
               (asText(triage.lane) || "normal"));
    var adviser = report.adviser || {};
    lines.push("Adviser: " + (asText(adviser.status) || "no-model") +
               " (unverified advice only, never the verdict)");
    asArray(report.change_stack).forEach(function (layer) {
      lines.push("Stack: " + asText(layer.layer) + ", " +
                 asArray(layer.files).length + " file(s), " +
                 asNumber(layer.lines) + " lines, risk " + asNumber(layer.risk));
    });
    asArray(report.findings).forEach(function (finding) {
      lines.push(findingAsText(finding));
    });
    var proofs = report.proof_summary || {};
    lines.push("Proof: " + asNumber(proofs.proven) + " proven, " +
               asNumber(proofs.refuted) + " refuted, " +
               asNumber(proofs.unproven) + " unproven of " +
               asNumber(proofs.planned) + " planned.");
    lines.push("Fix, retest, re-review. Push needs approval. Merge is owner-only.");
    return lines.join("\n");
  }
  function findingAsText(finding) {
    var where = asText(finding.file) +
      (asNumber(finding.line) ? ":" + asNumber(finding.line) : "");
    return "[" + (asText(finding.severity) || "info").toUpperCase() + "] " +
      asText(finding.rule) + " " + where + " (" +
      (asText(finding.source) || "deterministic") + ", " +
      (asText(finding.confidence) || "check") + ") Evidence: " +
      asText(finding.evidence) + " Fix: " + asText(finding.fix) +
      " Retest: " + asText(finding.retest);
  }

  function mount(root, options) {
    options = options || {};
    var endpoint = asText(options.endpoint) || DEFAULT_ENDPOINT;
    var feedbackEndpoint =
      asText(options.feedbackEndpoint) || DEFAULT_FEEDBACK_ENDPOINT;
    var fetchImpl = options.fetchImpl ||
      (typeof fetch === "function" ? fetch : null);
    var state = { report: null, theme: options.theme === "light" ? "light" : "dark" };

    root.textContent = "";
    root.classList.add("mewreview");
    root.classList.add(state.theme === "light" ? "mewreview-light" : "mewreview-dark");

    var title = el("h2", "mewreview-title", "Mewlith Review");
    var sub = el("p", "mewreview-sub",
      "Deterministic checks first. Any model is adviser only, never " +
      "the verdict. Works with no model, offline or online.");
    root.appendChild(title);
    root.appendChild(sub);

    var sourceSelect = selectWith([
      ["pasted", "Pasted diff"],
      ["local", "Local change"],
      ["pull-request", "Pull request"]
    ]);
    var refInput = el("input", "mewreview-input");
    refInput.type = "text";
    refInput.placeholder = "Local: blank = working changes, or a branch name. Pull request: its number";
    var diffInput = el("textarea", "mewreview-input mewreview-diff");
    diffInput.placeholder = "Paste a diff here, or choose a local change / pull request.";
    diffInput.rows = 8;
    var adviserToggle = el("input", "mewreview-check");
    adviserToggle.type = "checkbox";
    var proofToggle = el("input", "mewreview-check");
    proofToggle.type = "checkbox";

    var controls = el("div", "mewreview-card");
    controls.appendChild(labelled("Source", sourceSelect));
    controls.appendChild(labelled("Reference", refInput));
    controls.appendChild(labelled("Diff", diffInput));
    controls.appendChild(labelled("Ask adviser model (unverified)", adviserToggle));
    controls.appendChild(labelled("Run sandbox proof (disposable)", proofToggle));

    var runButton = el("button", "mewreview-button", "Run review");
    runButton.type = "button";
    var copyButton = el("button", "mewreview-button", "Copy report");
    copyButton.type = "button";
    var themeButton = el("button", "mewreview-button",
      state.theme === "light" ? "Dark theme" : "Light theme");
    themeButton.type = "button";
    themeButton.setAttribute("aria-pressed", String(state.theme === "light"));
    var actions = el("div", "mewreview-row");
    actions.appendChild(runButton);
    actions.appendChild(copyButton);
    actions.appendChild(themeButton);
    controls.appendChild(actions);
    root.appendChild(controls);

    var status = el("p", "mewreview-status",
      "No review yet. Deterministic core needs no model.");
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    root.appendChild(status);

    var summaryCard = el("div", "mewreview-card");
    summaryCard.appendChild(el("h3", "mewreview-heading", "Verdict and triage"));
    var summary = el("p", "mewreview-summary", "Run a review to see the verdict.");
    summaryCard.appendChild(summary);
    summaryCard.appendChild(el("h3", "mewreview-heading", "Change stack — review in order"));
    var stackBox = el("div", "mewreview-stack");
    summaryCard.appendChild(stackBox);
    summaryCard.appendChild(el("h3", "mewreview-heading", "Whole-codebase context"));
    var contextBox = el("p", "mewreview-sub", "No context yet.");
    summaryCard.appendChild(contextBox);
    summaryCard.appendChild(el("h3", "mewreview-heading", "Sandbox proof"));
    var proofBox = el("div", "mewreview-proofs");
    summaryCard.appendChild(proofBox);
    summaryCard.appendChild(el("p", "mewreview-sub",
      "Learning rules: accept / false-positive feedback is counted " +
      "and audited. A rule snoozes only after 3 false positives " +
      "with no accepts, never for critical security rules. Any " +
      "accept re-enables it."));
    root.appendChild(summaryCard);

    var findingsCard = el("div", "mewreview-card");
    findingsCard.appendChild(el("h3", "mewreview-heading",
      "Findings — evidence, fix, retest"));
    var severityFilter = selectWith([["", "All severities"]].concat(
      SEVERITIES.map(function (sev) { return [sev, sev]; })));
    var sourceFilter = selectWith([
      ["", "All sources"],
      ["deterministic", "Deterministic"],
      ["adviser-unverified", "Adviser (unverified)"]
    ]);
    var filterRow = el("div", "mewreview-row");
    filterRow.appendChild(labelled("Severity", severityFilter));
    filterRow.appendChild(labelled("Source", sourceFilter));
    var count = el("span", "mewreview-sub", "");
    count.setAttribute("role", "status");
    filterRow.appendChild(count);
    findingsCard.appendChild(filterRow);
    var findingsBox = el("div", "mewreview-findings");
    findingsCard.appendChild(findingsBox);
    root.appendChild(findingsCard);

    function setStatus(text) {
      status.textContent = text;
    }

    function copyText(text, button) {
      var done = function (ok) {
        button.textContent = ok ? "Copied" : "Copy failed";
        setStatus(ok ? "Copied to clipboard."
                     : "Copy failed. Select the text and copy manually.");
      };
      if (typeof options.copyImpl === "function") {
        return Promise.resolve(options.copyImpl(text)).then(
          function () { done(true); }, function () { done(false); });
        return;
      }
      done(false);
      return Promise.resolve(null);
    }

    function sendFeedback(finding, kind, button) {
      if (!fetchImpl) {
        setStatus("Feedback needs the in-app endpoint.");
        return Promise.resolve(null);
      }
      button.disabled = true;
      return fetchImpl(feedbackEndpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ feedback: [{ rule: asText(finding.rule), kind: kind }] })
      }).then(function (response) {
        return response.json();
      }).then(function (body) {
        if (body && body.error) {
          setStatus("Feedback refused: " + asText(body.error.message));
        } else {
          setStatus("Feedback recorded for " + asText(finding.rule) +
                    " (" + kind + "). Saved: " + String(Boolean(body && body.saved)) + ".");
        }
      }).catch(function () {
        setStatus("Feedback could not be sent.");
      }).then(function () { button.disabled = false; });
    }

    function renderFindings() {
      var report = state.report;
      findingsBox.textContent = "";
      if (!report) {
        count.textContent = "";
        return;
      }
      var sev = severityFilter.value || "";
      var src = sourceFilter.value || "";
      var all = asArray(report.findings);
      var shown = all.filter(function (finding) {
        return (!sev || finding.severity === sev) &&
               (!src || finding.source === src);
      });
      shown.forEach(function (finding) {
        var severity = SEVERITIES.indexOf(finding.severity) >= 0
          ? finding.severity : "info";
        var item = el("div", "mewreview-finding");
        var head = el("p", "mewreview-finding-head");
        head.appendChild(el("span", "mewreview-sev mewreview-sev-" + severity,
          severity.toUpperCase()));
        head.appendChild(el("span", "",
          " " + asText(finding.rule) + " · " + asText(finding.category) +
          " · " + asText(finding.confidence) + " · " + asText(finding.source)));
        item.appendChild(head);
        var where = asText(finding.file) +
          (asNumber(finding.line) ? ":" + asNumber(finding.line) : "");
        item.appendChild(el("p", "mewreview-where", where));
        item.appendChild(el("p", "", "Evidence: " + asText(finding.evidence)));
        item.appendChild(el("p", "", "Fix: " + asText(finding.fix)));
        item.appendChild(el("p", "", "Retest: " + asText(finding.retest)));
        var row = el("div", "mewreview-row");
        var copyFinding = el("button", "mewreview-button mewreview-button-small",
          "Copy finding");
        copyFinding.type = "button";
        copyFinding.addEventListener("click", function () {
          return copyText(findingAsText(finding), copyFinding);
        });
        row.appendChild(copyFinding);
        if (finding.source === "deterministic") {
          var accept = el("button", "mewreview-button mewreview-button-small", "Accept");
          accept.type = "button";
          accept.addEventListener("click", function () {
            return sendFeedback(finding, "accept", accept);
          });
          var falsePositive = el("button",
            "mewreview-button mewreview-button-small", "False positive");
          falsePositive.type = "button";
          falsePositive.addEventListener("click", function () {
            return sendFeedback(finding, "false-positive", falsePositive);
          });
          row.appendChild(accept);
          row.appendChild(falsePositive);
        }
        item.appendChild(row);
        findingsBox.appendChild(item);
      });
      if (!shown.length) {
        findingsBox.appendChild(el("p", "mewreview-sub",
          "No findings match these filters."));
      }
      count.textContent = shown.length + " of " + all.length + " findings";
    }

    function renderReport(report) {
      state.report = report && typeof report === "object" ? report : {};
      report = state.report;
      var triage = report.triage || {};
      var summaryData = report.summary || {};
      var adviser = report.adviser || {};
      summary.textContent =
        "Verdict " + (asText(report.verdict) || "unknown") +
        " · Risk " + asNumber(triage.risk_score) + "/100" +
        " · Lane " + (asText(triage.lane) || "normal") +
        " · " + asNumber(summaryData.deterministic) + " deterministic" +
        " · " + asNumber(summaryData.adviser_unverified) + " adviser-unverified" +
        " · " + asNumber(summaryData.lines_added) + " added / " +
        asNumber(summaryData.lines_removed) + " removed" +
        " · Adviser " + (asText(adviser.status) || "no-model") +
        ". Fix, retest, re-review. Push needs approval. Merge is owner-only.";

      stackBox.textContent = "";
      var stack = asArray(report.change_stack);
      if (!stack.length) {
        stackBox.appendChild(el("p", "mewreview-sub", "No change layers."));
      }
      stack.forEach(function (layer) {
        stackBox.appendChild(el("p", "mewreview-layer",
          asText(layer.layer) + " · " + asArray(layer.files).length +
          " file(s) · " + asNumber(layer.lines) + " lines · risk " +
          asNumber(layer.risk) + " · " + asText(layer.why) +
          (layer.depends_on ? " Depends on " + asText(layer.depends_on) + "." : "")));
      });

      var context = report.context || {};
      var impact = context.impact || {};
      var notes = asArray(context.notes).map(asText).filter(Boolean);
      contextBox.textContent =
        "Indexed " + asNumber(context.indexed_files) + " file(s), " +
        asNumber(context.symbols) + " symbol(s). Dependents: " +
        asArray(impact.dependents).length +
        ". Related tests: " + asArray(impact.related_tests).length +
        ". Sensitive areas: " +
        (asArray(impact.sensitive_areas).join(", ") || "none") +
        ". Unknown to index: " + asArray(impact.unknown_to_index).length +
        " file(s), labelled not faked." +
        (notes.length ? " Notes: " + notes.join(" ") : "");

      proofBox.textContent = "";
      var proofSummary = report.proof_summary || {};
      proofBox.appendChild(el("p", "mewreview-sub",
        asNumber(proofSummary.proven) + " proven, " +
        asNumber(proofSummary.refuted) + " refuted, " +
        asNumber(proofSummary.unproven) + " unproven of " +
        asNumber(proofSummary.planned) +
        " planned. No sandbox runner means unproven, never claimed proven."));
      asArray(report.proofs).forEach(function (proof) {
        proofBox.appendChild(el("p", "mewreview-proof",
          asText(proof.rule) + " " + asText(proof.file) + " — " +
          (asText(proof.status) || "unproven") + ". " + asText(proof.plan)));
      });

      renderFindings();
      setStatus("Review complete: " + (asText(report.verdict) || "unknown") + ".");
      return report;
    }

    function runReview() {
      if (!fetchImpl) {
        setStatus("Review endpoint is not available in this preview.");
        return Promise.resolve(null);
      }
      var source = sourceSelect.value || "pasted";
      var payload = {
        source: source,
        ref: refInput.value || "",
        use_adviser: Boolean(adviserToggle.checked),
        use_proof: Boolean(proofToggle.checked)
      };
      if (source === "pasted") {
        payload.diff = diffInput.value || "";
        if (!payload.diff.trim()) {
          setStatus("Paste a diff first, or choose a local change / pull request.");
          return Promise.resolve(null);
        }
      }
      runButton.disabled = true;
      setStatus("Running deterministic review" +
        (payload.use_adviser ? " with adviser" : " with no model") + "…");
      return fetchImpl(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function (response) {
        return response.json();
      }).then(function (body) {
        if (body && body.error) {
          setStatus("Review refused: " + asText(body.error.message));
          return null;
        }
        return renderReport(body);
      }).catch(function () {
        setStatus("Review could not be reached. Deterministic core " +
                  "still runs in-app; check the endpoint and retry.");
        return null;
      }).then(function (result) {
        runButton.disabled = false;
        return result;
      });
    }

    function setTheme(theme) {
      state.theme = theme === "light" ? "light" : "dark";
      root.classList.remove("mewreview-light");
      root.classList.remove("mewreview-dark");
      root.classList.add(state.theme === "light" ? "mewreview-light" : "mewreview-dark");
      themeButton.textContent = state.theme === "light" ? "Dark theme" : "Light theme";
      themeButton.setAttribute("aria-pressed", String(state.theme === "light"));
      return state.theme;
    }

    runButton.addEventListener("click", runReview);
    copyButton.addEventListener("click", function () {
      if (!state.report) {
        setStatus("Run a review first, then copy the report.");
        return;
      }
      return copyText(reportAsText(state.report), copyButton);
    });
    themeButton.addEventListener("click", function () {
      setTheme(state.theme === "light" ? "dark" : "light");
    });
    severityFilter.addEventListener("change", renderFindings);
    sourceFilter.addEventListener("change", renderFindings);

    return {
      renderReport: renderReport,
      runReview: runReview,
      setTheme: setTheme,
      getReport: function () { return state.report; },
      elements: {
        sourceSelect: sourceSelect, refInput: refInput, diffInput: diffInput,
        adviserToggle: adviserToggle, proofToggle: proofToggle,
        runButton: runButton, copyButton: copyButton, themeButton: themeButton,
        severityFilter: severityFilter, sourceFilter: sourceFilter,
        status: status, summary: summary, findingsBox: findingsBox, count: count
      }
    };
  }

  var api = { mount: mount, reportAsText: reportAsText, findingAsText: findingAsText };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (typeof window !== "undefined") {
    window.MewlithReview = api;
    if (typeof document !== "undefined" &&
        typeof document.querySelector === "function") {
      var auto = document.querySelector("[data-mewreview-root]");
      if (auto) mount(auto, {});
    }
  }
})();

/* Developer Studio mount (in-app): beside the pulls panel, through the app's
 * authenticated api() wrapper (launch token + CSRF), never raw fetch. The
 * open project is injected at run time so local / pull-request diffs and
 * codebase context resolve through the existing trust roots server-side. */
export function mountDeveloperMewReview({api, host, getProject, status}) {
  const root = host.querySelector("#dsMewReviewRoot");
  if (!root || typeof window === "undefined" || !window.MewlithReview) return null;
  const fetchImpl = async (url, options) => {
    let body = {};
    try { body = JSON.parse(options?.body || "{}"); } catch { body = {}; }
    const project = typeof getProject === "function" ? getProject() : null;
    if (project?.project) body.project = project.project;
    if (body.source === "local" && !String(body.ref || "").trim()) body.ref = "working";
    try {
      const data = await api(url, body);
      return { json: async () => data };
    } catch (error) {
      const data = error?.data && typeof error.data === "object"
        ? error.data : { error: { message: error?.message || "Review refused." } };
      if (typeof status === "function") status("Mewlith Review: " + (data.error?.message || error?.message || "refused"), true);
      return { json: async () => data };
    }
  };
  return window.MewlithReview.mount(root, {
    endpoint: "/api/developer/studio/mewreview/review",
    feedbackEndpoint: "/api/developer/studio/mewreview/feedback",
    fetchImpl,
    copyImpl: (text) => sharedCopyText(text).then((ok) => {
      if (!ok) throw new Error("copy failed");
    }),
  });
}

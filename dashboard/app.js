(() => {
  "use strict";

  const state = {
    data: null,
    view: "internships",
    filter: "matching",
    query: "",
    minScore: 0,
    sort: "score",
  };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(raw) {
    if (!raw || typeof raw !== "string") return null;
    try {
      const u = new URL(raw);
      return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
    } catch {
      return null;
    }
  }

  function fmtDateTime(iso, tz = "Asia/Kolkata") {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "—";
    return (
      new Intl.DateTimeFormat("en-IN", {
        timeZone: tz,
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).format(d) + (tz === "Asia/Kolkata" ? " IST" : "")
    );
  }

  function fmtDeadline(dateStr) {
    if (!dateStr) return "—";
    const p = String(dateStr).slice(0, 10).split("-");
    return p.length === 3 ? `${p[2]}/${p[1]}/${p[0]}` : dateStr;
  }

  function pillClass(status) {
    const s = String(status || "").toLowerCase();
    if (s === "success" || s === "active" || s === "sent") return "pill-ok";
    if (s.includes("scrutiny") || s === "partial" || s === "pending") return "pill-warn";
    if (s === "error" || s === "failed" || s === "closed" || s === "expired" || s.includes("disabled")) {
      return "pill-err";
    }
    return "pill-info";
  }

  function scoreClass(score) {
    if (score >= 75) return "score-high";
    if (score >= 50) return "score-mid";
    return "score-low";
  }

  function detectDataSources() {
    const params = new URLSearchParams(window.location.search);
    const explicit = params.get("data");
    if (explicit && (explicit.startsWith("https://") || explicit.startsWith("./"))) {
      return [explicit];
    }
    const bucket = Math.floor(Date.now() / (5 * 60 * 1000));
    const sources = [];
    // When served from GitHub Pages (<owner>.github.io/<repo>/), read live state branch JSON
    if (window.location.hostname.endsWith(".github.io")) {
      const owner = window.location.hostname.split(".")[0];
      const segs = window.location.pathname.split("/").filter(Boolean);
      const repo = segs[0] || "VTU68";
      sources.push(`https://raw.githubusercontent.com/${owner}/${repo}/state/dashboard.json?v=${bucket}`);
    }
    sources.push(`./data/dashboard.json?v=${bucket}`);
    sources.push(`../state/dashboard.json?v=${bucket}`);
    return sources;
  }

  async function fetchDashboardData() {
    const sources = detectDataSources();
    let lastErr = null;
    for (const url of sources) {
      try {
        const resp = await fetch(url, { cache: "no-store" });
        if (resp.ok) {
          return await resp.json();
        }
        lastErr = new Error(`HTTP ${resp.status} loading ${url}`);
      } catch (err) {
        lastErr = err;
      }
    }
    throw lastErr || new Error("Could not load dashboard.json feed.");
  }

  function renderOverview() {
    const d = state.data;
    if (!d) return;
    const m = d.meta || {};
    const tz = d.timezone || "Asia/Kolkata";

    document.getElementById("kpi-total").textContent = m.total_discovered ?? 0;
    document.getElementById("kpi-expired").textContent = `${m.expired_count ?? 0} expired`;
    document.getElementById("kpi-active").textContent = m.active_free_remote_count ?? 0;
    document.getElementById("kpi-matching").textContent = m.matching_count ?? 0;
    document.getElementById("kpi-matching-sub").textContent =
      `${m.open_matching_count ?? 0} open · ${m.under_scrutiny_matching_count ?? 0} scrutiny`;
    document.getElementById("kpi-new").textContent = m.new_count ?? 0;
    document.getElementById("kpi-sent").textContent = m.notifications_sent_total ?? 0;
    document.getElementById("kpi-alerts-sub").textContent =
      `${m.notifications_pending_count ?? 0} pending · ${m.notifications_failed_count ?? 0} failed`;

    const lastScan = d.recent_scans && d.recent_scans[0];
    const pill = document.getElementById("status-pill");
    const overallStatus = lastScan ? lastScan.status : d.baseline_completed ? "active" : "waiting";
    pill.textContent = overallStatus;
    pill.className = `pill ${pillClass(overallStatus)}`;

    document.getElementById("last-scan-meta").textContent = d.last_successful_scan_at
      ? `Last scan: ${fmtDateTime(d.last_successful_scan_at, tz)}`
      : "No scans yet";
    document.getElementById("generated-meta").textContent = d.generated_at
      ? `Updated ${fmtDateTime(d.generated_at, tz)}`
      : "";
  }

  function renderInternships() {
    const tbody = document.getElementById("internships-tbody");
    const d = state.data;
    if (!d) return;

    const q = state.query.toLowerCase();
    const list = (d.internships || []).filter((item) => {
      if (state.filter === "matching" && !item.matches_filters) return false;
      if (state.filter === "open" && (!item.matches_filters || item.company_under_scrutiny)) return false;
      if (state.filter === "scrutiny" && !item.company_under_scrutiny) return false;
      if (state.filter === "new" && !item.is_new) return false;
      if (state.filter === "rejected" && item.matches_filters) return false;
      if (item.profile_match_score < state.minScore) return false;
      if (q) {
        const hay = [
          item.role,
          item.company_name,
          ...(item.required_skills || []),
          ...(item.matched_skills || []),
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    list.sort((a, b) => {
      if (state.sort === "deadline") {
        return (a.deadline || "9999-12-31").localeCompare(b.deadline || "9999-12-31");
      }
      if (state.sort === "newest") return b.id - a.id;
      if (state.sort === "company") return a.company_name.localeCompare(b.company_name);
      if (a.company_under_scrutiny !== b.company_under_scrutiny) {
        return a.company_under_scrutiny ? 1 : -1;
      }
      return b.profile_match_score - a.profile_match_score;
    });

    document.getElementById("results-count").textContent = `${list.length} listing${list.length === 1 ? "" : "s"}`;

    if (list.length === 0) {
      tbody.innerHTML = '<tr><td colspan="6" class="empty">No listings match the current filters.</td></tr>';
      return;
    }

    tbody.innerHTML = list
      .map((item) => {
        const applyUrl = safeUrl(item.application_url);
        const detailsUrl = safeUrl(item.details_url);
        const skills = (item.matched_skills || []).slice(0, 5).join(" · ");
        const newTag = item.is_new ? ' <span class="pill pill-info">NEW</span>' : "";
        const rejNote =
          !item.matches_filters && item.filter_reasons && item.filter_reasons.length
            ? `<div class="skills-inline" style="color:#f85149">${esc(item.filter_reasons[0])}</div>`
            : "";

        return `
          <tr class="clickable" data-id="${item.id}">
            <td>
              <div class="role-title">${esc(item.role)}${newTag}</div>
              <div class="company-name">${esc(item.company_name)}</div>
              ${skills ? `<div class="skills-inline">${esc(skills)}</div>` : ""}
            </td>
            <td class="mono-cell">${esc(item.duration_display)}</td>
            <td class="mono-cell">${esc(fmtDeadline(item.deadline))}</td>
            <td class="mono-cell ${scoreClass(item.profile_match_score)}">${item.profile_match_score}%</td>
            <td>
              <span class="pill ${pillClass(item.application_status)}">${esc(item.application_status)}</span>
              ${rejNote}
            </td>
            <td class="right" data-stop="1">
              ${applyUrl ? `<a class="link-apply" href="${esc(applyUrl)}" target="_blank" rel="noopener noreferrer">Apply</a>` : ""}
              ${detailsUrl ? `<a class="link-view" href="${esc(detailsUrl)}" target="_blank" rel="noopener noreferrer">View</a>` : ""}
            </td>
          </tr>`;
      })
      .join("");

    tbody.querySelectorAll("tr[data-id]").forEach((row) => {
      row.addEventListener("click", (e) => {
        if (e.target.closest("[data-stop='1']")) return;
        const id = Number(row.getAttribute("data-id"));
        const item = (state.data.internships || []).find((x) => x.id === id);
        if (item) openDrawer(item);
      });
    });
  }

  function renderScans() {
    const tbody = document.getElementById("scans-tbody");
    const tz = (state.data && state.data.timezone) || "Asia/Kolkata";
    const scans = (state.data && state.data.recent_scans) || [];
    if (scans.length === 0) {
      tbody.innerHTML = '<tr><td colspan="8" class="empty">No scan runs recorded yet.</td></tr>';
      return;
    }
    tbody.innerHTML = scans
      .map(
        (s) => `
          <tr>
            <td class="mono-cell">${esc(fmtDateTime(s.started_at, tz))}${s.is_baseline ? " [base]" : ""}</td>
            <td class="mono-cell">${esc(s.trigger)}</td>
            <td><span class="pill ${pillClass(s.status)}">${esc(s.status)}</span></td>
            <td class="mono-cell right">${s.total_fetched ?? 0}</td>
            <td class="mono-cell right">${s.new_found ?? 0}</td>
            <td class="mono-cell right">${s.reopened_found ?? 0}</td>
            <td class="mono-cell right">${s.notifications_sent ?? 0}</td>
            <td class="mono-cell right">${s.duration_ms != null ? (s.duration_ms / 1000).toFixed(1) + "s" : "—"}</td>
          </tr>`,
      )
      .join("");
  }

  function renderErrors() {
    const box = document.getElementById("errors-list");
    const tz = (state.data && state.data.timezone) || "Asia/Kolkata";
    const errs = (state.data && state.data.recent_errors) || [];
    if (errs.length === 0) {
      box.innerHTML = '<div class="empty">No errors recorded.</div>';
      return;
    }
    box.innerHTML = errs
      .map(
        (e) => `
          <div class="error-item">
            <div style="display:flex;justify-content:space-between;gap:8px;margin-bottom:4px;">
              <span class="pill pill-err">${esc(e.source || "error")}</span>
              <span class="meta-mono">${esc(fmtDateTime(e.timestamp, tz))}</span>
            </div>
            <div>${esc(e.message)}</div>
          </div>`,
      )
      .join("");
  }

  function openDrawer(item) {
    document.getElementById("drawer-id").textContent = `ID #${item.id}`;
    document.getElementById("drawer-title").textContent = item.role;
    document.getElementById("drawer-company").textContent = item.company_name;

    const applyUrl = safeUrl(item.application_url);
    const detailsUrl = safeUrl(item.details_url);
    const siteUrl = safeUrl(item.company_website);
    const bd = item.score_breakdown || {};

    const linksHtml = [
      applyUrl ? `<a class="btn-link" style="color:#3fb950;border-color:rgba(63,185,80,.4)" href="${esc(applyUrl)}" target="_blank" rel="noopener noreferrer">Apply Now</a>` : "",
      detailsUrl ? `<a class="btn-link" href="${esc(detailsUrl)}" target="_blank" rel="noopener noreferrer">View Details</a>` : "",
      siteUrl ? `<a class="btn-link" href="${esc(siteUrl)}" target="_blank" rel="noopener noreferrer">Company Website</a>` : "",
    ]
      .filter(Boolean)
      .join("");

    const matchedTags = (item.matched_skills || []).map((s) => `<span class="tag tag-match">${esc(s)}</span>`).join("");
    const skillTags = (item.required_skills || []).map((s) => `<span class="tag">${esc(s)}</span>`).join("");
    const rejectBox =
      !item.matches_filters && item.filter_reasons && item.filter_reasons.length
        ? `<div class="banner banner-error"><strong>Filter Rejection:</strong> ${esc(item.filter_reasons.join("; "))}</div>`
        : "";
    const changesHtml =
      item.changes && item.changes.length
        ? `<div><div class="detail-label" style="margin-bottom:6px">Change History</div>${item.changes
            .slice()
            .reverse()
            .map(
              (c) =>
                `<div style="margin-bottom:5px"><span class="meta-mono">${esc(c.event_type)} · ${esc(fmtDateTime(c.detected_at))}</span><div>${esc(c.summary)}</div></div>`,
            )
            .join("")}</div>`
        : "";

    document.getElementById("drawer-body").innerHTML = `
      <div style="display:flex;flex-wrap:wrap;gap:8px">${linksHtml}</div>
      <div class="detail-grid">
        <div><div class="detail-label">Type / Mode</div><div>${esc(item.internship_type)} · ${esc(item.internship_mode)}</div></div>
        <div><div class="detail-label">Duration</div><div class="mono-cell">${esc(item.duration_display)}</div></div>
        <div><div class="detail-label">Stipend</div><div class="mono-cell">${esc(item.stipend || "Not specified")}</div></div>
        <div><div class="detail-label">Job Offer</div><div>${item.is_job_offer ? esc(item.job_offer_package ? "Yes (₹" + Number(item.job_offer_package).toLocaleString("en-IN") + "/yr)" : "Yes") : "Not specified"}</div></div>
        <div><div class="detail-label">Deadline</div><div class="mono-cell">${esc(fmtDeadline(item.deadline))}</div></div>
        <div><div class="detail-label">MCA Eligibility</div><div>${esc(item.mca_eligibility || "Unspecified")}</div></div>
        <div><div class="detail-label">Application Status</div><div><span class="pill ${pillClass(item.application_status)}">${esc(item.application_status)}</span></div></div>
        <div><div class="detail-label">Profile Match</div><div class="mono-cell ${scoreClass(item.profile_match_score)}">${item.profile_match_score}% (R:${bd.role_score ?? 0} S:${bd.skill_score ?? 0} B:${bd.bonus_total ?? 0})</div></div>
      </div>
      ${rejectBox}
      ${matchedTags ? `<div><div class="detail-label" style="margin-bottom:6px">Matched Profile Skills</div><div class="tag-row">${matchedTags}</div></div>` : ""}
      ${skillTags ? `<div><div class="detail-label" style="margin-bottom:6px">Portal Skills</div><div class="tag-row">${skillTags}</div></div>` : ""}
      <div><div class="detail-label" style="margin-bottom:6px">Description</div><div style="color:#cfd7e3;white-space:pre-line">${esc(item.description || "No summary provided.")}</div></div>
      ${changesHtml}
      <div class="meta-mono">First discovered: ${esc(fmtDateTime(item.first_discovered_at))} · Last updated: ${esc(fmtDateTime(item.last_updated_at))}</div>
    `;
    document.getElementById("drawer-backdrop").classList.remove("hidden");
  }

  function closeDrawer() {
    document.getElementById("drawer-backdrop").classList.add("hidden");
  }

  function bindEvents() {
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.view = btn.getAttribute("data-view");
        document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
        ["internships", "scans", "errors"].forEach((v) => {
          document.getElementById(`view-${v}`).classList.toggle("hidden", v !== state.view);
        });
      });
    });

    document.querySelectorAll(".filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filter = btn.getAttribute("data-filter");
        document.querySelectorAll(".filter-btn").forEach((b) => b.classList.toggle("active", b === btn));
        renderInternships();
      });
    });

    document.getElementById("search-input").addEventListener("input", (e) => {
      state.query = e.target.value.trim();
      renderInternships();
    });

    document.getElementById("min-score").addEventListener("input", (e) => {
      state.minScore = Math.max(0, Math.min(100, Number(e.target.value) || 0));
      renderInternships();
    });

    document.getElementById("sort-select").addEventListener("change", (e) => {
      state.sort = e.target.value;
      renderInternships();
    });

    document.getElementById("drawer-close").addEventListener("click", closeDrawer);
    document.getElementById("drawer-close-scrim").addEventListener("click", closeDrawer);
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeDrawer();
    });
  }

  async function init() {
    bindEvents();
    try {
      state.data = await fetchDashboardData();
      renderOverview();
      renderInternships();
      renderScans();
      renderErrors();
    } catch (err) {
      const banner = document.getElementById("error-banner");
      banner.textContent =
        "No published dashboard.json found yet. Run the 'VTU68 Monitor' workflow in GitHub Actions to generate the initial state snapshot.";
      banner.classList.remove("hidden");
      document.getElementById("status-pill").textContent = "pending";
      document.getElementById("internships-tbody").innerHTML =
        '<tr><td colspan="6" class="empty">Waiting for initial monitor scan.</td></tr>';
      console.warn(err);
    }
  }

  init();
})();

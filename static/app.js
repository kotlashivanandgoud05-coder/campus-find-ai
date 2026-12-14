"use strict";
(() => {
  const $ = (sel) => document.querySelector(sel);
  const statusEl = $("#status");
  const STATUS_TEXT = {
    awaiting_verification: "Waiting for ownership verification",
    pending_review: "Waiting for campus staff review",
    verified: "Verified - arrange the handover",
    locked: "Locked after too many failed attempts - visit the Security Office",
    rejected: "Rejected by staff",
    closed: "Closed - the item was returned through another match",
  };
  let current = null; // {id, token, kind}

  const announce = (msg) => { statusEl.textContent = msg; };

  // Build DOM safely: text always goes through textContent (no innerHTML => no XSS).
  function h(tag, attrs = {}, ...kids) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    for (const kid of kids) node.append(kid);
    return node;
  }

  const store = {
    read() { try { return JSON.parse(localStorage.getItem("lf_reports") || "[]"); } catch { return []; } },
    add(entry) {
      try { localStorage.setItem("lf_reports", JSON.stringify([entry, ...this.read()].slice(0, 5))); } catch { /* optional */ }
    },
  };

  async function api(path, options = {}) {
    const res = await fetch(path, options);
    let body = {};
    try { body = await res.json(); } catch { /* non-JSON error */ }
    if (!res.ok) {
      const detail = Array.isArray(body.detail) ? "Please check the form fields." : body.detail;
      throw new Error(detail || `Request failed (${res.status})`);
    }
    return body;
  }

  function renderMatches(matches, kind) {
    const box = $("#matches");
    box.replaceChildren();
    if (!matches.length) {
      box.append(h("p", { class: "hint" }, "No matches yet. We will notify you as soon as one appears."));
      return;
    }
    for (const m of matches) {
      const card = h("article", { class: "card", "aria-label": `Match ${m.match_id}` });
      card.append(h("h4", {}, `Possible match: ${m.other.category.replace("_", " ")} (${m.score}% confidence)`));
      card.append(h("span", { class: "badge" }, STATUS_TEXT[m.status] || m.status));
      if (m.other.image_url) {
        card.append(h("img", { src: m.other.image_url, alt: `Photo of the ${kind === "lost" ? "found" : "lost"} item: ${m.other.description}` }));
      }
      const dl = h("dl");
      for (const [label, value] of [["Description", m.other.description], ["Where", m.other.location],
                                    ["When (UTC)", m.other.time.replace("T", " ")]]) {
        dl.append(h("dt", {}, label), h("dd", {}, value));
      }
      card.append(dl, h("p", { class: "hint" }, `Why: ${m.reasoning}`));
      if (m.status === "verified") {
        card.append(h("p", {}, `Handover: ${m.handover}. Contact: ${m.contact}`));
      }
      if (m.can_verify) card.append(verifyForm(m));
      box.append(card);
    }
  }

  function verifyForm(m) {
    const form = h("form", { novalidate: "" });
    form.append(h("p", {}, `Answer these to prove ownership (${m.attempts_left} attempts left):`));
    m.questions.forEach((q, i) => {
      const id = `q-${m.match_id}-${i}`;
      form.append(h("label", { for: id }, q), h("textarea", { id, rows: "2", maxlength: "400", required: "" }));
    });
    const err = h("p", { class: "error", role: "alert" });
    form.append(err, h("button", { type: "submit" }, "Verify ownership"));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.textContent = "";
      const answers = [...form.querySelectorAll("textarea")].map((t) => t.value.trim()).filter(Boolean);
      if (!answers.length) { err.textContent = "Please answer at least one question."; return; }
      try {
        const r = await api(`/matches/${m.match_id}/verify`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Report-Token": current.token },
          body: JSON.stringify({ answers }),
        });
        announce(r.message + (r.handover ? ` Collect at: ${r.handover}.` : ""));
        await refresh();
      } catch (ex) { err.textContent = ex.message; }
    });
    return form;
  }

  async function refresh() {
    if (!current) return;
    const headers = { "X-Report-Token": current.token };
    const [m, n] = await Promise.all([
      api(`/reports/${current.id}/matches`, { headers }),
      api(`/reports/${current.id}/notifications`, { headers }),
    ]);
    current.kind = m.report.kind;
    renderMatches(m.matches, current.kind);
    const list = $("#notifications");
    list.replaceChildren();
    if (!n.notifications.length) list.append(h("li", { class: "hint" }, "None yet."));
    for (const item of n.notifications) list.append(h("li", {}, item.message));
  }

  // --- report form ---------------------------------------------------------
  const form = $("#report-form");
  const kindRadios = form.querySelectorAll("input[name=kind]");
  const hiddenWrap = $("#hidden-wrap");
  const selectedKind = () => form.querySelector("input[name=kind]:checked").value;
  kindRadios.forEach((r) => r.addEventListener("change", () => {
    const found = selectedKind() === "found";
    hiddenWrap.hidden = !found;
    $("#hidden_details").required = found;
  }));

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#form-error");
    err.textContent = "";
    const kind = selectedKind();
    const data = new FormData(form);
    data.delete("kind");
    const when = new Date($("#time").value);
    if (!$("#time").value || Number.isNaN(when.getTime())) { err.textContent = "Please choose when it happened."; return; }
    data.set("time", when.toISOString());
    if (kind === "lost") data.delete("hidden_details");
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const r = await api(`/${kind}`, { method: "POST", body: data });
      current = { id: r.id, token: r.token, kind };
      store.add(current);
      $("#report-id").value = r.id;
      $("#report-token").value = r.token;
      $("#saved").textContent = `Saved as report #${r.id}. Keep this access code: ${r.token}`;
      announce(`Report #${r.id} submitted. ${r.matches.length} possible match${r.matches.length === 1 ? "" : "es"} found.`);
      form.reset();
      hiddenWrap.hidden = true;
      await refresh();
    } catch (ex) { err.textContent = ex.message; announce("Could not submit: " + ex.message); }
    finally { btn.disabled = false; }
  });

  $("#check-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = Number($("#report-id").value);
    const token = $("#report-token").value.trim();
    if (!Number.isInteger(id) || id < 1 || !token) { announce("Enter your report number and access code."); return; }
    current = { id, token };
    try { await refresh(); announce("Matches updated."); }
    catch (ex) { announce(ex.message); }
  });

  // Prefill from the most recent report saved in this browser (optional convenience).
  const last = store.read()[0];
  if (last) { $("#report-id").value = last.id; $("#report-token").value = last.token; }


  // --- Browse found items -----------------------------------------------

  let browseItemsData = [];

  function renderBrowseItems() {
    const container = $("#browse-items");
    const empty = $("#browse-empty");

    const search = $("#browse-search").value.trim().toLowerCase();
    const category = $("#category-filter").value;

    const filtered = browseItemsData.filter((item) => {
      const description = item.description.toLowerCase();
      const itemCategory = item.attributes?.category || "other";

      const matchesSearch =
        description.includes(search) ||
        item.location.toLowerCase().includes(search);

      const matchesCategory =
        category === "all" || itemCategory === category;

      return matchesSearch && matchesCategory;
    });

    container.replaceChildren();
    empty.hidden = filtered.length !== 0;

    if (!filtered.length) return;

    filtered.forEach((item) => {
      const card = h("article", { class: "browse-card" });

      if (item.image_url) {
        card.append(
          h("img", {
            class: "browse-image",
            src: item.image_url,
            alt: item.description,
            loading: "lazy"
          })
        );
      } else {
        const placeholder = h("div", {
          class: "browse-placeholder"
        });
        placeholder.textContent = "📦";
        card.append(placeholder);
      }

      const content = h("div", { class: "browse-card-content" });

      const badge = h("span", { class: "browse-category" });
      badge.textContent = item.attributes?.category || "Other";

      const title = h("h3");
      title.textContent = item.description;

      const location = h("p", { class: "browse-location" });
      location.textContent = `📍 ${item.location}`;

      const date = h("p", { class: "browse-date" });
      const parsedDate = new Date(item.time);
      date.textContent = Number.isNaN(parsedDate.getTime())
        ? "Date unavailable"
        : parsedDate.toLocaleDateString();

      const footer = h("div", { class: "browse-card-footer" });
      const status = h("span", { class: "browse-status" });
      status.textContent = "Found item";

      const reportLink = h("a", {
        href: "#report",
        class: "browse-report-link"
      });
      reportLink.textContent = "Report similar item →";

      footer.append(status, reportLink);
      content.append(badge, title, location, date, footer);
      card.append(content);
      container.append(card);
    });
  }

  async function loadBrowseItems() {
    const container = $("#browse-items");

    try {
      const result = await api("/api/items");
      browseItemsData = result.items || [];
      renderBrowseItems();
    } catch (error) {
      container.replaceChildren(
        h("p", { class: "error" },
          "Unable to load found items. Please refresh the page.")
      );
      console.error("Browse items error:", error);
    }
  }

  $("#browse-search").addEventListener("input", renderBrowseItems);
  $("#category-filter").addEventListener("change", renderBrowseItems);

  loadBrowseItems();

})();

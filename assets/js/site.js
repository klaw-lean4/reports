(() => {
  const dataEl = document.getElementById("site-data");
  const DATA = dataEl ? JSON.parse(dataEl.textContent) : null;

  // Theme Toggle (zero-flash, root html[data-theme])
  const html = document.documentElement;
  const themeBtn = document.getElementById("themeToggle");
  const themeMeta = document.getElementById("themeColorMeta");

  function syncThemeUi(theme) {
    if (themeMeta) themeMeta.setAttribute("content", theme === "obsidian" ? "#0a0b0e" : "#f8f7f4");
    if (themeBtn) {
      const isDark = theme === "obsidian";
      themeBtn.setAttribute("aria-pressed", String(isDark));
      themeBtn.setAttribute("aria-label", isDark ? "라이트 모드로 전환" : "다크 모드로 전환");
    }
  }

  function applyTheme(next, persist) {
    html.setAttribute("data-theme-switching", "1");
    html.setAttribute("data-theme", next);
    syncThemeUi(next);
    if (persist) {
      try { localStorage.setItem("klaw-report-theme", next); } catch (_) {}
    }
    void html.offsetWidth;
    requestAnimationFrame(() => html.removeAttribute("data-theme-switching"));
  }

  syncThemeUi(html.getAttribute("data-theme") || "mist");
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const next = html.getAttribute("data-theme") === "obsidian" ? "mist" : "obsidian";
      applyTheme(next, true);
    });
  }
  if (window.matchMedia) {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onMq = e => {
      try {
        const saved = localStorage.getItem("klaw-report-theme");
        if (saved === "obsidian" || saved === "mist") return;
      } catch (_) {}
      applyTheme(e.matches ? "obsidian" : "mist", false);
    };
    if (mq.addEventListener) mq.addEventListener("change", onMq);
    else if (mq.addListener) mq.addListener(onMq);
  }

  // Reading Progress Bar & Scroll Spy
  const progressBar = document.getElementById("readProgress");
  const navLinks = Array.from(document.querySelectorAll(".top-nav a[href^='#']"));
  const tocLinks = Array.from(document.querySelectorAll(".toc-list a[href^='#']"));

  function updateScrollState() {
    if (progressBar) {
      const max = document.documentElement.scrollHeight - window.innerHeight;
      const pct = max > 0 ? Math.min(100, Math.max(0, (window.scrollY / max) * 100)) : 0;
      progressBar.style.width = pct.toFixed(1) + "%";
    }
    const updateSpy = (links, cls) => {
      if (!links.length) return;
      let current = links[0];
      const y = window.scrollY + 130;
      for (const a of links) {
        const target = document.getElementById(a.getAttribute("href").slice(1));
        if (target && target.offsetTop <= y) current = a;
      }
      links.forEach(a => a.classList.toggle(cls, a === current));
    };
    updateSpy(navLinks, "is-current");
    updateSpy(tocLinks, "is-active");
  }
  window.addEventListener("scroll", updateScrollState, { passive: true });
  window.addEventListener("resize", updateScrollState, { passive: true });
  updateScrollState();

  // Print Report Button (Archive page)
  const printBtn = document.getElementById("printReportBtn");
  if (printBtn) {
    printBtn.addEventListener("click", () => window.print());
  }

  // Collision-free ? Popover & Chart Point Tooltip
  const tipEl = document.getElementById("globalTooltip");
  let pinned = null;
  function showTip(trigger) {
    if (!tipEl) return;
    const text = trigger.getAttribute("data-tip");
    if (!text) return;
    tipEl.textContent = text;
    tipEl.setAttribute("data-open", "true");
    tipEl.setAttribute("aria-hidden", "false");
    if (trigger.classList.contains("q-tip")) trigger.setAttribute("aria-expanded", "true");
    const r = trigger.getBoundingClientRect();
    const tw = tipEl.offsetWidth || 260;
    const th = tipEl.offsetHeight || 72;
    const left = Math.max(16, Math.min(r.left + r.width / 2 - tw / 2, window.innerWidth - tw - 16));
    let top = r.top - th - 10;
    if (top < 12) top = r.bottom + 10;
    tipEl.style.left = left + "px";
    tipEl.style.top = top + "px";
  }
  function hideTip() {
    if (!tipEl) return;
    tipEl.setAttribute("data-open", "false");
    tipEl.setAttribute("aria-hidden", "true");
    if (pinned) {
      pinned.setAttribute("aria-expanded", "false");
      pinned = null;
    }
    document.querySelectorAll('.q-tip[aria-expanded="true"]').forEach(el => el.setAttribute("aria-expanded", "false"));
  }
  document.addEventListener("mouseover", e => {
    const t = e.target.closest(".q-tip, .chart-point");
    if (t) showTip(t);
  });
  document.addEventListener("mouseout", e => {
    const t = e.target.closest(".q-tip, .chart-point");
    if (t && pinned !== t) hideTip();
  });
  document.addEventListener("focusin", e => {
    const t = e.target.closest(".q-tip, .chart-point");
    if (t) showTip(t);
  });
  document.addEventListener("focusout", e => {
    const t = e.target.closest(".q-tip, .chart-point");
    if (t && pinned !== t) hideTip();
  });
  document.addEventListener("click", e => {
    const t = e.target.closest(".q-tip");
    if (t) {
      e.preventDefault();
      e.stopPropagation();
      if (pinned === t) hideTip();
      else { hideTip(); pinned = t; showTip(t); }
      return;
    }
    if (pinned) hideTip();
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") hideTip();
    if ((e.key === "Enter" || e.key === " ") && document.activeElement && document.activeElement.classList.contains("q-tip")) {
      e.preventDefault();
      const t = document.activeElement;
      if (pinned === t) hideTip();
      else { hideTip(); pinned = t; showTip(t); }
    }
  });
  window.addEventListener("scroll", () => { if (pinned) hideTip(); }, { passive: true });

  // Accordion bindings (Findings & Build History)
  function setAccordionState(btn, bodySel, open, openLabel, closedLabel) {
    const body = btn.parentElement.querySelector(bodySel);
    if (!body) return;
    body.classList.toggle("hidden", !open);
    btn.setAttribute("aria-expanded", String(open));
    const lbl = btn.querySelector(".toggle-label");
    if (lbl) lbl.textContent = open ? openLabel : closedLabel;
  }

  function bindAccordions(container, bodySel, openLabel, closedLabel) {
    if (!container) return;
    container.querySelectorAll(".accordion-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        const body = btn.parentElement.querySelector(bodySel);
        if (!body) return;
        const nextOpen = body.classList.contains("hidden");
        setAccordionState(btn, bodySel, nextOpen, openLabel, closedLabel);
      });
    });
  }
  const findingsList = document.getElementById("findingsList");
  bindAccordions(findingsList, ".finding-body", "접기", "원문 비교");
  bindAccordions(document.getElementById("buildList"), ".build-detail", "접기", "세부 정보");

  // Expand/Collapse All Findings
  const toggleAllBtn = document.getElementById("toggleAllFindings");
  if (toggleAllBtn && findingsList) {
    let allOpen = false;
    toggleAllBtn.addEventListener("click", () => {
      allOpen = !allOpen;
      findingsList.querySelectorAll(".accordion-btn").forEach(btn => {
        setAccordionState(btn, ".finding-body", allOpen, "접기", "원문 비교");
      });
      toggleAllBtn.textContent = allOpen ? "모두 접기" : "모두 펼치기";
    });
  }

  const commentBtn = document.getElementById("commentToggle");
  const commentBox = document.getElementById("commentBox");
  if (commentBtn && commentBox) {
    commentBtn.addEventListener("click", () => commentBox.classList.toggle("hidden"));
  }

  if (!DATA) return;

  // Act 1: Hierarchy Extended Toggle
  const extBtn = document.getElementById("extHierBtn");
  const extGrid = document.getElementById("hierExtGrid");
  if (extBtn && extGrid) {
    extBtn.addEventListener("click", () => {
      const open = extGrid.classList.toggle("hidden") === false;
      extBtn.textContent = open ? "핵심 8개만 보기" : `확장 ${DATA.hierExtCount}종 더 보기`;
    });
  }

  // Act 2: 4-Step Pipeline Tabs
  const pipeTrace = document.getElementById("pipeTrace");
  document.querySelectorAll(".pipe-tab").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".pipe-tab").forEach(b => {
        b.classList.remove("is-active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("is-active");
      btn.setAttribute("aria-selected", "true");
      const s = DATA.pipeSteps[Number(btn.dataset.step)];
      if (s && pipeTrace) {
        pipeTrace.innerHTML = "";
        const mkBox = (label, code, hot) => {
          const d = document.createElement("div");
          d.className = "oled-tile";
          if (hot) d.style.borderColor = "rgba(240,100,56,0.42)";
          const l = document.createElement("div");
          l.className = "font-code";
          l.style.cssText = `font-size:11px;margin-bottom:8px;color:${hot ? "#ff855e" : "#8c95a6"}`;
          l.textContent = label;
          const c = document.createElement("div");
          c.className = "font-code";
          c.style.cssText = "font-size:12.5px;line-height:1.65;color:#f3f4f6";
          c.textContent = code;
          d.append(l, c);
          return d;
        };
        pipeTrace.append(mkBox(s.inLabel, s.inCode, false), mkBox(s.outLabel, s.outCode, true));
      }
    });
  });

  // Act 3: Scope Toggle (Core vs All)
  const kpiGrid = document.getElementById("kpiGrid");
  document.querySelectorAll(".scope-tab").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".scope-tab").forEach(b => {
        b.classList.remove("is-active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("is-active");
      btn.setAttribute("aria-selected", "true");
      const list = DATA.kpis[btn.dataset.scope] || [];
      if (kpiGrid) {
        kpiGrid.innerHTML = "";
        list.forEach(item => {
          const card = document.createElement("div");
          card.className = "surface-card";
          card.style.cssText = "display:flex;flex-direction:column;justify-content:space-between;gap:12px;padding:20px;";
          const head = document.createElement("div");
          head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;";
          const lbl = document.createElement("span");
          lbl.style.cssText = "font-size:12px;font-weight:600;color:var(--sm-ink-muted);";
          lbl.textContent = item.label;
          const q = document.createElement("span");
          q.className = "q-tip";
          q.setAttribute("role", "button");
          q.setAttribute("tabindex", "0");
          q.setAttribute("aria-label", item.label + " 설명");
          q.setAttribute("data-tip", item.tip);
          q.textContent = "?";
          head.append(lbl, q);
          const body = document.createElement("div");
          const val = document.createElement("div");
          val.className = "font-kpi";
          val.textContent = item.value;
          const d = document.createElement("div");
          d.className = "font-num";
          d.style.cssText = `font-size:12px;margin-top:6px;color:${item.ok ? "var(--sm-ok)" : "var(--sm-ink-muted)"};`;
          d.textContent = item.delta;
          body.append(val, d);
          card.append(head, body);
          kpiGrid.append(card);
        });
      }
    });
  });

  // Act 3: Detail Drawers (Corpora / Signals)
  let activeDrawer = null;
  const drawerEl = document.getElementById("detailDrawer");
  document.querySelectorAll(".drawer-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const kind = btn.dataset.drawer;
      document.querySelectorAll(".drawer-btn").forEach(b => b.classList.remove("is-active"));
      if (activeDrawer === kind) {
        activeDrawer = null;
        if (drawerEl) drawerEl.classList.add("hidden");
        return;
      }
      activeDrawer = kind;
      btn.classList.add("is-active");
      if (drawerEl) {
        drawerEl.innerHTML = DATA.drawers[kind] || "";
        drawerEl.classList.remove("hidden");
      }
    });
  });

  // Act 3: Findings Filter (Grade + Keyword Search)
  let activeGrade = "ALL";
  const searchInput = document.getElementById("findingSearch");
  function applyFindingFilter() {
    if (!findingsList) return;
    const q = (searchInput ? searchInput.value : "").trim().toLowerCase();
    findingsList.querySelectorAll(".list-item").forEach(row => {
      const gradeOk = activeGrade === "ALL" || row.dataset.grade === activeGrade;
      const textOk = !q || row.textContent.toLowerCase().includes(q);
      row.classList.toggle("hidden", !(gradeOk && textOk));
    });
  }
  document.querySelectorAll(".grade-filter").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".grade-filter").forEach(b => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      activeGrade = btn.dataset.grade;
      applyFindingFilter();
    });
  });
  if (searchInput) {
    searchInput.addEventListener("input", applyFindingFilter);
  }

  // Act 4: Growth Chart Tabs
  const chartWrap = document.getElementById("chartWrap");
  document.querySelectorAll(".chart-tab").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".chart-tab").forEach(b => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      const key = btn.dataset.metric;
      if (chartWrap && DATA.charts[key]) {
        chartWrap.innerHTML = DATA.charts[key];
      }
    });
  });
})();

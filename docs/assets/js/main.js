import { SITE_DATA } from "./site-data.js";

function bindCounts() {
  const map = {
    freecad_version: SITE_DATA.project.freecad_version,
    unit_tests: SITE_DATA.counts.unit_tests,
    headless_tests: SITE_DATA.counts.headless_tests,
    gui_scripts: SITE_DATA.counts.gui_scripts,
    e2e_scripts: SITE_DATA.counts.e2e_scripts,
    mcp_tools: SITE_DATA.counts.mcp_tools,
    reusable_tools: SITE_DATA.counts.reusable_tools,
    adrs: SITE_DATA.counts.adrs,
  };
  document.querySelectorAll("[data-bind]").forEach((el) => {
    const key = el.dataset.bind;
    if (key in map) {
      el.textContent = String(map[key]);
    }
  });
}

function initTheme() {
  const toggle = document.getElementById("theme-toggle");
  const label = document.getElementById("theme-label");
  const stored = localStorage.getItem("walter-site-theme");
  const initial = stored === "light" ? "light" : "dark";

  const apply = (theme) => {
    document.documentElement.setAttribute("data-theme", theme);
    label.textContent = theme === "light" ? "Blueprint" : "Graphite";
    localStorage.setItem("walter-site-theme", theme);
  };

  apply(initial);
  toggle.addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme");
    apply(current === "light" ? "dark" : "light");
  });
}

function initTriangleSimulator() {
  const dagTree = document.getElementById("sim-dag-tree");
  const inspector = document.getElementById("sim-dag-inspector");
  const revBadge = document.getElementById("sim-rev-badge");
  const modeBadge = document.getElementById("sim-mode-badge");
  const simLed = document.getElementById("sim-led");
  const selectionLabel = document.getElementById("sim-selection-label");
  const consoleEl = document.getElementById("sim-console");

  const face7 = document.getElementById("vp-face7");
  const sideFront = document.getElementById("vp-side-front");
  const sideRight = document.getElementById("vp-side-right");
  const dimGroup = document.getElementById("vp-dim-thickness");
  const thicknessText = document.getElementById("vp-thickness-text");
  const holesGroup = document.getElementById("vp-holes");
  const editOverlay = document.getElementById("vp-edit-overlay");

  const slider = document.getElementById("sim-thickness-slider");
  const sliderVal = document.getElementById("sim-thickness-val");
  const selectFaceBtn = document.getElementById("sim-select-face7");
  const addHolesBtn = document.getElementById("sim-btn-holes");
  const editModeBtn = document.getElementById("sim-btn-editmode");
  const undoBtn = document.getElementById("sim-btn-undo");

  const state = {
    revision: 4,
    thickness: 6.0,
    selectedNode: "Parameters",
    selectedFace: null,
    hasHoles: false,
    editMode: false,
    undoStack: [],
    logs: [],
  };

  function logEvent(entry) {
    state.logs.push(JSON.stringify(entry, null, 2));
    if (state.logs.length > 6) {
      state.logs.shift();
    }
    consoleEl.textContent = state.logs.join("\n\n");
    consoleEl.scrollTop = consoleEl.scrollHeight;
  }

  function buildDagNodes() {
    const nodes = [
      {
        id: "Parameters",
        type: "App::VarSet",
        depth: 0,
        detail: `Parameters.Thickness = ${state.thickness.toFixed(1)} mm; Parameters.HoleDia = 4.5 mm`,
      },
      {
        id: "MountingBracket",
        type: "PartDesign::Body",
        depth: 0,
        detail: "Tip: EdgeFillet · Solids: 1 · Origin-anchored",
      },
      {
        id: "XY_Plane",
        type: "App::Plane",
        depth: 1,
        detail: "Origin support plane (TNP-safe anchor)",
      },
      {
        id: "BaseSketch",
        type: "Sketcher::SketchObject",
        depth: 1,
        detail: state.editMode
          ? "Status: IN EDIT MODE (Task Panel open)"
          : "DoF = 0 · Constrained to XY_Plane",
      },
      {
        id: "BasePlate",
        type: "PartDesign::Pad",
        depth: 1,
        detail: `Length = Parameters.Thickness (${state.thickness.toFixed(1)} mm)`,
      },
    ];

    if (state.hasHoles) {
      nodes.push({
        id: "M4_Pattern",
        type: "PartDesign::Pocket",
        depth: 1,
        detail: "4x M4 holes (d=4.5 mm) inserted before EdgeFillet (ADR-0019)",
      });
    }

    nodes.push({
      id: "EdgeFillet",
      type: "PartDesign::Fillet",
      depth: 1,
      detail: "Dress-up at Body tail · R = 1.5 mm",
    });

    return nodes;
  }

  function renderPartGeometry() {
    const pxHeight = Math.round(state.thickness * 3);
    const frontY = 95 + pxHeight;
    const rightBackY = 35 + pxHeight;

    sideFront.setAttribute("points", `0,95 200,95 200,${frontY} 0,${frontY}`);
    sideRight.setAttribute("points", `200,95 260,35 260,${rightBackY} 200,${frontY}`);

    const lines = dimGroup.querySelectorAll("line");
    lines[0].setAttribute("y2", String(rightBackY));
    lines[2].setAttribute("y1", String(rightBackY));
    lines[2].setAttribute("y2", String(rightBackY));
    thicknessText.setAttribute("y", String(Math.round((35 + rightBackY) / 2) + 4));
    thicknessText.textContent = `${state.thickness.toFixed(1)} mm`;
    sliderVal.textContent = `${state.thickness.toFixed(1)} mm`;
    slider.value = String(state.thickness);

    holesGroup.hidden = !state.hasHoles;
    face7.classList.toggle("selected", state.selectedFace === "Face7");
    editOverlay.hidden = !state.editMode;
  }

  function renderDag() {
    const nodes = buildDagNodes();
    dagTree.replaceChildren();
    nodes.forEach((node) => {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dag-node";
      btn.dataset.depth = String(node.depth);
      if (state.selectedNode === node.id) {
        btn.classList.add("selected");
      }

      const nameSpan = document.createElement("span");
      nameSpan.textContent = node.id;

      const typeSpan = document.createElement("span");
      typeSpan.className = "dag-type";
      typeSpan.textContent = node.type;

      btn.append(nameSpan, typeSpan);
      btn.addEventListener("click", () => {
        state.selectedNode = node.id;
        renderDag();
      });

      li.appendChild(btn);
      dagTree.appendChild(li);
    });

    const active = nodes.find((n) => n.id === state.selectedNode) || nodes[0];
    inspector.textContent = `${active.id} (${active.type}): ${active.detail}`;
  }

  function renderStatus() {
    revBadge.textContent = `state_revision: ${state.revision}`;
    modeBadge.textContent = state.editMode
      ? "Edit Mode: BaseSketch (Blocked)"
      : "Edit Mode: Ready";
    modeBadge.classList.toggle("badge-ok", !state.editMode);
    modeBadge.classList.toggle("badge-busy", state.editMode);
    simLed.classList.toggle("busy", state.editMode);
    selectionLabel.textContent = state.selectedFace
      ? `Selection: BasePlate.${state.selectedFace}`
      : "Selection: None";
    undoBtn.disabled = state.undoStack.length === 0;
    editModeBtn.textContent = state.editMode
      ? "Close Sketch Task Panel (Resume Ready)"
      : "Simulate Open Sketch (BUSY_IN_EDIT_MODE)";
  }

  function renderAll() {
    renderDag();
    renderPartGeometry();
    renderStatus();
  }

  function selectFace7() {
    state.selectedFace = "Face7";
    state.selectedNode = "BasePlate";
    renderAll();
    logEvent({
      tool: "get_selection",
      status: "ok",
      selection: [
        {
          object_name: "BasePlate",
          sub_element: "Face7",
          body_name: "MountingBracket",
          normal: [0, 0, 1],
        },
      ],
    });
  }

  face7.addEventListener("click", selectFace7);
  face7.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectFace7();
    }
  });
  selectFaceBtn.addEventListener("click", selectFace7);

  let committedThickness = state.thickness;
  slider.addEventListener("input", () => {
    state.thickness = Number(slider.value);
    renderPartGeometry();
    renderDag();
  });

  slider.addEventListener("change", () => {
    const nextThickness = Number(slider.value);
    if (state.editMode) {
      state.thickness = committedThickness;
      renderAll();
      logEvent({
        tool: "set_parameter",
        status: "aborted",
        error_code: "BUSY_IN_EDIT_MODE",
        in_edit: "BaseSketch",
        message: "Close active Sketch task panel before mutating VarSet.Thickness.",
      });
      return;
    }
    if (nextThickness === committedThickness) {
      return;
    }
    state.undoStack.push({
      action: "WALTER: set Parameters.Thickness",
      revision: state.revision,
      thickness: committedThickness,
      hasHoles: state.hasHoles,
    });
    const expected = state.revision;
    committedThickness = nextThickness;
    state.thickness = nextThickness;
    state.revision += 1;
    state.selectedNode = "Parameters";
    renderAll();
    logEvent({
      tool: "set_parameter",
      transaction: "WALTER: set Parameters.Thickness",
      expected_revision: expected,
      value_mm: nextThickness,
      recompute: "valid (1 solid)",
      state_revision: state.revision,
    });
  });

  addHolesBtn.addEventListener("click", () => {
    if (state.editMode) {
      logEvent({
        tool: "bolt_pattern_holes",
        status: "aborted",
        error_code: "BUSY_IN_EDIT_MODE",
        in_edit: "BaseSketch",
        state_revision: state.revision,
      });
      return;
    }
    if (state.hasHoles) {
      logEvent({
        tool: "bolt_pattern_holes",
        status: "no_op",
        message: "M4_Pattern already present on BasePlate. Press Ctrl+Z to revert.",
        state_revision: state.revision,
      });
      return;
    }
    state.undoStack.push({
      action: "WALTER: add 4x M4 hole pattern",
      revision: state.revision,
      thickness: state.thickness,
      hasHoles: false,
    });
    const expected = state.revision;
    state.selectedFace = "Face7";
    state.hasHoles = true;
    state.revision += 1;
    state.selectedNode = "M4_Pattern";
    renderAll();
    logEvent({
      tool: "run_reusable_tool (bolt_pattern_holes)",
      transaction: "WALTER: add 4x M4 hole pattern",
      expected_revision: expected,
      sketch_dof: 0,
      inserted_before: "EdgeFillet",
      state_revision: state.revision,
    });
  });

  editModeBtn.addEventListener("click", () => {
    state.editMode = !state.editMode;
    renderAll();
    logEvent(
      state.editMode
        ? {
            observer: "Gui.ActiveDocument.getInEdit()",
            active_task_panel: "BaseSketch",
            ai_writes: "blocked (BUSY_IN_EDIT_MODE)",
          }
        : {
            observer: "Gui.ActiveDocument.getInEdit()",
            active_task_panel: null,
            ai_writes: "ready",
            state_revision: state.revision,
          }
    );
  });

  undoBtn.addEventListener("click", () => {
    if (state.undoStack.length === 0) {
      return;
    }
    const prev = state.undoStack.pop();
    state.thickness = prev.thickness;
    committedThickness = prev.thickness;
    state.hasHoles = prev.hasHoles;
    state.revision = prev.revision;
    state.selectedNode = "MountingBracket";
    renderAll();
    logEvent({
      action: "Std_Undo (Ctrl+Z)",
      reverted_transaction: prev.action,
      state_revision: state.revision,
      status: "rolled_back_atomically",
    });
  });

  renderAll();
  logEvent({
    tool: "bridge_hello",
    protocol_version: SITE_DATA.project.protocol_version,
    active_document: "Bracket_Live.FCStd",
    state_revision: state.revision,
    status: "connected",
  });
}

function initToolExplorer() {
  const tabMcp = document.getElementById("tab-mcp");
  const tabReusable = document.getElementById("tab-reusable");
  const searchInput = document.getElementById("tool-search");
  const filterBar = document.getElementById("tool-category-filters");
  const countBar = document.getElementById("tool-count-bar");
  const grid = document.getElementById("tool-grid");

  const state = {
    source: "mcp",
    category: "All",
    query: "",
  };

  function getCategories() {
    if (state.source === "mcp") {
      return ["All", ...Object.keys(SITE_DATA.mcp_categories)];
    }
    const cats = Array.from(new Set(SITE_DATA.reusable_tools.map((t) => t.category)));
    return ["All", ...cats];
  }

  function renderFilters() {
    const categories = getCategories();
    if (!categories.includes(state.category)) {
      state.category = "All";
    }
    filterBar.replaceChildren();
    categories.forEach((cat) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip mono";
      if (state.category === cat) {
        btn.classList.add("active");
      }
      if (cat === "All") {
        const total =
          state.source === "mcp" ? SITE_DATA.mcp_tools.length : SITE_DATA.reusable_tools.length;
        btn.textContent = `All (${total})`;
      } else if (state.source === "mcp") {
        btn.textContent = `${cat} (${SITE_DATA.mcp_categories[cat]})`;
      } else {
        const n = SITE_DATA.reusable_tools.filter((t) => t.category === cat).length;
        btn.textContent = `${cat} (${n})`;
      }
      btn.addEventListener("click", () => {
        state.category = cat;
        renderFilters();
        renderTools();
      });
      filterBar.appendChild(btn);
    });
  }

  function renderTools() {
    const q = state.query.trim().toLowerCase();
    grid.replaceChildren();

    if (state.source === "mcp") {
      const items = SITE_DATA.mcp_tools.filter((tool) => {
        if (state.category !== "All" && tool.category !== state.category) {
          return false;
        }
        if (!q) {
          return true;
        }
        const paramText = [...tool.required_params, ...tool.optional_params]
          .join(" ")
          .toLowerCase();
        return (
          tool.name.toLowerCase().includes(q) ||
          tool.description.toLowerCase().includes(q) ||
          tool.category.toLowerCase().includes(q) ||
          paramText.includes(q)
        );
      });

      countBar.textContent = `Showing ${items.length} of ${SITE_DATA.mcp_tools.length} MCP tools from walter_mcp/server.py`;

      items.forEach((tool) => {
        const card = document.createElement("article");
        card.className = "tool-card";

        const head = document.createElement("div");
        head.className = "tool-head";

        const name = document.createElement("span");
        name.className = "tool-name mono";
        name.textContent = tool.name;

        const mode = document.createElement("span");
        mode.className = `tool-mode mono ${tool.mutates_state ? "rw" : "ro"}`;
        mode.textContent = tool.mutates_state ? "TX + REV" : "READ-ONLY";

        head.append(name, mode);

        const desc = document.createElement("p");
        desc.className = "tool-desc";
        desc.textContent = tool.description;

        const meta = document.createElement("div");
        meta.className = "tool-meta mono";

        const catPill = document.createElement("span");
        catPill.className = "param-pill";
        catPill.textContent = tool.category;
        meta.appendChild(catPill);

        const combinedParams = [
          ...tool.required_params.map((name) => ({ name, required: true })),
          ...tool.optional_params.map((name) => ({ name, required: false })),
        ];
        combinedParams.slice(0, 4).forEach((param) => {
          const p = document.createElement("span");
          p.className = `param-pill${param.required ? " req" : ""}`;
          p.textContent = param.required ? `${param.name}*` : param.name;
          meta.appendChild(p);
        });
        if (combinedParams.length > 4) {
          const more = document.createElement("span");
          more.className = "param-pill";
          more.textContent = `+${combinedParams.length - 4} more`;
          meta.appendChild(more);
        }

        card.append(head, desc, meta);
        grid.appendChild(card);
      });
    } else {
      const items = SITE_DATA.reusable_tools.filter((tool) => {
        if (state.category !== "All" && tool.category !== state.category) {
          return false;
        }
        if (!q) {
          return true;
        }
        return (
          tool.id.toLowerCase().includes(q) ||
          tool.description.toLowerCase().includes(q) ||
          tool.tags.join(" ").toLowerCase().includes(q) ||
          tool.required_params.join(" ").toLowerCase().includes(q)
        );
      });

      countBar.textContent = `Showing ${items.length} of ${SITE_DATA.reusable_tools.length} promoted tools from walter_tools/registry.json`;

      items.forEach((tool) => {
        const card = document.createElement("article");
        card.className = "tool-card";

        const head = document.createElement("div");
        head.className = "tool-head";

        const name = document.createElement("span");
        name.className = "tool-name mono";
        name.textContent = tool.id;

        const mode = document.createElement("span");
        mode.className = "tool-mode mono ro";
        mode.textContent = `${tool.test_status.toUpperCase()} · FC ${tool.verified_freecad_version}`;

        head.append(name, mode);

        const desc = document.createElement("p");
        desc.className = "tool-desc";
        desc.textContent = tool.description;

        const meta = document.createElement("div");
        meta.className = "tool-meta mono";

        const catPill = document.createElement("span");
        catPill.className = "param-pill";
        catPill.textContent = tool.category;
        meta.appendChild(catPill);

        tool.native_objects_created.forEach((objType) => {
          const pill = document.createElement("span");
          pill.className = "param-pill req";
          pill.textContent = objType;
          meta.appendChild(pill);
        });

        tool.required_params.slice(0, 3).forEach((param) => {
          const pill = document.createElement("span");
          pill.className = "param-pill";
          pill.textContent = `${param}*`;
          meta.appendChild(pill);
        });

        card.append(head, desc, meta);
        grid.appendChild(card);
      });
    }
  }

  tabMcp.addEventListener("click", () => {
    state.source = "mcp";
    state.category = "All";
    tabMcp.classList.add("active");
    tabMcp.setAttribute("aria-selected", "true");
    tabReusable.classList.remove("active");
    tabReusable.setAttribute("aria-selected", "false");
    renderFilters();
    renderTools();
  });

  tabReusable.addEventListener("click", () => {
    state.source = "reusable";
    state.category = "All";
    tabReusable.classList.add("active");
    tabReusable.setAttribute("aria-selected", "true");
    tabMcp.classList.remove("active");
    tabMcp.setAttribute("aria-selected", "false");
    renderFilters();
    renderTools();
  });

  searchInput.addEventListener("input", () => {
    state.query = searchInput.value;
    renderTools();
  });

  renderFilters();
  renderTools();
}

function initQuickStart() {
  const clientGroup = document.getElementById("qs-client-group");
  const installGroup = document.getElementById("qs-install-group");
  const installCmdEl = document.getElementById("qs-install-cmd");
  const mcpTitleEl = document.getElementById("qs-mcp-title");
  const mcpCmdEl = document.getElementById("qs-mcp-cmd");
  const jsonSnippetEl = document.getElementById("qs-json-snippet");

  const state = {
    client: "claude",
    install: "appimage",
  };

  const port = SITE_DATA.project.bridge_port;
  const installMap = {
    appimage: [
      "git clone https://github.com/ee-kapranov/walter-cad-assistant.git",
      "cd walter-cad-assistant",
      "uv sync",
      "python3 scripts/install_addon.py --target appimage",
      "# Symlinked to ~/.local/share/FreeCAD/v1-1/Mod/WalterBridge",
    ].join("\n"),
    flatpak: [
      "git clone https://github.com/ee-kapranov/walter-cad-assistant.git",
      "cd walter-cad-assistant",
      "uv sync",
      "python3 scripts/install_addon.py --target flatpak",
      "# Symlinked to ~/.var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod/WalterBridge",
    ].join("\n"),
    system: [
      "git clone https://github.com/ee-kapranov/walter-cad-assistant.git",
      "cd walter-cad-assistant",
      "uv sync",
      "mkdir -p ~/.local/share/FreeCAD/Mod",
      "ln -s \"$(pwd)/walter_bridge\" ~/.local/share/FreeCAD/Mod/WalterBridge",
    ].join("\n"),
  };

  function renderQuickStart() {
    installCmdEl.textContent = installMap[state.install];

    const mcpBin = "/path/to/walter-cad-assistant/.venv/bin/walter-mcp";
    const envArg = `WALTER_BRIDGE_PORT=${port}`;

    if (state.client === "codex") {
      mcpTitleEl.textContent = "2. Register W.A.L.T.E.R. MCP server (Codex)";
      mcpCmdEl.textContent = [
        `codex mcp add --env ${envArg} walter -- ${mcpBin}`,
        "",
        "# Or click 'Set Up AI Connection' inside FreeCAD -> W.A.L.T.E.R. -> AI Connection Settings...",
      ].join("\n");
    } else if (state.client === "gemini") {
      mcpTitleEl.textContent = "2. Register W.A.L.T.E.R. MCP server (Gemini CLI)";
      mcpCmdEl.textContent = [
        `gemini mcp add --env ${envArg} walter ${mcpBin}`,
        "",
        "# Or click 'Set Up AI Connection' inside FreeCAD -> W.A.L.T.E.R. -> AI Connection Settings...",
      ].join("\n");
    } else {
      mcpTitleEl.textContent = "2. Register W.A.L.T.E.R. MCP server (Claude Code)";
      mcpCmdEl.textContent = [
        `claude mcp add --env ${envArg} walter ${mcpBin}`,
        "",
        "# Or click 'Set Up AI Connection' inside FreeCAD -> W.A.L.T.E.R. -> AI Connection Settings...",
      ].join("\n");
    }

    const snippet = {
      mcpServers: {
        walter: {
          command: mcpBin,
          env: {
            WALTER_BRIDGE_PORT: String(port),
          },
        },
      },
    };
    jsonSnippetEl.textContent = JSON.stringify(snippet, null, 2);
  }

  clientGroup.querySelectorAll("[data-client]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.client = btn.dataset.client;
      clientGroup.querySelectorAll("[data-client]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderQuickStart();
    });
  });

  installGroup.querySelectorAll("[data-install]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.install = btn.dataset.install;
      installGroup.querySelectorAll("[data-install]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderQuickStart();
    });
  });

  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const target = document.getElementById(btn.dataset.copyTarget);
      if (!target) {
        return;
      }
      const text = target.textContent;
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = "Copied";
      } catch {
        btn.textContent = "Copy failed";
      }
      setTimeout(() => {
        btn.textContent = "Copy";
      }, 1400);
    });
  });

  renderQuickStart();
}

function initAdrTable() {
  const filterGroup = document.getElementById("adr-filters");
  const tbody = document.getElementById("adr-table-body");
  let activeFilter = "foundational";

  function renderRows() {
    const foundationalIds = new Set([
      "ADR-0001",
      "ADR-0002",
      "ADR-0003",
      "ADR-0004",
      "ADR-0005",
      "ADR-0006",
    ]);

    const rows = SITE_DATA.adrs.filter((adr) => {
      if (activeFilter === "foundational") {
        return foundationalIds.has(adr.id);
      }
      if (activeFilter === "proposed") {
        return adr.status.toLowerCase() === "proposed";
      }
      return true;
    });

    tbody.replaceChildren();
    rows.forEach((adr) => {
      const tr = document.createElement("tr");

      const idCell = document.createElement("td");
      idCell.className = "mono";
      if (adr.href) {
        const link = document.createElement("a");
        link.href = adr.href;
        link.textContent = adr.id;
        idCell.appendChild(link);
      } else {
        idCell.textContent = adr.id;
      }

      const titleCell = document.createElement("td");
      titleCell.textContent = adr.title;

      const statusCell = document.createElement("td");
      statusCell.className = "mono";
      const pill = document.createElement("span");
      pill.className = `status-pill ${adr.status.toLowerCase()}`;
      pill.textContent = adr.status;
      statusCell.appendChild(pill);

      const dateCell = document.createElement("td");
      dateCell.className = "mono";
      dateCell.textContent = adr.date;

      const modCell = document.createElement("td");
      modCell.className = "mono";
      modCell.textContent = adr.affected_modules.join(", ");

      tr.append(idCell, titleCell, statusCell, dateCell, modCell);
      tbody.appendChild(tr);
    });
  }

  filterGroup.querySelectorAll("[data-adr-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeFilter = btn.dataset.adrFilter;
      filterGroup.querySelectorAll("[data-adr-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderRows();
    });
  });

  renderRows();
}

bindCounts();
initTheme();
initTriangleSimulator();
initToolExplorer();
initQuickStart();
initAdrTable();

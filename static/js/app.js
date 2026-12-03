
(() => {
  "use strict";

  const API_BASE = "/api";
  const REQUEST_TIMEOUT_MS = 15000;
  const TOAST_TIMEOUT_MS = 5000;
  const MAX_QUANTITY = 1000000;

  const META_TICK_MS = 30000;

  const money = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  const dateTime = new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });

  const dateOnly = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });

  const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

  /** @type {{id:number,name:string,rate:number,description:string|null}[]} */
  let catalogue = [];
  /** @type {object[]} */
  let requests = [];
  let activeFilter = "all";
  let searchTerm = "";
  let sortKey = "request_date";
  let sortDir = "desc";
  let shownCount = 0;
  let lastLoadedAt = 0;
  let activePanel = "employee";
  let decisionContext = null;

  /** The signed-in account, or null when the sign-in form is showing. */
  let user = null;
  /** Session CSRF token, replayed in a header on every mutating call. */
  let csrfToken = null;
  let passwordMinLength = 10;
  /** The catalogue as the management view sees it, retired items included. */
  let managedItems = [];
  /** The item being edited, or null when the dialog is adding a new one. */
  let editingItem = null;

  // Element lookup

  const $ = (id) => document.getElementById(id);

  const el = {
    authGate: $("authGate"),
    appShell: $("appShell"),
    loginForm: $("loginForm"),
    loginUsername: $("loginUsername"),
    loginUsernameError: $("loginUsernameError"),
    loginPassword: $("loginPassword"),
    loginPasswordError: $("loginPasswordError"),
    loginError: $("loginError"),
    loginSubmit: $("loginSubmit"),

    account: $("account"),
    accountBtn: $("accountBtn"),
    accountMenu: $("accountMenu"),
    accountInitials: $("accountInitials"),
    accountName: $("accountName"),
    accountRole: $("accountRole"),
    menuPassword: $("menuPassword"),
    menuSignOut: $("menuSignOut"),

    passwordModal: $("passwordModal"),
    passwordForm: $("passwordForm"),
    currentPassword: $("currentPassword"),
    newPassword: $("newPassword"),
    passwordHint: $("passwordHint"),
    passwordError: $("passwordError"),
    passwordConfirm: $("passwordConfirm"),

    formIdentity: $("formIdentity"),
    formInitials: $("formInitials"),
    decisionIdentity: $("decisionIdentity"),
    decisionInitials: $("decisionInitials"),

    tabEmployee: $("tabEmployee"),
    tabManager: $("tabManager"),
    tabCatalogue: $("tabCatalogue"),
    tabEmployeeLabel: $("tabEmployeeLabel"),
    tabManagerLabel: $("tabManagerLabel"),
    panelCatalogue: $("panelCatalogue"),

    addItem: $("addItem"),
    refreshItems: $("refreshItems"),
    catalogueMeta: $("catalogueMeta"),
    catalogueEmpty: $("catalogueEmpty"),
    catalogueTableWrap: $("catalogueTableWrap"),
    catalogueBody: $("catalogueBody"),

    itemModal: $("itemModal"),
    itemForm: $("itemForm"),
    itemTitle: $("itemTitle"),
    itemName: $("itemName"),
    itemRate: $("itemRate"),
    itemDescription: $("itemDescription"),
    itemError: $("itemError"),
    itemConfirm: $("itemConfirm"),
    itemConfirmLabel: $("itemConfirmLabel"),
    panelEmployee: $("panelEmployee"),
    panelManager: $("panelManager"),

    form: $("requestForm"),
    remarks: $("remarks"),
    remarksCount: $("remarksCount"),
    lines: $("lines"),
    linesError: $("linesError"),
    lineTemplate: $("lineTemplate"),
    addLine: $("addLine"),
    retryCatalogue: $("retryCatalogue"),
    submitRequest: $("submitRequest"),
    resetRequest: $("resetRequest"),

    summaryLines: $("summaryLines"),
    summaryUnits: $("summaryUnits"),
    summaryTotal: $("summaryTotal"),

    statTotal: $("statTotal"),
    statPending: $("statPending"),
    statApproved: $("statApproved"),
    statRejected: $("statRejected"),

    filters: $("filters"),
    searchRequests: $("searchRequests"),
    clearSearch: $("clearSearch"),
    sortRequests: $("sortRequests"),
    exportCsv: $("exportCsv"),
    refreshRequests: $("refreshRequests"),
    requestsMeta: $("requestsMeta"),
    sortHead: document.querySelector("#requestsTableWrap thead"),
    requestsLoading: $("requestsLoading"),
    requestsEmpty: $("requestsEmpty"),
    requestsEmptyTitle: $("requestsEmptyTitle"),
    requestsEmptyText: $("requestsEmptyText"),
    requestsTableWrap: $("requestsTableWrap"),
    requestsBody: $("requestsBody"),

    detailModal: $("detailModal"),
    detailSubtitle: $("detailSubtitle"),
    detailBody: $("detailBody"),

    decisionModal: $("decisionModal"),
    decisionForm: $("decisionForm"),
    decisionTitle: $("decisionTitle"),
    decisionSummary: $("decisionSummary"),
    decisionConfirm: $("decisionConfirm"),
    decisionConfirmLabel: $("decisionConfirmLabel"),
    decisionRemarks: $("decisionRemarks"),

    toasts: $("toasts"),
    connectionDot: $("connectionDot"),
    connectionLabel: $("connectionLabel"),
  };

  // Small DOM helpers

  const SVG_NS = "http://www.w3.org/2000/svg";
  const XLINK_NS = "http://www.w3.org/1999/xlink";

  /** Build an <svg><use href="#id"></svg> referencing the inline sprite. */
  function icon(id) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(SVG_NS, "use");
    use.setAttribute("href", `#${id}`);
    use.setAttributeNS(XLINK_NS, "xlink:href", `#${id}`);
    svg.appendChild(use);
    return svg;
  }

  /** Create an element with a class and *text* content — never raw HTML. */
  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
  }

  function formatMoney(value) {
    const number = Number(value);
    return money.format(Number.isFinite(number) ? number : 0);
  }

  function formatDateTime(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? "—" : dateTime.format(date);
  }

  function formatDate(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? "—" : dateOnly.format(date);
  }

  function initials(name) {
    const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return "?";
    if (parts.length === 1) return parts[0].slice(0, 2);
    return parts[0][0] + parts[parts.length - 1][0];
  }

  function setFieldError(input, errorEl, message) {
    const invalidClass = input.tagName === "SELECT" ? "select--invalid" : "input--invalid";
    if (message) {
      input.classList.add(invalidClass);
      input.setAttribute("aria-invalid", "true");
      if (errorEl) {
        errorEl.textContent = message;
        errorEl.hidden = false;
      }
    } else {
      input.classList.remove(invalidClass);
      input.removeAttribute("aria-invalid");
      if (errorEl) {
        errorEl.textContent = "";
        errorEl.hidden = true;
      }
    }
  }

  function setBusy(button, busy) {
    button.classList.toggle("is-loading", busy);
    button.disabled = busy;
    if (busy) {
      button.setAttribute("aria-busy", "true");
    } else {
      button.removeAttribute("aria-busy");
    }
  }

  // Toasts

  const TOAST_ICONS = { success: "icon-check", error: "icon-x", info: "icon-info" };

  function toast(message, type = "success") {
    const item = node("div", `toast toast--${type}`);

    const iconWrap = node("span", "toast__icon");
    iconWrap.appendChild(icon(TOAST_ICONS[type] || TOAST_ICONS.info));
    item.appendChild(iconWrap);

    item.appendChild(node("span", "toast__msg", message));

    const close = node("button", "toast__close");
    close.type = "button";
    close.setAttribute("aria-label", "Dismiss notification");
    close.appendChild(icon("icon-x"));
    item.appendChild(close);

    // Each toast owns its timer, so dismissing one never cancels another's.
    let timer = window.setTimeout(dismiss, TOAST_TIMEOUT_MS);

    function dismiss() {
      window.clearTimeout(timer);
      if (!item.isConnected) return;
      item.classList.add("is-leaving");
      item.addEventListener("animationend", () => item.remove(), { once: true });
      // Fallback in case the animation is suppressed (reduced motion).
      window.setTimeout(() => item.remove(), 400);
    }

    close.addEventListener("click", dismiss);
    el.toasts.appendChild(item);
  }

  function setConnection(online) {
    el.connectionDot.classList.toggle("dot--offline", !online);
    el.connectionLabel.textContent = online ? "Connected" : "Server unreachable";
  }

  // API layer

  class ApiError extends Error {
    constructor(message, status) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
  }

  const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

  async function api(path, { method = "GET", body } = {}) {
    const options = { method, headers: { Accept: "application/json" } };

    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }

    // The server rejects any state-changing call without this.
    if (UNSAFE_METHODS.has(method) && csrfToken) {
      options.headers["X-CSRF-Token"] = csrfToken;
    }

    options.credentials = "same-origin";

    // Guard against a request that never settles.
    if (typeof AbortSignal !== "undefined" && AbortSignal.timeout) {
      options.signal = AbortSignal.timeout(REQUEST_TIMEOUT_MS);
    }

    let response;
    try {
      response = await fetch(API_BASE + path, options);
    } catch (error) {
      setConnection(false);
      throw new ApiError(
        error && error.name === "TimeoutError"
          ? "The server took too long to respond."
          : "Could not reach the server. Is it still running?",
        0
      );
    }

    setConnection(true);

    let payload = null;
    try {
      payload = await response.json();
    } catch {
      // A non-JSON body (a proxy error page, say) is handled below.
    }

    if (!response.ok || !payload || payload.success !== true) {
      const message =
        (payload && payload.error) || `Request failed with status ${response.status}`;

      if (response.status === 401 || response.status === 419) {
        handleSessionLoss(message);
      }

      throw new ApiError(message, response.status);
    }

    return payload;
  }

  // Tabs

  const PANELS = [
    { name: "employee", tab: () => el.tabEmployee, panel: () => el.panelEmployee },
    { name: "manager", tab: () => el.tabManager, panel: () => el.panelManager },
    { name: "catalogue", tab: () => el.tabCatalogue, panel: () => el.panelCatalogue },
  ];

  /** The tabs actually on offer — the catalogue one is approver-only. */
  function visiblePanels() {
    return PANELS.filter((entry) => !entry.tab().hidden);
  }

  function showPanel(which, { focusTab = false } = {}) {
    const target = visiblePanels().some((entry) => entry.name === which)
      ? which
      : "employee";
    activePanel = target;

    PANELS.forEach((entry) => {
      const selected = entry.name === target;
      entry.tab().setAttribute("aria-selected", String(selected));
      entry.tab().tabIndex = selected ? 0 : -1;
      entry.panel().hidden = !selected;
      if (selected && focusTab) entry.tab().focus();
    });

    if (target === "manager") loadRequests();
    if (target === "catalogue") loadManagedItems();
  }

  function applyRole() {
    const approver = Boolean(user && user.is_approver);

    el.tabManagerLabel.textContent = approver ? "Approvals" : "My requests";
    // Only an approver may manage the catalogue, so only they are shown it.
    el.tabCatalogue.hidden = !approver;
    if (!approver && activePanel === "catalogue") showPanel("employee");
    el.accountName.textContent = user ? user.display_name : "";
    el.accountRole.textContent = approver ? "Approver" : "Employee";
    el.accountInitials.textContent = user ? initials(user.display_name) : "";

    el.formIdentity.textContent = user ? user.display_name : "";
    el.formInitials.textContent = user ? initials(user.display_name) : "";
    el.decisionIdentity.textContent = user ? user.display_name : "";
    el.decisionInitials.textContent = user ? initials(user.display_name) : "";
  }

  /** Arrow keys, Home and End move between tabs, as ARIA expects. */
  function onTabKeydown(event) {
    const entries = visiblePanels();
    const index = entries.findIndex((entry) => entry.name === activePanel);
    let next = null;

    if (event.key === "ArrowLeft") {
      next = entries[(index - 1 + entries.length) % entries.length];
    } else if (event.key === "ArrowRight") {
      next = entries[(index + 1) % entries.length];
    } else if (event.key === "Home") {
      next = entries[0];
    } else if (event.key === "End") {
      next = entries[entries.length - 1];
    }

    if (!next) return;
    event.preventDefault();
    showPanel(next.name, { focusTab: true });
  }

  // Line items

  function fillSelect(select) {
    const previous = select.value;
    select.textContent = "";

    const placeholder = node("option", null, "Select an item");
    placeholder.value = "";
    select.appendChild(placeholder);

    catalogue.forEach((item) => {
      const option = node("option", null, `${item.name} — ${formatMoney(item.rate)}`);
      option.value = String(item.id);
      select.appendChild(option);
    });

    // Restore the choice if that item still exists in the catalogue.
    if (previous && catalogue.some((item) => String(item.id) === previous)) {
      select.value = previous;
    }
  }

  /** Stop the same catalogue item being picked on two rows at once. */
  function syncDuplicateOptions() {
    const selects = Array.from(el.lines.querySelectorAll(".line__select"));
    const taken = new Set(selects.map((select) => select.value).filter(Boolean));

    selects.forEach((select) => {
      Array.from(select.options).forEach((option) => {
        option.disabled = Boolean(option.value) && option.value !== select.value && taken.has(option.value);
      });
    });
  }

  function addLine() {
    const fragment = el.lineTemplate.content.cloneNode(true);
    const row = fragment.querySelector(".line");
    fillSelect(row.querySelector(".line__select"));
    el.lines.appendChild(fragment);
    syncDuplicateOptions();
    refreshLines();
    return row;
  }

  function rowValues(row) {
    const select = row.querySelector(".line__select");
    const qtyInput = row.querySelector(".line__qty");
    const item = catalogue.find((candidate) => String(candidate.id) === select.value);
    const quantity = Number.parseInt(qtyInput.value, 10);
    const validQuantity = Number.isInteger(quantity) && quantity > 0 ? quantity : 0;

    return {
      select,
      qtyInput,
      item,
      quantity: validQuantity,
      amount: item ? item.rate * validQuantity : 0,
    };
  }

  /** Recompute every row's amount, the summary, and the remove-button state. */
  function refreshLines() {
    const rows = Array.from(el.lines.querySelectorAll(".line"));
    let totalUnits = 0;
    let total = 0;
    let filled = 0;

    rows.forEach((row) => {
      const { item, quantity, amount } = rowValues(row);
      const amountEl = row.querySelector(".line__amount");

      if (item && quantity > 0) {
        amountEl.textContent = formatMoney(amount);
        amountEl.classList.remove("line__amount--empty");
        totalUnits += quantity;
        total += amount;
        filled += 1;
      } else {
        amountEl.textContent = "—";
        amountEl.classList.add("line__amount--empty");
      }
    });

    rows.forEach((row) => {
      row.querySelector(".line__remove").disabled = rows.length === 1;
    });

    el.summaryLines.textContent = String(filled);
    el.summaryUnits.textContent = String(totalUnits);
    el.summaryTotal.textContent = formatMoney(total);
  }

  function collectLines() {
    const rows = Array.from(el.lines.querySelectorAll(".line"));
    const items = [];
    let firstProblem = null;

    rows.forEach((row) => {
      const { select, qtyInput, item, quantity } = rowValues(row);

      setFieldError(select, null, null);
      setFieldError(qtyInput, null, null);

      const chosen = Boolean(select.value);
      const hasQuantity = qtyInput.value.trim() !== "";

      // A row left completely untouched is simply ignored.
      if (!chosen && !hasQuantity) return;

      if (!chosen) {
        setFieldError(select, null, "required");
        firstProblem = firstProblem || "Choose an item on every row, or clear the row.";
        return;
      }

      if (!Number.isInteger(quantity) || quantity <= 0) {
        setFieldError(qtyInput, null, "required");
        firstProblem = firstProblem || "Quantity must be a whole number greater than 0.";
        return;
      }

      if (quantity > MAX_QUANTITY) {
        setFieldError(qtyInput, null, "too large");
        firstProblem =
          firstProblem || `Quantity must not exceed ${MAX_QUANTITY.toLocaleString()}.`;
        return;
      }

      items.push({ item_id: item.id, quantity });
    });

    return { items, error: firstProblem };
  }

  function resetLines() {
    el.lines.textContent = "";
    addLine();
  }

  // Create a request

  async function submitForm(event) {
    event.preventDefault();

    el.linesError.hidden = true;

    let invalid = false;
    const { items, error } = collectLines();

    if (error || items.length === 0) {
      el.linesError.textContent = error || "Add at least one item to the request.";
      el.linesError.hidden = false;
      invalid = true;
    }

    if (invalid) {
      const firstInvalid = el.form.querySelector(".input--invalid, .select--invalid");
      if (firstInvalid) firstInvalid.focus();
      toast("Please correct the highlighted fields.", "error");
      return;
    }

    setBusy(el.submitRequest, true);
    try {
      const result = await api("/requests", {
        method: "POST",
        body: { remarks: el.remarks.value.trim(), items },
      });

      const created = result.data;
      toast(
        `Request #${created.id} submitted — ${formatMoney(created.total_amount)}`,
        "success"
      );

      el.form.reset();
      resetLines();
      updateRemarksCount();
      requests = [];
      el.remarks.focus();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(el.submitRequest, false);
    }
  }

  // Approvals list

  // Filtering, searching and sorting

  const SORT_VALUES = {
    id: (request) => request.id || 0,
    employee_name: (request) => String(request.employee_name || ""),
    request_date: (request) => {
      const time = new Date(request.request_date || 0).getTime();
      return Number.isNaN(time) ? 0 : time;
    },
    item_count: (request) =>
      request.item_count != null ? request.item_count : (request.items || []).length,
    total_amount: (request) => Number(request.total_amount) || 0,
    status: (request) => String(request.status || ""),
  };

  const SORT_FIRST_DIR = {
    id: "desc",
    employee_name: "asc",
    request_date: "desc",
    item_count: "desc",
    total_amount: "desc",
    status: "asc",
  };

  function compareBy(key, dir) {
    const read = SORT_VALUES[key] || SORT_VALUES.request_date;
    const sign = dir === "asc" ? 1 : -1;

    return (a, b) => {
      const left = read(a);
      const right = read(b);
      let order;

      if (typeof left === "string" || typeof right === "string") {
        order = String(left).localeCompare(String(right), undefined, {
          sensitivity: "base",
          numeric: true,
        });
      } else {
        order = left < right ? -1 : left > right ? 1 : 0;
      }

      return order !== 0 ? order * sign : (b.id || 0) - (a.id || 0);
    };
  }

  /** Everything a search is allowed to match against, as one lowercase blob. */
  function haystack(request) {
    const parts = [
      `#${request.id}`,
      request.employee_name,
      request.remarks,
      request.status,
      request.approved_by,
      request.decision_remarks,
    ];
    (request.items || []).forEach((item) => parts.push(item.item_name));
    return parts.filter(Boolean).join(" ").toLowerCase();
  }

  function matchesSearch(request) {
    if (!searchTerm) return true;
    const text = haystack(request);
    // Every word has to appear, so "priya laptop" narrows rather than widens.
    return searchTerm.split(/\s+/).every((word) => text.includes(word));
  }

  /** The rows on screen: status filter, then search, then sort. */
  function visibleRequests() {
    return requests
      .filter(
        (request) =>
          (activeFilter === "all" || request.status === activeFilter) &&
          matchesSearch(request)
      )
      .sort(compareBy(sortKey, sortDir));
  }

  function syncSortControls() {
    if (el.sortHead) {
      el.sortHead.querySelectorAll("th[data-sort]").forEach((th) => {
        const active = th.dataset.sort === sortKey;
        th.setAttribute(
          "aria-sort",
          active ? (sortDir === "asc" ? "ascending" : "descending") : "none"
        );
      });
    }

    const value = `${sortKey}:${sortDir}`;
    if (el.sortRequests.value !== value) el.sortRequests.value = value;
  }

  function applySort(key, dir) {
    if (!SORT_VALUES[key]) return;
    sortKey = key;
    sortDir = dir === "asc" ? "asc" : "desc";
    syncSortControls();
    renderRequests();
  }

  function toggleSort(key) {
    if (!SORT_VALUES[key]) return;
    const next =
      key === sortKey
        ? sortDir === "asc"
          ? "desc"
          : "asc"
        : SORT_FIRST_DIR[key] || "desc";
    applySort(key, next);
  }

  function resetSearch() {
    el.searchRequests.value = "";
    searchTerm = "";
    el.clearSearch.hidden = true;
    renderRequests();
  }

  function statusClass(status) {
    return `status status--${String(status || "").toLowerCase()}`;
  }

  function buildRow(request) {
    const row = document.createElement("tr");

    const ref = node("td", "col-id num", `#${request.id}`);
    ref.dataset.label = "Ref";
    row.appendChild(ref);

    const who = node("td");
    who.dataset.label = "Employee";
    const wrap = node("div", "who");
    wrap.appendChild(node("span", "avatar", initials(request.employee_name)));
    const stack = node("div", "cell-stack");
    // textContent, so a name like "<img onerror=...>" is shown, not executed.
    stack.appendChild(node("span", "cell-stack__main", request.employee_name));
    if (request.remarks) {
      stack.appendChild(node("span", "cell-stack__sub", request.remarks));
    }
    wrap.appendChild(stack);
    who.appendChild(wrap);
    row.appendChild(who);

    const raised = node("td");
    raised.dataset.label = "Raised";
    const raisedStack = node("div", "cell-stack");
    raisedStack.appendChild(node("span", "cell-stack__main", formatDate(request.request_date)));
    raisedStack.appendChild(
      node("span", "cell-stack__sub", formatDateTime(request.request_date))
    );
    raised.appendChild(raisedStack);
    row.appendChild(raised);

    const count = request.item_count != null
      ? request.item_count
      : (request.items || []).length;
    const items = node("td", "num", `${count} ${count === 1 ? "item" : "items"}`);
    items.dataset.label = "Items";
    row.appendChild(items);

    const amount = node("td", "col-amount money", formatMoney(request.total_amount));
    amount.dataset.label = "Amount";
    row.appendChild(amount);

    const status = node("td");
    status.dataset.label = "Status";
    status.appendChild(node("span", statusClass(request.status), request.status));
    row.appendChild(status);

    const actions = node("td", "col-actions");
    const group = node("div", "row-actions");

    const view = node("button", "btn btn--subtle btn--sm");
    view.type = "button";
    view.dataset.action = "view";
    view.dataset.id = String(request.id);
    view.appendChild(icon("icon-eye"));
    view.appendChild(node("span", null, "View"));
    group.appendChild(view);

    const canDecide =
      user &&
      user.is_approver &&
      request.status === "Pending" &&
      request.employee_id !== user.id;

    if (canDecide) {
      const approve = node("button", "btn btn--success btn--sm");
      approve.type = "button";
      approve.dataset.action = "approve";
      approve.dataset.id = String(request.id);
      approve.appendChild(icon("icon-check"));
      approve.appendChild(node("span", null, "Approve"));
      group.appendChild(approve);

      const reject = node("button", "btn btn--danger btn--sm");
      reject.type = "button";
      reject.dataset.action = "reject";
      reject.dataset.id = String(request.id);
      reject.appendChild(icon("icon-x"));
      reject.appendChild(node("span", null, "Reject"));
      group.appendChild(reject);
    }

    actions.appendChild(group);
    row.appendChild(actions);

    return row;
  }

  function updateStats() {
    const counts = { all: requests.length, Pending: 0, Approved: 0, Rejected: 0 };
    requests.forEach((request) => {
      if (counts[request.status] !== undefined) counts[request.status] += 1;
    });

    el.statTotal.textContent = String(counts.all);
    el.statPending.textContent = String(counts.Pending);
    el.statApproved.textContent = String(counts.Approved);
    el.statRejected.textContent = String(counts.Rejected);

    el.filters.querySelectorAll("[data-count]").forEach((badge) => {
      badge.textContent = String(counts[badge.dataset.count] ?? 0);
    });
  }

  /** How long ago the queue was last loaded, in words. */
  function sinceLoad() {
    const seconds = Math.round((Date.now() - lastLoadedAt) / 1000);
    if (seconds < 45) return "just now";
    if (seconds < 3600) return relative.format(-Math.round(seconds / 60), "minute");
    return relative.format(-Math.round(seconds / 3600), "hour");
  }

  /** "Showing 3 of 12 requests · updated 2 minutes ago" */
  function updateMeta() {
    if (!lastLoadedAt) {
      el.requestsMeta.textContent = "";
      return;
    }

    const total = requests.length;
    const parts = [
      shownCount === total
        ? `${total} ${total === 1 ? "request" : "requests"}`
        : `Showing ${shownCount} of ${total} requests`,
    ];
    parts.push(`updated ${sinceLoad()}`);

    el.requestsMeta.textContent = parts.join(" · ");
  }

  function renderRequests() {
    const visible = visibleRequests();

    shownCount = visible.length;
    updateStats();
    updateMeta();
    el.exportCsv.disabled = visible.length === 0;
    el.requestsBody.textContent = "";

    if (visible.length === 0) {
      el.requestsTableWrap.hidden = true;
      el.requestsEmpty.hidden = false;

      if (requests.length === 0) {
        const approver = Boolean(user && user.is_approver);
        el.requestsEmptyTitle.textContent = approver
          ? "No requests yet"
          : "You have not raised anything yet";
        el.requestsEmptyText.textContent = approver
          ? "Once someone submits a purchase request it will appear here for review."
          : "Requests you submit show up here with their status and any decision note.";
      } else if (searchTerm) {
        el.requestsEmptyTitle.textContent = "Nothing matches that search";
        el.requestsEmptyText.textContent =
          "Try fewer words, or clear the search to see every request.";
      } else {
        el.requestsEmptyTitle.textContent = `No ${activeFilter.toLowerCase()} requests`;
        el.requestsEmptyText.textContent =
          "Nothing matches this filter. Choose another status to see more.";
      }
      return;
    }

    el.requestsEmpty.hidden = true;
    el.requestsTableWrap.hidden = false;

    const fragment = document.createDocumentFragment();
    visible.forEach((request) => fragment.appendChild(buildRow(request)));
    el.requestsBody.appendChild(fragment);
  }

  let loadingRequests = false;

  async function loadRequests() {
    if (loadingRequests) return;
    loadingRequests = true;

    const firstLoad = requests.length === 0;
    if (firstLoad) {
      el.requestsLoading.hidden = false;
      el.requestsTableWrap.hidden = true;
      el.requestsEmpty.hidden = true;
    }
    setBusy(el.refreshRequests, true);

    try {
      const result = await api("/requests");
      requests = Array.isArray(result.data) ? result.data : [];
      lastLoadedAt = Date.now();
      renderRequests();
    } catch (error) {
      toast(error.message, "error");
      if (firstLoad) {
        el.requestsEmptyTitle.textContent = "Could not load requests";
        el.requestsEmptyText.textContent = `${error.message} Use Refresh to try again.`;
        el.requestsEmpty.hidden = false;
        el.requestsTableWrap.hidden = true;
      }
    } finally {
      el.requestsLoading.hidden = true;
      setBusy(el.refreshRequests, false);
      loadingRequests = false;
    }
  }

  // CSV export

  const CSV_COLUMNS = [
    ["Ref", (request) => request.id],
    ["Employee", (request) => request.employee_name],
    ["Raised (UTC)", (request) => request.request_date],
    ["Status", (request) => request.status],
    ["Items", (request) => SORT_VALUES.item_count(request)],
    ["Amount", (request) => SORT_VALUES.total_amount(request)],
    ["Decided by", (request) => request.approved_by],
    ["Decided (UTC)", (request) => request.approved_date],
    ["Employee remarks", (request) => request.remarks],
    ["Decision note", (request) => request.decision_remarks],
    [
      "Line items",
      (request) =>
        (request.items || [])
          .map((item) => `${item.quantity} x ${item.item_name} @ ${item.rate}`)
          .join("; "),
    ],
  ];

  function csvCell(value) {
    let text = value === null || value === undefined ? "" : String(value);
    if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
    return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }

  /** Export exactly what is on screen — same filter, search and order. */
  function exportCsv() {
    const rows = visibleRequests();
    if (rows.length === 0) return;

    const lines = [CSV_COLUMNS.map(([label]) => csvCell(label)).join(",")];
    rows.forEach((request) => {
      lines.push(CSV_COLUMNS.map(([, read]) => csvCell(read(request))).join(","));
    });

    const blob = new Blob([`\ufeff${lines.join("\r\n")}\r\n`], {
      type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);

    const link = document.createElement("a");
    link.href = url;
    link.download = `purchase-requests-${new Date().toISOString().slice(0, 10)}.csv`;
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);

    toast(
      `Exported ${rows.length} ${rows.length === 1 ? "request" : "requests"} to CSV.`,
      "info"
    );
  }

  // Request detail

  function detailEntry(label, value) {
    const wrap = node("div", "detail");
    wrap.appendChild(node("div", "detail__label", label));
    wrap.appendChild(node("div", "detail__value", value));
    return wrap;
  }

  function renderDetail(request) {
    el.detailSubtitle.textContent = `Reference #${request.id}`;
    el.detailBody.textContent = "";

    const hero = node("div", "detail-hero");
    const heroLeft = node("div");
    heroLeft.appendChild(node("div", "detail-hero__label", "Total amount"));
    heroLeft.appendChild(
      node("div", "detail-hero__amount money", formatMoney(request.total_amount))
    );
    hero.appendChild(heroLeft);
    hero.appendChild(node("span", statusClass(request.status), request.status));
    el.detailBody.appendChild(hero);

    const grid = node("div", "detail-grid");
    grid.appendChild(detailEntry("Employee", request.employee_name));
    grid.appendChild(detailEntry("Raised", formatDateTime(request.request_date)));

    if (request.approved_by) {
      grid.appendChild(
        detailEntry(
          request.status === "Approved" ? "Approved by" : "Rejected by",
          request.approved_by
        )
      );
      grid.appendChild(detailEntry("Decided", formatDateTime(request.approved_date)));
    }

    if (request.remarks) {
      const remarks = detailEntry("Employee remarks", request.remarks);
      remarks.classList.add("detail--wide");
      grid.appendChild(remarks);
    }

    if (request.decision_remarks) {
      const note = detailEntry("Decision note", request.decision_remarks);
      note.classList.add("detail--wide");
      grid.appendChild(note);
    }

    el.detailBody.appendChild(grid);

    const items = request.items || [];
    el.detailBody.appendChild(
      node("div", "subhead", `${items.length} ${items.length === 1 ? "line item" : "line items"}`)
    );

    items.forEach((item) => {
      const line = node("div", "line-item");
      const left = node("div");
      left.appendChild(node("div", "line-item__name", item.item_name || "Unknown item"));
      left.appendChild(
        node(
          "div",
          "line-item__meta",
          `${item.quantity} × ${formatMoney(item.rate)}`
        )
      );
      line.appendChild(left);
      line.appendChild(node("div", "line-item__total money", formatMoney(item.total_price)));
      el.detailBody.appendChild(line);
    });
  }

  async function viewRequest(id, trigger) {
    setBusy(trigger, true);
    try {
      const result = await api(`/requests/${id}`);
      renderDetail(result.data);
      openModal(el.detailModal);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(trigger, false);
    }
  }

  // Approve / reject

  function openDecision(id, action) {
    const request = requests.find((candidate) => candidate.id === id);
    const approving = action === "approve";

    decisionContext = { id, action };

    el.decisionTitle.textContent = approving ? "Approve request" : "Reject request";
    el.decisionConfirmLabel.textContent = approving ? "Approve" : "Reject";
    el.decisionConfirm.classList.toggle("btn--primary", approving);
    el.decisionConfirm.classList.toggle("btn--danger", !approving);

    el.decisionSummary.textContent = request
      ? `Request #${request.id} from ${request.employee_name} · ${formatMoney(
          request.total_amount
        )}`
      : `Request #${id}`;

    el.decisionRemarks.placeholder = approving
      ? "Optional note stored on the request"
      : "Reason for rejection (optional)";

    el.decisionForm.reset();
    openModal(el.decisionModal);
    el.decisionRemarks.focus();
  }

  async function confirmDecision(event) {
    event.preventDefault();
    if (!decisionContext) return;

    const { id, action } = decisionContext;
    setBusy(el.decisionConfirm, true);

    try {
      // The decider is the session, so only the note travels.
      await api(`/requests/${id}/${action}`, {
        method: "POST",
        body: { remarks: el.decisionRemarks.value.trim() },
      });

      closeModal(el.decisionModal);
      toast(
        `Request #${id} ${action === "approve" ? "approved" : "rejected"}.`,
        "success"
      );
      await loadRequests();
    } catch (error) {
      if ([403, 404, 409].includes(error.status)) {
        closeModal(el.decisionModal);
        toast(error.message, "error");
        await loadRequests();
      } else {
        toast(error.message, "error");
      }
    } finally {
      setBusy(el.decisionConfirm, false);
    }
  }

  // Modal plumbing — focus handling, Escape, backdrop

  const FOCUSABLE =
    'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

  let openDialog = null;
  let lastFocused = null;

  function onModalKeydown(event) {
    if (!openDialog) return;

    if (event.key === "Escape") {
      event.preventDefault();
      closeModal(openDialog);
      return;
    }

    if (event.key !== "Tab") return;

    // Keep focus inside the dialog.
    const focusable = Array.from(openDialog.querySelectorAll(FOCUSABLE)).filter(
      (candidate) => candidate.offsetParent !== null
    );
    if (!focusable.length) return;

    const first = focusable[0];
    const last = focusable[focusable.length - 1];

    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function openModal(modal) {
    if (openDialog) closeModal(openDialog);

    lastFocused = document.activeElement;
    modal.hidden = false;
    openDialog = modal;
    document.body.classList.add("is-modal-open");

    // Added on open and removed on close, so no listener outlives the dialog.
    document.addEventListener("keydown", onModalKeydown);

    const target = modal.querySelector("input, textarea, select") ||
      modal.querySelector(FOCUSABLE);
    if (target) target.focus();
  }

  function closeModal(modal) {
    modal.hidden = true;
    if (openDialog === modal) {
      document.removeEventListener("keydown", onModalKeydown);
      document.body.classList.remove("is-modal-open");
      openDialog = null;
      if (modal === el.decisionModal) decisionContext = null;
      if (lastFocused && lastFocused.isConnected) lastFocused.focus();
      lastFocused = null;
    }
  }

  // Catalogue management (approvers only)

  function buildItemRow(item) {
    const row = document.createElement("tr");
    if (!item.is_active) row.className = "is-retired";

    const name = node("td");
    name.dataset.label = "Item";
    const stack = node("div", "cell-stack");
    stack.appendChild(node("span", "cell-stack__main", item.name));
    if (item.description) {
      stack.appendChild(node("span", "cell-stack__sub", item.description));
    }
    name.appendChild(stack);
    row.appendChild(name);

    const rate = node("td", "col-amount money", formatMoney(item.rate));
    rate.dataset.label = "Rate";
    row.appendChild(rate);

    const status = node("td");
    status.dataset.label = "Status";
    status.appendChild(
      node(
        "span",
        `status status--${item.is_active ? "active" : "retired"}`,
        item.is_active ? "Active" : "Retired"
      )
    );
    row.appendChild(status);

    const actions = node("td", "col-actions");
    const group = node("div", "row-actions");

    const edit = node("button", "btn btn--subtle btn--sm");
    edit.type = "button";
    edit.dataset.action = "edit-item";
    edit.dataset.id = String(item.id);
    edit.appendChild(icon("icon-pen"));
    edit.appendChild(node("span", null, "Edit"));
    group.appendChild(edit);

    const toggle = node(
      "button",
      `btn btn--sm ${item.is_active ? "btn--danger" : "btn--success"}`
    );
    toggle.type = "button";
    toggle.dataset.action = "toggle-item";
    toggle.dataset.id = String(item.id);
    toggle.appendChild(icon(item.is_active ? "icon-x" : "icon-check"));
    toggle.appendChild(node("span", null, item.is_active ? "Retire" : "Restore"));
    group.appendChild(toggle);

    actions.appendChild(group);
    row.appendChild(actions);
    return row;
  }

  function renderManagedItems() {
    el.catalogueBody.textContent = "";

    const active = managedItems.filter((item) => item.is_active).length;
    el.catalogueMeta.textContent = managedItems.length
      ? `${managedItems.length} ${managedItems.length === 1 ? "item" : "items"} · ${active} active`
      : "";

    if (managedItems.length === 0) {
      el.catalogueTableWrap.hidden = true;
      el.catalogueEmpty.hidden = false;
      return;
    }

    el.catalogueEmpty.hidden = true;
    el.catalogueTableWrap.hidden = false;

    const fragment = document.createDocumentFragment();
    managedItems.forEach((item) => fragment.appendChild(buildItemRow(item)));
    el.catalogueBody.appendChild(fragment);
  }

  async function loadManagedItems() {
    setBusy(el.refreshItems, true);
    try {
      const result = await api("/items?include_retired=1");
      managedItems = Array.isArray(result.data) ? result.data : [];
      renderManagedItems();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(el.refreshItems, false);
    }
  }

  function openItemDialog(item) {
    editingItem = item || null;
    setFormError(el.itemError, null);
    el.itemForm.reset();

    el.itemTitle.textContent = item ? "Edit item" : "Add item";
    el.itemConfirmLabel.textContent = item ? "Save changes" : "Add item";

    if (item) {
      el.itemName.value = item.name;
      el.itemRate.value = String(item.rate);
      el.itemDescription.value = item.description || "";
    }

    openModal(el.itemModal);
  }

  async function submitItem(event) {
    event.preventDefault();

    const name = el.itemName.value.trim();
    const rate = Number(el.itemRate.value);
    setFormError(el.itemError, null);

    if (!name) {
      setFormError(el.itemError, "Enter a name for the item.");
      el.itemName.focus();
      return;
    }
    if (!Number.isFinite(rate) || rate < 0) {
      setFormError(el.itemError, "Enter a rate of zero or more.");
      el.itemRate.focus();
      return;
    }

    const body = {
      name,
      rate,
      description: el.itemDescription.value.trim(),
    };

    setBusy(el.itemConfirm, true);
    try {
      if (editingItem) {
        await api(`/items/${editingItem.id}`, { method: "PATCH", body });
      } else {
        await api("/items", { method: "POST", body });
      }

      closeModal(el.itemModal);
      toast(editingItem ? "Item updated." : "Item added.", "success");
      editingItem = null;
      await loadManagedItems();
      // The picker on the request form reads the same catalogue.
      await loadCatalogue();
    } catch (error) {
      setFormError(el.itemError, error.message);
    } finally {
      setBusy(el.itemConfirm, false);
    }
  }

  async function toggleItem(id, trigger) {
    const item = managedItems.find((candidate) => candidate.id === id);
    if (!item) return;

    setBusy(trigger, true);
    try {
      await api(`/items/${id}`, {
        method: "PATCH",
        body: { is_active: !item.is_active },
      });
      toast(item.is_active ? "Item retired." : "Item restored.", "success");
      await loadManagedItems();
      await loadCatalogue();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setBusy(trigger, false);
    }
  }

  // Session: sign in, sign out, change password

  function showSignIn() {
    el.authGate.hidden = false;
    el.appShell.hidden = true;
    el.account.hidden = true;
    closeAccountMenu();
    if (openDialog) closeModal(openDialog);
    el.loginUsername.focus();
  }

  function showApp() {
    el.authGate.hidden = true;
    el.appShell.hidden = false;
    el.account.hidden = false;
    applyRole();
  }

  /** Called when the server says the session is no longer valid. */
  function handleSessionLoss(message) {
    if (!user) return; // already on the sign-in form
    user = null;
    requests = [];
    catalogue = [];
    el.loginForm.reset();
    showSignIn();
    setFormError(el.loginError, message || "Your session has ended. Please sign in again.");
  }

  function setFormError(element, message) {
    if (message) {
      element.textContent = message;
      element.hidden = false;
    } else {
      element.textContent = "";
      element.hidden = true;
    }
  }

  /** Adopt a session payload: remember the user and the CSRF token. */
  function adoptSession(data) {
    user = data.user || null;
    if (data.csrf_token) csrfToken = data.csrf_token;
    if (data.password_min_length) passwordMinLength = data.password_min_length;
    el.passwordHint.textContent = `At least ${passwordMinLength} characters.`;
  }

  async function bootstrapSession() {
    try {
      const result = await api("/session");
      adoptSession(result.data);

      if (result.data.authenticated) {
        showApp();
        loadCatalogue();
      } else {
        showSignIn();
      }
    } catch (error) {
      showSignIn();
      setFormError(el.loginError, error.message);
    }
  }

  async function submitLogin(event) {
    event.preventDefault();

    const username = el.loginUsername.value.trim();
    const password = el.loginPassword.value;

    setFieldError(el.loginUsername, el.loginUsernameError, null);
    setFieldError(el.loginPassword, el.loginPasswordError, null);
    setFormError(el.loginError, null);

    if (!username) {
      setFieldError(el.loginUsername, el.loginUsernameError, "Enter your username.");
      el.loginUsername.focus();
      return;
    }
    if (!password) {
      setFieldError(el.loginPassword, el.loginPasswordError, "Enter your password.");
      el.loginPassword.focus();
      return;
    }

    setBusy(el.loginSubmit, true);
    try {
      const result = await api("/session", {
        method: "POST",
        body: { username, password },
      });

      adoptSession(result.data);
      el.loginForm.reset();
      showApp();
      toast(`Signed in as ${user.display_name}`, "success");

      await loadCatalogue();
      showPanel(user.is_approver ? "manager" : "employee");
    } catch (error) {
      el.loginPassword.value = "";
      setFormError(el.loginError, error.message);
      el.loginPassword.focus();
    } finally {
      setBusy(el.loginSubmit, false);
    }
  }

  async function signOut() {
    closeAccountMenu();
    setBusy(el.menuSignOut, true);
    try {
      await api("/session", { method: "DELETE" });
    } catch {
    } finally {
      setBusy(el.menuSignOut, false);
    }

    user = null;
    requests = [];
    catalogue = [];
    showSignIn();
    toast("Signed out.", "info");
    // A fresh CSRF token for the signed-out session, so the next sign-in works.
    bootstrapSession();
  }

  async function submitPasswordChange(event) {
    event.preventDefault();

    const current = el.currentPassword.value;
    const replacement = el.newPassword.value;
    setFormError(el.passwordError, null);

    if (!current || !replacement) {
      setFormError(el.passwordError, "Both fields are required.");
      return;
    }
    if (replacement.length < passwordMinLength) {
      setFormError(
        el.passwordError,
        `The new password must be at least ${passwordMinLength} characters.`
      );
      el.newPassword.focus();
      return;
    }
    if (replacement === current) {
      setFormError(el.passwordError, "The new password must be different.");
      el.newPassword.focus();
      return;
    }

    setBusy(el.passwordConfirm, true);
    try {
      const result = await api("/session/password", {
        method: "POST",
        body: { current_password: current, new_password: replacement },
      });

      adoptSession({ user, csrf_token: result.data && result.data.csrf_token });
      el.passwordForm.reset();
      closeModal(el.passwordModal);
      toast("Password updated.", "success");
    } catch (error) {
      setFormError(el.passwordError, error.message);
    } finally {
      setBusy(el.passwordConfirm, false);
    }
  }

  // Account menu

  function openAccountMenu() {
    el.accountMenu.hidden = false;
    el.accountBtn.setAttribute("aria-expanded", "true");
    document.addEventListener("click", onDocumentClickForMenu, true);
    document.addEventListener("keydown", onAccountMenuKeydown);
  }

  function closeAccountMenu() {
    if (el.accountMenu.hidden) return;
    el.accountMenu.hidden = true;
    el.accountBtn.setAttribute("aria-expanded", "false");
    document.removeEventListener("click", onDocumentClickForMenu, true);
    document.removeEventListener("keydown", onAccountMenuKeydown);
  }

  function onDocumentClickForMenu(event) {
    if (!el.account.contains(event.target)) closeAccountMenu();
  }

  function onAccountMenuKeydown(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      closeAccountMenu();
      el.accountBtn.focus();
      return;
    }

    if (event.key !== "Tab") return;

    const items = Array.from(el.accountMenu.querySelectorAll(".menu__item"));
    const last = items[items.length - 1];
    if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      items[0].focus();
    } else if (event.shiftKey && document.activeElement === items[0]) {
      event.preventDefault();
      last.focus();
    }
  }

  // Startup

  function updateRemarksCount() {
    el.remarksCount.textContent = `${el.remarks.value.length} / ${el.remarks.maxLength}`;
  }

  function setCatalogueAvailable(available, message, { retryable = false } = {}) {
    el.submitRequest.disabled = !available;
    el.addLine.disabled = !available;
    el.retryCatalogue.hidden = !retryable;

    if (available) {
      if (el.linesError.dataset.reason === "catalogue") {
        el.linesError.hidden = true;
        delete el.linesError.dataset.reason;
      }
      return;
    }

    el.linesError.textContent = message;
    el.linesError.hidden = false;
    el.linesError.dataset.reason = "catalogue";
  }

  async function loadCatalogue() {
    try {
      const result = await api("/items");
      catalogue = Array.isArray(result.data) ? result.data : [];

      el.lines.querySelectorAll(".line__select").forEach(fillSelect);
      syncDuplicateOptions();
      refreshLines();

      if (catalogue.length === 0) {
        setCatalogueAvailable(
          false,
          user && user.is_approver
            ? "The item catalogue is empty. Add items from the Catalogue tab."
            : "The item catalogue is empty, so there is nothing to request yet."
        );
        toast("The item catalogue is empty.", "info");
      } else {
        setCatalogueAvailable(true);
      }
    } catch (error) {
      setCatalogueAvailable(
        false,
        `${error.message} Items cannot be selected until it is reachable.`,
        { retryable: true }
      );
      toast(error.message, "error");
    }
  }

  function bindEvents() {
    el.loginForm.addEventListener("submit", submitLogin);
    el.loginUsername.addEventListener("input", () => {
      setFieldError(el.loginUsername, el.loginUsernameError, null);
      setFormError(el.loginError, null);
    });
    el.loginPassword.addEventListener("input", () => {
      setFieldError(el.loginPassword, el.loginPasswordError, null);
    });

    el.accountBtn.addEventListener("click", () => {
      if (el.accountMenu.hidden) {
        openAccountMenu();
        el.menuPassword.focus();
      } else {
        closeAccountMenu();
      }
    });

    el.menuPassword.addEventListener("click", () => {
      closeAccountMenu();
      el.passwordForm.reset();
      setFormError(el.passwordError, null);
      openModal(el.passwordModal);
    });

    el.menuSignOut.addEventListener("click", signOut);
    el.passwordForm.addEventListener("submit", submitPasswordChange);

    PANELS.forEach((entry) => {
      entry.tab().addEventListener("click", () => showPanel(entry.name));
      entry.tab().addEventListener("keydown", onTabKeydown);
    });

    el.addItem.addEventListener("click", () => openItemDialog(null));
    el.refreshItems.addEventListener("click", () => loadManagedItems());
    el.itemForm.addEventListener("submit", submitItem);

    el.catalogueBody.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-action]");
      if (!button) return;

      const id = Number.parseInt(button.dataset.id, 10);
      if (!Number.isInteger(id)) return;

      if (button.dataset.action === "edit-item") {
        openItemDialog(managedItems.find((item) => item.id === id));
      } else {
        toggleItem(id, button);
      }
    });

    el.retryCatalogue.addEventListener("click", async () => {
      setBusy(el.retryCatalogue, true);
      try {
        await loadCatalogue();
      } finally {
        setBusy(el.retryCatalogue, false);
      }
    });

    el.form.addEventListener("submit", submitForm);
    el.addLine.addEventListener("click", () => {
      const row = addLine();
      row.querySelector(".line__select").focus();
    });

    el.resetRequest.addEventListener("click", () => {
      // reset() fires before the fields clear, so defer the dependent updates.
      window.setTimeout(() => {
        el.linesError.hidden = true;
        resetLines();
        updateRemarksCount();
      }, 0);
    });

    el.remarks.addEventListener("input", updateRemarksCount);

    // Delegated: rows come and go, the listeners stay on the container.
    el.lines.addEventListener("change", (event) => {
      if (event.target.classList.contains("line__select")) {
        syncDuplicateOptions();
      }
      refreshLines();
    });

    el.lines.addEventListener("input", (event) => {
      if (event.target.classList.contains("line__qty")) refreshLines();
    });

    el.lines.addEventListener("click", (event) => {
      const remove = event.target.closest(".line__remove");
      if (!remove || remove.disabled) return;
      remove.closest(".line").remove();
      syncDuplicateOptions();
      refreshLines();
      el.linesError.hidden = true;
    });

    el.filters.addEventListener("click", (event) => {
      const chip = event.target.closest(".chip");
      if (!chip) return;
      activeFilter = chip.dataset.status;
      el.filters.querySelectorAll(".chip").forEach((candidate) => {
        candidate.setAttribute("aria-pressed", String(candidate === chip));
      });
      renderRequests();
    });

    el.refreshRequests.addEventListener("click", () => loadRequests());
    el.exportCsv.addEventListener("click", exportCsv);

    el.searchRequests.addEventListener("input", () => {
      searchTerm = el.searchRequests.value.trim().toLowerCase();
      el.clearSearch.hidden = el.searchRequests.value === "";
      renderRequests();
    });

    el.searchRequests.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && el.searchRequests.value) {
        event.preventDefault();
        resetSearch();
      }
    });

    el.clearSearch.addEventListener("click", () => {
      resetSearch();
      el.searchRequests.focus();
    });

    // Clicking a column header sorts by it; clicking the same one again reverses.
    if (el.sortHead) {
      el.sortHead.addEventListener("click", (event) => {
        const th = event.target.closest("th[data-sort]");
        if (th) toggleSort(th.dataset.sort);
      });
    }

    el.sortRequests.addEventListener("change", () => {
      const [key, dir] = el.sortRequests.value.split(":");
      applySort(key, dir);
    });

    el.requestsBody.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-action]");
      if (!button) return;

      const id = Number.parseInt(button.dataset.id, 10);
      if (!Number.isInteger(id)) return;

      if (button.dataset.action === "view") {
        viewRequest(id, button);
      } else {
        openDecision(id, button.dataset.action);
      }
    });

    el.decisionForm.addEventListener("submit", confirmDecision);

    [el.detailModal, el.decisionModal, el.passwordModal, el.itemModal]
      .forEach((modal) => {
        modal.addEventListener("click", (event) => {
          // Close on backdrop click or on any element marked data-close-modal.
          if (event.target === modal ||
              event.target.closest("[data-close-modal]")) {
            closeModal(modal);
          }
        });
      });

    window.addEventListener("online", () => setConnection(true));
    window.addEventListener("offline", () => setConnection(false));

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && user && activePanel === "manager") loadRequests();
    });

    // "/" jumps to the search box, as it does in most review tools.
    document.addEventListener("keydown", (event) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
      if (!user || activePanel !== "manager" || openDialog) return;

      const target = event.target;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }

      event.preventDefault();
      el.searchRequests.focus();
      el.searchRequests.select();
    });
  }

  function init() {
    bindEvents();
    addLine();
    updateRemarksCount();
    syncSortControls();
    el.exportCsv.disabled = true;
    el.passwordHint.textContent = `At least ${passwordMinLength} characters.`;
    // Keeps "updated 2 minutes ago" honest without touching the network.
    window.setInterval(updateMeta, META_TICK_MS);
    bootstrapSession();
  }

  init();
})();

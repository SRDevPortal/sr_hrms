// ERP Home stays separate; HRMS has one entry and its own clean workspace URL.
(() => {
  // Frappe retries Workspace.show while its sidebar loads. A fast navigation
  // to a form can leave that retry trying to render the form as a workspace.
  const workspace = frappe.views?.Workspace?.prototype;
  if (workspace && !workspace.__sr_route_guard) {
    const show = workspace.show;
    workspace.show = function (...args) {
      const route = frappe.get_route() || [];
      if (frappe.boot?.hro_company && route.length && route[0] !== 'Workspaces') return;
      return show.apply(this, args);
    };
    workspace.__sr_route_guard = true;
  }
  function updateNavigation() {
    if (!frappe.boot?.hro_company) return;
    document.body.classList.remove("hrms-single-entry");
    document.querySelectorAll('.desk-sidebar .sidebar-item-container').forEach(item => {
      const name = item.getAttribute("item-name");
      // Only consolidate our app's workspaces. Keep ERP modules available.
      const otherHRMS = ["HR Home HRO", "HR Setup HRO", "People Operations HRO", "Payroll Operations HRO",
        "Leave Operations HRO", "Attendance Operations HRO", "HR Reports HRO"].includes(name);
      item.hidden = otherHRMS;
      if (otherHRMS) item.style.setProperty("display", "none", "important");
      if (name === "HRMS") {
        const icon = item.querySelector(".sidebar-item-icon");
        if (icon && icon.getAttribute("item-icon") !== "organization") {
          icon.setAttribute("item-icon", "organization");
          icon.innerHTML = frappe.utils.icon("organization", "md");
        }
        const anchor = item.querySelector("a.item-anchor");
        if (anchor) { anchor.setAttribute("href", "/app/hrms"); anchor.setAttribute("title", "HRMS"); }
      }
    });
  }
  function redirectOldHRMS() {
    const route = frappe.get_route() || [];
    const key = route[0] === "Workspaces" ? frappe.router.slug(route[1] || "") : route[0];
    if (key === "hr-home-hro" ||
        (key === "hr" && frappe.boot?.hro_company && frappe.boot?.hro_user_type)) {
      frappe.set_route("hrms");
    }
  }
  frappe.router.on("change", redirectOldHRMS);
  $(() => {
    let pending = false;
    new MutationObserver(() => {
      if (pending) return;
      pending = true;
      requestAnimationFrame(() => { pending = false; updateNavigation(); });
    }).observe(document.body, {childList: true, subtree: true});
    updateNavigation();
    redirectOldHRMS();
  });
})();

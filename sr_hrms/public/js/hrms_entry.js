// ERP Home stays separate; HRMS has one entry and its own clean workspace URL.
(() => {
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
    const route = frappe.get_route();
    const key = route[0] === "Workspaces" ? frappe.router.slug(route[1] || "") : route[0];
    if (key === "hr-home-hro") frappe.set_route("hrms");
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

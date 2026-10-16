const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../public/js/standard_hrms.js"), "utf8");
for (const [route, expected] of [
  [["Workspaces", "HR Home HRO"], "hr"],
  [["Workspaces", "Payroll Operations HRO"], "payroll"],
  [["manage-users-hro"], "user"],
  [["attendance-correction-hro"], "attendance-request"],
  [["Form", "Employee HRO", "old-id"], null],
  [["Workspaces", "HR"], null],
]) {
  let actual = null;
  vm.runInNewContext(source, {
    frappe: {
      get_route: () => route,
      set_route: value => { actual = value; },
      router: { on: () => {}, slug: value => value.toLowerCase().replace(/ /g, "-") },
    },
    $: fn => fn(),
  });
  assert.equal(actual, expected);
}
console.log("6 route tests passed");

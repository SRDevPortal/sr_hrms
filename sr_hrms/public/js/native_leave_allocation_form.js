(function () {
  function sync(frm) {
    if (!frm.is_new() && !frm.doc.custom_sr_managed) return;
    const value = field => flt(frm.doc[field]);
    // Mirror Rules.calculate_balance for Desk's pre-request mandatory check.
    // The server still recalculates and validates the authoritative balance.
    const total = value('allocated_leaves') + value('carried_forward_leaves')
      + value('earned_leaves') - value('expired_leaves')
      - value('encashed_leaves') - value('transferred_leaves');
    return frm.set_value({
      custom_sr_managed: 1,
      new_leaves_allocated: value('allocated_leaves') + value('earned_leaves'),
      total_allocated_leaves: total,
      total_leaves_allocated: total,
      balance_leaves: total - value('used_leaves'),
    });
  }
  frappe.ui.form.on('Leave Allocation', {
    validate: sync,
    allocated_leaves: sync,
    carried_forward_leaves: sync,
    earned_leaves: sync,
    expired_leaves: sync,
    encashed_leaves: sync,
    transferred_leaves: sync,
    used_leaves: sync,
  });
})();

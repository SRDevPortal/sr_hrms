"""Compatibility facade for :mod:`sr_hrms.services.attendance.rules`.

New code should import the service module directly. Existing whitelisted form
calls remain valid through this module.
"""

from sr_hrms.services.attendance.rules import *  # noqa: F403

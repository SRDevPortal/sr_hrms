"""Compatibility facade for :mod:`sr_hrms.services.attendance.processor`.

New code should import the service module directly. This facade preserves
scheduled jobs and integrations that still use the original dotted path.
"""

from sr_hrms.services.attendance.processor import *  # noqa: F403

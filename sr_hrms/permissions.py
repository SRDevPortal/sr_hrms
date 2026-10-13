"""Compatibility facade for :mod:`sr_hrms.access.policies`.

Permission hooks now use the access package directly. This module keeps older
imports working without duplicating authorization logic.
"""

from sr_hrms.access.policies import *  # noqa: F403

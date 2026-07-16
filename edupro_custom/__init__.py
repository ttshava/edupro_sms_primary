__version__ = "0.0.1"

try:
	from . import session_patch as _session_patch

	_session_patch.apply()
except Exception:
	# Never let this patch's own failure prevent the site from booting.
	import traceback

	traceback.print_exc()

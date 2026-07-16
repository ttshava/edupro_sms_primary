"""Root-cause fix for the recurring "User None is disabled" crash.

What happens: Frappe caches each session in Redis (checked first on every
request) AND in the `Sessions` DB table (checked as a fallback). Whenever a
session is invalidated -- e.g. `frappe.sessions.delete_session()` is called
because a linked User was deleted or disabled -- only the DB row is removed.
The Redis cache entry is left behind untouched. Any device still holding that
session's cookie keeps getting served the stale cached entry on every future
request, forever, because the cache is consulted before the (now-correct) DB
state ever gets a chance to matter. That's why cleaning up the database only
"fixes" it until the next time a session/user gets invalidated somewhere.

The fix: make session *resume* self-healing. If the user a session record
points to is missing, we purge that sid from both stores and fall back to a
guest session instead of letting an unhandled ValidationError take down the
whole request. A session belonging to a real, currently-disabled user is left
alone -- that's intentional behavior, not this bug.
"""

import frappe


def apply():
	import frappe.sessions as fs

	_patch_delete_session(fs)
	_patch_validate_user(fs)


def _patch_delete_session(fs):
	"""frappe.sessions.delete_session() only removes the Sessions DB row -- it
	never clears the matching Redis cache entry, which is read *before* the DB
	on every request. Fix it at the source so every caller (user deletion,
	disabling a user, normal logout, expiry cleanup, ...) leaves no stale
	cache behind.
	"""
	if getattr(fs, "_edupro_delete_session_clears_cache", False):
		return

	original_delete_session = fs.delete_session

	def delete_session_and_clear_cache(sid=None, user=None, reason="Session Expired"):
		if sid:
			try:
				frappe.cache.hdel("session", sid)
			except Exception:
				frappe.log_error("edupro_custom: failed to purge session cache on delete_session")
		return original_delete_session(sid=sid, user=user, reason=reason)

	fs.delete_session = delete_session_and_clear_cache
	fs._edupro_delete_session_clears_cache = True


def _patch_validate_user(fs):
	if getattr(fs.Session, "_edupro_resilient_validate_user", False):
		return

	original_validate_user = fs.Session.validate_user

	def resilient_validate_user(self):
		user = self.user
		if not user or not frappe.db.exists("User", user):
			stale_sid = self.sid
			try:
				frappe.cache.hdel("session", stale_sid)
			except Exception:
				frappe.log_error("edupro_custom: failed to purge stale session from Redis cache")
			try:
				fs.delete_session(stale_sid, reason="Stale session: linked user no longer exists")
			except Exception:
				frappe.log_error("edupro_custom: failed to delete stale session row")
			self.start_as_guest()
			return
		original_validate_user(self)

	fs.Session.validate_user = resilient_validate_user
	fs.Session._edupro_resilient_validate_user = True

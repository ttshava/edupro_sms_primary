def suppress_welcome_email(doc, method=None):
	"""The education app hardcodes send_welcome_email=1 when it auto-creates a
	Website User for a new Student. There's no mail server configured for this
	site, so that email always fails and floods the Error Log. Force it off for
	every new User regardless of which code path created it.
	"""
	doc.send_welcome_email = 0

# Native notification QA fixture

This standalone Gradle project is excluded from Aura's production build. It has
no Internet permission and stores only a synthetic reply and a delivery counter.
Its package ID matches a supported notification app solely to exercise Android's
real NotificationListener/RemoteInput checks.

Run `scripts/verify_notification_remoteinput.py` from the repository root. The
script starts only its own emulator AVD, refuses physical devices or an existing
installation under that package ID, runs instrumentation, and removes the app
it installed. Do not install this APK as a messaging app. A passing result proves
local Android adapter delivery; it does not prove a real Zalo message was sent.

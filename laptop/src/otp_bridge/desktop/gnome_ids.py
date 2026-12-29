"""Names and version of the GNOME Shell extension, without importing D-Bus (Linux-only),
so setup, doctor and `otp version` also load on macOS."""

BUS_NAME = "io.github.xxx_aria.OtpBridge"
OBJECT_PATH = "/io/github/xxx_aria/OtpBridge"
INTERFACE = "io.github.xxx_aria.OtpBridge.Shell"
EXTENSION_UUID = "otp-bridge@xxx-aria.github.io"
# Versioned separately from the otp command: GNOME loads a changed extension only after
# logging out and in, so bump this only when the extension itself changes.
EXTENSION_VERSION = "0.2.1"

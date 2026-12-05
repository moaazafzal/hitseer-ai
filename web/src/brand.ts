// Product name for the whole web app. The Python side has config.BRAND; web/index.html has its own <title>.
export const BRAND = "HitSeer AI";

// The app runs on the owner's Mac. Opened through the public tunnel it is "remote": features that reach into the
// Mac itself (files on disk, the phone over adb) are not offered there, and the server refuses them too.
export const IS_LOCAL = ["127.0.0.1", "localhost", "[::1]"].includes(window.location.hostname);

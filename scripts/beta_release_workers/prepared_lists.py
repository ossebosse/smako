"""Write the new version's saved price lists while the old app still answers.

A saved list belongs to one code version, so every release used to rebuild
them with the site down (2026-12-27: 157 of 197 s). The recipe library is saved
the same way (90 s to work out, 3 s to read back). Since 2026-12-28 a list is a
file the app reads from when it needs something (app/services/lists_on_disk.py);
each is written by a process of its own, several at a time when there is memory. Runs
inside the operation lock, so the lists cannot change before the swap. Failure only
means the slow start as before.
"""

import os
import subprocess

_SAVED_LISTS = "/srv/app/var/prepared_snapshots"
_MIN_AVAILABLE_KB = 6_000_000
# What the site and its planning may need while the lists are written, and the most the lists get.
_KEPT_FOR_THE_SITE_KB, _MOST_KB = 3_500_000, 8_000_000
_SECONDS = 3 * 3_600  # Fifty municipalities, four lists at a time: about 40 minutes (2026-12-29).
# The library needs 1.8 GB. In a process of its own it gives that back; held while the lists
# were written, it left too little of the container's 5 GB and the writer waited (2026-12-28).
_LIBRARY = """import sys
sys.path[:0] = ['/srv/app/backend', '/srv/app']
try:
    from app.services.recipe_library_saved import write_if_missing
except ImportError:  # An older version, for example when a release is taken back.
    sys.exit()
write_if_missing()
"""
_CODE = f"""import subprocess, sys
subprocess.run([sys.executable, '-c', {_LIBRARY!r}], check=False)
sys.path[:0] = ['/srv/app/backend', '/srv/app']
from app.main import get_settings, load_configured_price_universe
from app.services import price_universe_snapshot
# The running app's own lists stay until the new app has started.
price_universe_snapshot.remove_others = lambda *_args, **_kwargs: None
try:
    from app.services.lists_on_disk import write_before_release
except ImportError:
    write_before_release = None
if write_before_release is None or not write_before_release(get_settings()):
    load_configured_price_universe(get_settings())
"""


def available_kb(text):
    for line in text.splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1])
    return 0


def prepare_lists(app, image, build_id, *, meminfo, execute=subprocess.run):
    """Return the stage to report. ``app`` is the running app's inspection."""

    env = dict(value.split("=", 1) for value in app["Config"]["Env"])
    source = next((m["Source"] for m in app["Mounts"] if m["Destination"] == _SAVED_LISTS), None)
    if source is None or env.get("SMAKO_PREPARED_SNAPSHOT_ROOT") != _SAVED_LISTS:
        return "lists_not_prepared_no_folder"
    if available_kb(meminfo) < _MIN_AVAILABLE_KB:
        return "lists_not_prepared_low_memory"
    env = {k: v for k, v in env.items() if k not in {"PATH", "HOME", "HOSTNAME"}}
    env["BUILD_ID"] = build_id
    # Names only on the command line; the values pass through the environment.
    names = [part for name in sorted(env) for part in ("-e", name)]
    command = [
        "docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
        "--memory", f"{max(5_000_000, min(_MOST_KB, available_kb(meminfo) - _KEPT_FOR_THE_SITE_KB))}k", "--cpus", "4", "--cpu-shares", "128", "--volumes-from", app["Name"].lstrip("/") + ":ro",
        "-v", source + ":" + _SAVED_LISTS + ":rw", *names,
        "--entrypoint", "python", image, "-c", _CODE,
    ]
    try:
        done = execute(command, env={**os.environ, **env}, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "lists_not_prepared_failed"
    return "lists_prepared" if done.returncode == 0 else "lists_not_prepared_failed"

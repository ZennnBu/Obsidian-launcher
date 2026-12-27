#!/usr/bin/env python3
"""Apply verified source corrections to the Obsidian ZIP before Gradle build."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
checks = []

def replace_once(path: str, old: str, new: str) -> None:
    p = root / path
    data = p.read_text(encoding="utf-8")
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"Expected exactly one match in {path}, found {count}: {old[:90]!r}")
    p.write_text(data.replace(old, new, 1), encoding="utf-8")
    checks.append(path)

replace_once(
    "app/src/main/java/com/aimvortex/obsidian/bridge/ObsidianNativeBridge.kt",
    "upstreamLoaded = isUpstreamLoaded || present.any { it == \"libmojoexec.so\" || it == \"libpojavexec.so\" },",
    "upstreamLoaded = isUpstreamLoaded,"
)

replace_once(
    "app/src/main/java/com/aimvortex/obsidian/bridge/GameActivity.kt",
    "upstreamReady = ObsidianNativeBridge.initEngine(rendererId)",
    "// Probe for an upstream library, but do not treat dlopen success as a running Minecraft engine.\n        ObsidianNativeBridge.initEngine(rendererId)\n        upstreamReady = false"
)

replace_once(
    "app/src/main/java/com/aimvortex/obsidian/bridge/GameActivity.kt",
    'text = if (upstreamReady) "Engine Live" else "EGL Host Ready",',
    'text = "EGL Host Only",'
)

replace_once(
    "app/src/main/java/com/aimvortex/obsidian/bridge/GameActivity.kt",
    'accent = if (upstreamReady) ObsidianColors.Mint else ObsidianColors.Amethyst',
    'accent = ObsidianColors.Amethyst'
)

replace_once(
    "app/src/main/java/com/aimvortex/obsidian/bridge/GameActivity.kt",
    '"The Android SurfaceView, EGL/GLES2 context, and touch/keyboard/gamepad forwarding are live. " +\n                                        "To launch live Minecraft 3D gameplay inside this surface, enable `include_upstream_mojo_bridge` " +\n                                        "in GitHub Actions (or bundle LGPL-3.0 `libmojoexec.so` / `libpojavexec.so` + a bionic OpenJDK runtime).",',
    '"The Android SurfaceView and EGL/GLES2 diagnostic host are initialized. The native key/touch callbacks are placeholders and are not routed into Minecraft. Loading an upstream .so alone does not start its JVM or renderer. A compatible JVM launch entrypoint, renderer integration, and input adapter are still required.",'
)

replace_once(
    "app/src/main/cpp/obsidian_bridge.c",
    'snprintf(g_engine_name, sizeof(g_engine_name), "%s (loaded)", candidates[i]);',
    'snprintf(g_engine_name, sizeof(g_engine_name), "%s (library loaded; JVM not started)", candidates[i]);'
)

replace_once(
    "app/src/main/cpp/obsidian_bridge.c",
    '(void)env; (void)thiz; (void)keyCode; (void)pressed; (void)unicodeChar;\n}',
    '(void)env; (void)thiz; (void)keyCode; (void)pressed; (void)unicodeChar;\n    LOGW("Key callback is a diagnostic stub; no Minecraft input adapter is connected.");\n}'
)

replace_once(
    "app/src/main/cpp/obsidian_bridge.c",
    '(void)env; (void)thiz; (void)x; (void)y; (void)action;\n}',
    '(void)env; (void)thiz; (void)x; (void)y; (void)action;\n    LOGW("Touch callback is a diagnostic stub; no Minecraft input adapter is connected.");\n}'
)

print("Applied verified Obsidian source corrections:")
for item in checks:
    print(f" - {item}")

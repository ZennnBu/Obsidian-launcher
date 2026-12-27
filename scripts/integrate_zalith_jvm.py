#!/usr/bin/env python3
"""Wire the Obsidian Android app to an in-process Bionic JLI_Launch bridge."""
from pathlib import Path
import shutil
import sys

root = Path(sys.argv[1]).resolve()
repo_root = Path(__file__).resolve().parents[1]

cmake = root / "app/src/main/cpp/CMakeLists.txt"
cmake_text = cmake.read_text(encoding="utf-8")
if "obsidian_jvm_launcher.c" not in cmake_text:
    old = "    obsidian_bridge.c\n"
    if cmake_text.count(old) != 1:
        raise SystemExit("CMakeLists.txt: expected one obsidian_bridge.c source entry")
    cmake.write_text(cmake_text.replace(old, "    obsidian_bridge.c\n    obsidian_jvm_launcher.c\n", 1), encoding="utf-8")

native_target = root / "app/src/main/cpp/obsidian_jvm_launcher.c"
native_target.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(repo_root / "integration/zalith-jvm/obsidian_jvm_launcher.c", native_target)

vm = root / "app/src/main/java/com/oracle/dalvik/VMLauncher.kt"
vm.parent.mkdir(parents=True, exist_ok=True)
vm.write_text('''package com.oracle.dalvik

/**
 * In-process Android Bionic JVM entry point.
 * The JNI implementation resolves libjvm/libjli from the selected runtime
 * and calls the JDK's JLI_Launch API. This intentionally does not use ProcessBuilder.
 */
object VMLauncher {
    @JvmStatic
    external fun launchJVM(
        args: Array<String>,
        javaHome: String,
        ldLibraryPath: String
    ): Int
}
''', encoding="utf-8")

manager = root / "app/src/main/java/com/aimvortex/obsidian/engine/GameProcessManager.kt"
text = manager.read_text(encoding="utf-8")
if "import com.oracle.dalvik.VMLauncher" not in text:
    anchor = "import com.aimvortex.obsidian.model.LoaderType\n"
    if text.count(anchor) != 1:
        raise SystemExit("GameProcessManager.kt: import anchor not found exactly once")
    text = text.replace(anchor, anchor + "import com.aimvortex.obsidian.bridge.ObsidianNativeBridge\nimport com.oracle.dalvik.VMLauncher\n", 1)

if "Starting in-process Android Bionic JVM through JLI_Launch" not in text:
    start = text.find("        val javaFile = File(prepared.javaBinary)")
    end = text.find("    fun stopGame() {", start)
    if start < 0 or end < 0:
        raise SystemExit("GameProcessManager.kt: launch block boundaries not found")
    replacement = '''        // Force initialization of libobsidian_bridge before invoking the JVM JNI symbol.
        if (!ObsidianNativeBridge.isHostLoaded) {
            return@withContext LaunchOutcome.Error("Obsidian native bridge failed to load; the Bionic JVM cannot start.")
        }

        val runtimeHome = File(runtime.installDir).absolutePath
        val runtimeLibDirs = listOf(
            "$runtimeHome/lib/aarch64/jli",
            "$runtimeHome/lib/aarch64/server",
            "$runtimeHome/lib/aarch64",
            "$runtimeHome/lib/jli",
            "$runtimeHome/lib/server",
            "$runtimeHome/lib",
            "$runtimeHome/jre/lib/aarch64/jli",
            "$runtimeHome/jre/lib/aarch64/server",
            "$runtimeHome/jre/lib/jli",
            "$runtimeHome/jre/lib/server",
            prepared.nativesDir,
            prepared.environment["LD_LIBRARY_PATH"].orEmpty()
        ).filter { it.isNotBlank() }.distinct()
        val ldLibraryPath = runtimeLibDirs.joinToString(":")
        val jvmCommand = prepared.fullCommand().toTypedArray()

        _isRunning.value = true
        _runningInstanceName.value = instance.name
        log.info("Game", "Starting in-process Android Bionic JVM through JLI_Launch")
        log.debug("Game", "Runtime home: $runtimeHome")
        log.debug("Game", "JLI library search path: $ldLibraryPath")

        scope.launch(Dispatchers.IO) {
            try {
                val exitCode = VMLauncher.launchJVM(jvmCommand, runtimeHome, ldLibraryPath)
                if (exitCode != 0) {
                    val report = CrashDetector.writeReport(
                        crashReportsDir = paths.instanceCrashReportsDir(instance.id),
                        instanceName = instance.name,
                        mcVersion = instance.mcVersion,
                        exitCode = exitCode,
                        logText = "Native JLI_Launch returned exit code $exitCode"
                    )
                    log.error("Crash", "JLI_Launch exited with $exitCode — ${report.summary}")
                    onExit(LaunchOutcome.Crashed(exitCode, report.summary, report.path))
                } else {
                    log.info("Game", "'${instance.name}' closed cleanly (JLI_Launch exit 0).")
                }
            } catch (e: Throwable) {
                log.error("Game", "Native JVM launch failed: ${e.message}")
                onExit(LaunchOutcome.Error(e.message ?: "Native JVM launch failed"))
            } finally {
                _isRunning.value = false
                _runningInstanceName.value = null
            }
        }

        LaunchOutcome.Started(prepared)

'''
    text = text[:start] + replacement + text[end:]

text = text.replace('''    fun stopGame() {
        activeProcess?.let { proc ->
            log.warn("Game", "Stopping running game process...")
            proc.destroy()
        }
        activeProcess = null
        _isRunning.value = false
        _runningInstanceName.value = null
    }''', '''    fun stopGame() {
        activeProcess?.let { proc -> proc.destroy() }
        if (activeProcess == null && _isRunning.value) {
            log.warn("Game", "The in-process JVM does not yet expose a safe force-stop hook; use Minecraft's Quit option.")
            return
        }
        activeProcess = null
        _isRunning.value = false
        _runningInstanceName.value = null
    }''')
# Make the suspend launch method explicitly block-bodied so the native launch
# coroutine and the surrounding class methods have unambiguous Kotlin scopes.
text = text.replace(
    "): LaunchOutcome = withContext(Dispatchers.IO) {",
    "): LaunchOutcome {\n        return withContext(Dispatchers.IO) {",
    1,
)
# The original expression body closes with one brace. Add the outer function
# brace immediately before the next class method, independent of stopGame's body.
anchor = "\n    fun stopGame()"
if text.count(anchor) != 1:
    raise SystemExit("GameProcessManager.kt: stopGame method anchor not found exactly once")
text = text.replace(anchor, "\n        }\n    }\n\n    fun stopGame()", 1)
if "): LaunchOutcome {\\n        return withContext(Dispatchers.IO) {" not in text:
    raise SystemExit("Could not convert GameProcessManager.launch to explicit block body")


manager.write_text(text, encoding="utf-8")

notice = root / "ZALITH_LAUNCHER_ATTRIBUTION.md"
notice.write_text('''# Upstream JVM integration attribution

Obsidian's Android JVM startup path is implemented against the public Pojav/Zalith-style
`VMLauncher.launchJVM` JNI contract and the OpenJDK `libjli.so` / `JLI_Launch` entry point.
The bridge in `app/src/main/cpp/obsidian_jvm_launcher.c` is an Obsidian implementation;
it is not a copied Zalith source file.

Upstream reference: https://github.com/ZalithLauncher/ZalithLauncher2
Zalith Launcher 2 is GPL-3.0 licensed. Review its license and additional terms before
copying or distributing any upstream source. This integration does not copy its UI,
Kotlin launcher implementation, or native source files.
''', encoding="utf-8")

print("Integrated Obsidian in-process Bionic JVM bridge:")
print(" - Added JNI JLI_Launch implementation")
print(" - Added native source to CMake")
print(" - Replaced VMLauncher binding with the expanded JNI contract")
print(" - Routed GameProcessManager away from ProcessBuilder")
print(" - Added upstream attribution note")

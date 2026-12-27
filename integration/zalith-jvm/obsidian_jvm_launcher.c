/*
 * Obsidian Launcher 2.0 - Android Bionic JVM launcher bridge.
 *
 * This bridge follows the public Pojav/Zalith-style VMLauncher JNI contract:
 * Java arguments are passed to libjli.so and JLI_Launch in-process instead
 * of executing Android's `java` binary through ProcessBuilder.
 *
 * Copyright (C) 2026 Obsidian Launcher contributors.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <jni.h>
#include <android/log.h>
#include <dlfcn.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define TAG "ObsidianJVM"
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, TAG, __VA_ARGS__)
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, TAG, __VA_ARGS__)

typedef jint (*JLI_Launch_fn)(int, char **, int, const char **, int,
                              const char **, const char *, const char *,
                              const char *, const char *, jboolean,
                              jboolean, jboolean, jint);

static int make_path(char *out, size_t cap, const char *home, const char *suffix) {
    int n = snprintf(out, cap, "%s/%s", home, suffix);
    return n > 0 && (size_t)n < cap;
}

static void *open_first(const char *home, const char *const *suffixes, size_t count,
                        char *opened, size_t opened_cap) {
    char candidate[PATH_MAX];
    for (size_t i = 0; i < count; ++i) {
        if (!make_path(candidate, sizeof(candidate), home, suffixes[i])) continue;
        if (access(candidate, R_OK) != 0) continue;
        void *handle = dlopen(candidate, RTLD_NOW | RTLD_GLOBAL);
        if (handle) {
            snprintf(opened, opened_cap, "%s", candidate);
            return handle;
        }
        LOGE("dlopen failed for %s: %s", candidate, dlerror());
    }
    return NULL;
}

JNIEXPORT jint JNICALL
Java_com_oracle_dalvik_VMLauncher_launchJVM(JNIEnv *env, jclass clazz,
                                            jobjectArray args_array,
                                            jstring java_home_string,
                                            jstring ld_library_path_string) {
    (void)clazz;
    if (!args_array || !java_home_string) {
        LOGE("Missing JVM arguments or Java home");
        return -1;
    }
    const char *home = (*env)->GetStringUTFChars(env, java_home_string, NULL);
    const char *ld_path = ld_library_path_string
        ? (*env)->GetStringUTFChars(env, ld_library_path_string, NULL) : NULL;
    if (!home) return -1;
    if (ld_path && *ld_path) setenv("LD_LIBRARY_PATH", ld_path, 1);
    setenv("JAVA_HOME", home, 1);

    jsize argc_jsize = (*env)->GetArrayLength(env, args_array);
    if (argc_jsize <= 0) {
        LOGE("Empty JVM argument list");
        if (ld_path) (*env)->ReleaseStringUTFChars(env, ld_library_path_string, ld_path);
        (*env)->ReleaseStringUTFChars(env, java_home_string, home);
        return -1;
    }
    int argc = (int)argc_jsize;
    char **argv = (char **)calloc((size_t)argc + 1, sizeof(char *));
    if (!argv) {
        LOGE("Unable to allocate JVM argv");
        if (ld_path) (*env)->ReleaseStringUTFChars(env, ld_library_path_string, ld_path);
        (*env)->ReleaseStringUTFChars(env, java_home_string, home);
        return -1;
    }

    int converted = 0;
    for (int i = 0; i < argc; ++i) {
        jstring item = (jstring)(*env)->GetObjectArrayElement(env, args_array, i);
        if (!item) break;
        const char *utf = (*env)->GetStringUTFChars(env, item, NULL);
        if (!utf) {
            (*env)->DeleteLocalRef(env, item);
            break;
        }
        size_t length = strlen(utf);
        argv[i] = (char *)malloc(length + 1);
        if (argv[i]) memcpy(argv[i], utf, length + 1);
        (*env)->ReleaseStringUTFChars(env, item, utf);
        (*env)->DeleteLocalRef(env, item);
        if (!argv[i]) break;
        converted++;
    }
    if (converted != argc) {
        LOGE("Could only convert %d of %d JVM arguments", converted, argc);
        for (int i = 0; i < argc; ++i) free(argv[i]);
        free(argv);
        if (ld_path) (*env)->ReleaseStringUTFChars(env, ld_library_path_string, ld_path);
        (*env)->ReleaseStringUTFChars(env, java_home_string, home);
        return -1;
    }

    static const char *const jli_suffixes[] = {
        "lib/aarch64/jli/libjli.so", "lib/jli/libjli.so",
        "jre/lib/aarch64/jli/libjli.so", "jre/lib/jli/libjli.so",
        "lib/arm64/jli/libjli.so"
    };
    static const char *const jvm_suffixes[] = {
        "jre/lib/aarch64/server/libjvm.so", "lib/aarch64/server/libjvm.so",
        "lib/server/libjvm.so", "jre/lib/arm64/server/libjvm.so",
        "lib/arm64/server/libjvm.so"
    };
    char jli_path[PATH_MAX] = {0};
    char jvm_path[PATH_MAX] = {0};
    void *jli_handle = open_first(home, jli_suffixes,
        sizeof(jli_suffixes) / sizeof(jli_suffixes[0]), jli_path, sizeof(jli_path));
    if (!jli_handle) {
        jli_handle = dlopen("libjli.so", RTLD_NOW | RTLD_GLOBAL);
        if (jli_handle) snprintf(jli_path, sizeof(jli_path), "%s", "libjli.so");
    }
    void *jvm_handle = open_first(home, jvm_suffixes,
        sizeof(jvm_suffixes) / sizeof(jvm_suffixes[0]), jvm_path, sizeof(jvm_path));
    if (!jli_handle) {
        LOGE("Could not load libjli.so under %s: %s", home, dlerror());
        if (jvm_handle) dlclose(jvm_handle);
        for (int i = 0; i < argc; ++i) free(argv[i]);
        free(argv);
        if (ld_path) (*env)->ReleaseStringUTFChars(env, ld_library_path_string, ld_path);
        (*env)->ReleaseStringUTFChars(env, java_home_string, home);
        return -1;
    }

    dlerror();
    JLI_Launch_fn launch = (JLI_Launch_fn)dlsym(jli_handle, "JLI_Launch");
    const char *symbol_error = dlerror();
    if (!launch || symbol_error) {
        LOGE("JLI_Launch symbol unavailable: %s", symbol_error ? symbol_error : "unknown error");
        for (int i = 0; i < argc; ++i) free(argv[i]);
        free(argv);
        if (ld_path) (*env)->ReleaseStringUTFChars(env, ld_library_path_string, ld_path);
        (*env)->ReleaseStringUTFChars(env, java_home_string, home);
        return -1;
    }

    LOGI("Launching Bionic JVM using %s (libjvm: %s)", jli_path,
         jvm_path[0] ? jvm_path : "loaded by libjli");
    jint result = launch(argc, argv, 0, NULL, 0, NULL,
                         "17.0.0-internal", "17", argv[0], argv[0],
                         JNI_FALSE, JNI_TRUE, JNI_FALSE, 0);
    LOGI("JLI_Launch returned %d", result);
    for (int i = 0; i < argc; ++i) free(argv[i]);
    free(argv);
    if (ld_path) (*env)->ReleaseStringUTFChars(env, ld_library_path_string, ld_path);
    (*env)->ReleaseStringUTFChars(env, java_home_string, home);
    return result;
}

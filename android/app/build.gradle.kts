import org.gradle.api.tasks.Sync
import org.gradle.api.tasks.Exec

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val frontendDir = rootProject.file("../frontend")
val buildFrontend by tasks.registering(Exec::class) {
    workingDir(frontendDir)
    if (System.getProperty("os.name").lowercase().contains("windows")) {
        commandLine("cmd.exe", "/c", "npm.cmd", "run", "build")
    } else {
        commandLine("npm", "run", "build")
    }
}

val syncFrontend by tasks.registering(Sync::class) {
    dependsOn(buildFrontend)
    from(frontendDir.resolve("dist"))
    into(layout.buildDirectory.dir("generated/webassets/www"))
}

val syncSeedTargets by tasks.registering(Sync::class) {
    from(rootProject.file("../backend/targets.json"))
    into(layout.buildDirectory.dir("generated/webassets/seed"))
    rename { "targets.json" }
}

android {
    namespace = "com.backtide.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.backtide.app"
        minSdk = 24
        targetSdk = 35
        versionCode = 3
        versionName = "1.0.2"
        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    sourceSets.getByName("main").assets.srcDir(layout.buildDirectory.dir("generated/webassets"))

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.webkit:webkit:1.18.0")
}

chaquopy {
    defaultConfig {
        version = "3.13"
        pip {
            // AKShare's MiniRacer dependency has no Android-compatible wheel.
            // Install the Android dependency set explicitly without resolving
            // AKShare's non-Android JavaScript engine dependency.
            options("--no-deps")
            install("../../backend/vendor/jsonpath-0.82.2.tar.gz")
            install("-r", "../../backend/requirements-android.txt")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir("../../backend")
        }
    }
}

tasks.named("preBuild").configure {
    dependsOn(syncFrontend, syncSeedTargets)
}

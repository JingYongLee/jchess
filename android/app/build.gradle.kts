plugins {
    id("com.android.application")
}

android {
    namespace = "io.github.jingyonglee.jchess"
    compileSdk = 37
    buildToolsVersion = "36.0.0"
    ndkVersion = "28.2.13676358"

    defaultConfig {
        applicationId = "io.github.jingyonglee.jchess"
        minSdk = 28
        targetSdk = 37
        versionCode = 1
        versionName = "0.1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"

        val includeBuildInfo = (
            providers.gradleProperty("jchessIncludeBuildInfo").orNull
                ?: providers.environmentVariable("JCHESS_INCLUDE_BUILD_INFO").orNull
                ?: "0"
            ) == "1"
        val commitShaRaw = if (includeBuildInfo) {
            (providers.gradleProperty("jchessBuildCommitSha").orNull
                ?: providers.environmentVariable("JCHESS_BUILD_COMMIT_SHA").orNull
                ?: "").replace("\"", "")
        } else {
            ""
        }
        val buildTsRaw = if (includeBuildInfo) {
            (providers.gradleProperty("jchessBuildTimestampUtc").orNull
                ?: providers.environmentVariable("JCHESS_BUILD_TIMESTAMP_UTC").orNull
                ?: "").replace("\"", "")
        } else {
            ""
        }
        buildConfigField("boolean", "INCLUDE_BUILD_INFO", includeBuildInfo.toString())
        buildConfigField("String", "BUILD_COMMIT_SHA", "\"$commitShaRaw\"")
        buildConfigField("String", "BUILD_TIMESTAMP_UTC", "\"$buildTsRaw\"")

        val sentryDsnRaw = (
            providers.gradleProperty("jchessSentryDsn").orNull
                ?: providers.environmentVariable("JCHESS_SENTRY_DSN").orNull
                ?: ""
            ).trim().replace("\"", "")
        buildConfigField("String", "SENTRY_DSN", "\"$sentryDsnRaw\"")

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }

    buildFeatures {
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    lint {
        abortOnError = true
        warningsAsErrors = true
        checkReleaseBuilds = true
        disable += setOf(
            "GradleDependency",
            "AndroidGradlePluginVersion",
            "OldTargetApi",
            "NewerVersionAvailable",
            "UseKtx",
        )
    }

    // Legacy packaging extracts libjchess.so + PIE engine binaries (libstockfish.so, liblc0.so)
    // into read-only nativeLibraryDir with exec permission (Android 10+ W^X compliant).
    packaging {
        jniLibs {
            useLegacyPackaging = true
        }
    }

    sourceSets {
        getByName("main") {
            jniLibs.directories += "../../build/android"
            assets.directories += "../../assets"
        }
        getByName("release") {
            val pgUuid = (
                providers.gradleProperty("jchessSentryProguardUuid").orNull
                    ?: providers.environmentVariable("JCHESS_SENTRY_PROGUARD_UUID").orNull
                    ?: ""
                ).trim()
            if (pgUuid.isNotEmpty()) {
                val metaDir = layout.buildDirectory.dir("generated/sentryDebugMeta").get().asFile
                metaDir.mkdirs()
                File(metaDir, "sentry-debug-meta.properties").writeText("io.sentry.ProguardUuids=$pgUuid\n")
                assets.directories += metaDir.absolutePath
            }
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.20.0")
    implementation("androidx.activity:activity-ktx:1.10.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.window:window:1.4.0")
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.32.0")
    implementation("io.sentry:sentry-android-core:8.69.1")

    testImplementation("junit:junit:4.13.2")

    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.4.1")
    androidTestImplementation("androidx.window:window-testing:1.4.0")
}

kotlin {
    compilerOptions {
        allWarningsAsErrors.set(true)
    }
}

tasks.withType<JavaCompile>().configureEach {
    val xlint = if (JavaVersion.current() >= JavaVersion.VERSION_23) {
        "-Xlint:all,-deprecation,-unchecked,-dangling-doc-comments"
    } else {
        "-Xlint:all,-deprecation,-unchecked"
    }
    options.compilerArgs.addAll(listOf(xlint, "-Werror"))
}

val verifyAppAssetsAndIcons = tasks.register("verifyAppAssetsAndIcons") {
    description = "Verifies adaptive launcher/splash safe-zone scaleX & scaleY and bundled font assets"
    val drawableDir = layout.projectDirectory.dir("src/main/res/drawable").asFile
    val fontsDir = layout.projectDirectory.dir("../../assets/fonts").asFile
    doLast {
        val launcherXmls = drawableDir.listFiles { f ->
            f.name.startsWith("ic_launcher_fg_") ||
                f.name == "ic_launcher_foreground.xml" ||
                f.name == "ic_launcher_monochrome.xml"
        }?.sortedBy { it.name } ?: emptyList()
        require(launcherXmls.isNotEmpty()) { "No launcher foreground drawables found in $drawableDir" }
        val scaleXRe = Regex("""android:scaleX="([0-9.]+)"""")
        val scaleYRe = Regex("""android:scaleY="([0-9.]+)"""")
        for (xml in launcherXmls) {
            val txt = xml.readText()
            val sx = scaleXRe.find(txt)?.groupValues?.get(1)?.toDouble()
                ?: error("${xml.name} missing android:scaleX")
            val sy = scaleYRe.find(txt)?.groupValues?.get(1)?.toDouble()
                ?: error("${xml.name} missing android:scaleY")
            require(sx <= 0.88 && sy <= 0.88) {
                "${xml.name} exceeds circular safe-zone 0.88 (scaleX=$sx, scaleY=$sy)"
            }
        }
        for (name in listOf("ic_splash_dark.xml", "ic_splash_light.xml")) {
            val xml = File(drawableDir, name)
            val txt = xml.readText()
            val sx = scaleXRe.find(txt)?.groupValues?.get(1)?.toDouble()
                ?: error("$name missing android:scaleX")
            val sy = scaleYRe.find(txt)?.groupValues?.get(1)?.toDouble()
                ?: error("$name missing android:scaleY")
            require(sx <= 0.80 && sy <= 0.80) {
                "$name exceeds Android 12+ splash safe-zone 0.80 (scaleX=$sx, scaleY=$sy)"
            }
        }
        for (font in listOf(
            "outfit_regular.ttf",
            "outfit_medium.ttf",
            "outfit_semibold.ttf",
            "outfit_bold.ttf",
            "ibm_plex_mono_bold.ttf",
            "jchess_figurine.ttf",
        )) {
            val f = File(fontsDir, font)
            require(f.isFile && f.length() > 0L) { "Missing bundled font asset: ${f.absolutePath}" }
        }
    }
}

tasks.named("check") {
    dependsOn(verifyAppAssetsAndIcons)
}

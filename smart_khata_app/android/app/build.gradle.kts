plugins {
    id("com.android.application")
    id("kotlin-android")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

android {
    namespace = "com.smartkhata.app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = JavaVersion.VERSION_17.toString()
    }

    defaultConfig {
        applicationId = "com.smartkhata.app"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
        // flutter build apk -P testApp=true: a second app ("Smart Khata TEST") that installs beside the real one
        val testApp = project.hasProperty("testApp")
        if (testApp) applicationIdSuffix = ".test"
        manifestPlaceholders["appLabel"] = if (testApp) "Smart Khata TEST" else "Smart Khata"
    }

    buildTypes {
        release {
            // TODO: Add your own signing config for the release build.
            // Signing with the debug keys for now, so `flutter run --release` works.
            signingConfig = signingConfigs.getByName("debug")
        }
    }
}

flutter {
    source = "../.."
}

// Every APK of a release carries the same version code. Flutter adds 1000/2000/4000 to the ones split per phone type,
// and Android would then refuse to go from such an APK to a later universal one ("downgrade"). Set after Flutter's.
android.applicationVariants.all {
    outputs.all {
        @Suppress("DEPRECATION")
        (this as com.android.build.gradle.api.ApkVariantOutput).versionCodeOverride = flutter.versionCode
    }
}

// flutter build apk --target-platform android-arm,android-arm64 leaves the plugins' x86_64 libraries in, without
// Flutter's own: an x86_64 device would take them and crash. Leave them out of such a build.
val platforms = project.findProperty("target-platform")?.toString()
if (platforms != null && !platforms.contains("android-x64")) {
    android.packaging.jniLibs.excludes += "lib/x86_64/**"
}

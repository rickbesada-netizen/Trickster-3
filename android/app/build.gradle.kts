import groovy.json.JsonSlurper

plugins {
    id("com.android.application")
}

// The signing key is never stored in this repository. Without it, the release APK is left unsigned.
val keystorePath: String? = System.getenv("KEYSTORE_FILE")

// The same account service as Trickster 2. This key is the public one that apps are meant to carry.
val cloud = JsonSlurper().parse(file("../../shared/cloud_config.json")) as Map<*, *>

android {
    namespace = "com.trickster.browser"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.trickster.browser"
        minSdk = 28
        targetSdk = 35
        versionCode = (System.getenv("BUILD_NUMBER") ?: "1").toInt()
        versionName = "3.0.$versionCode"
        buildConfigField("String", "SUPABASE_URL", "\"${cloud["supabase_url"]}\"")
        buildConfigField("String", "SUPABASE_KEY", "\"${cloud["supabase_anon_key"]}\"")
        ndk { abiFilters += "arm64-v8a" }   // 64-bit phones only, which keeps the app smaller
    }
    signingConfigs {
        if (keystorePath != null) create("release") {
            storeFile = file(keystorePath)
            storePassword = System.getenv("KEYSTORE_PASSWORD")
            keyAlias = "release"
            keyPassword = System.getenv("KEYSTORE_PASSWORD")
        }
    }
    buildTypes {
        debug { applicationIdSuffix = ".debug" }
        release { signingConfig = signingConfigs.findByName("release") }
    }
    packaging { jniLibs { useLegacyPackaging = true } }   // compresses the engine: about half the download
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.biometric:biometric:1.1.0")
    implementation("androidx.webkit:webkit:1.13.0")
    implementation("org.mozilla.geckoview:geckoview-omni:162.0.20261214154921")   // Firefox engine. Raise this often: it carries security fixes
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
}

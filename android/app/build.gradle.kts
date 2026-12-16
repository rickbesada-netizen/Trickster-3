plugins {
    id("com.android.application")
}

android {
    namespace = "com.trickster.browser"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.trickster.browser"
        minSdk = 26
        targetSdk = 35
        versionCode = 2
        versionName = "0.2.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    // Pinned to a GeckoView release compatible with the current Android toolchain.
    implementation("org.mozilla.geckoview:geckoview:128.0.20240725162350")
}

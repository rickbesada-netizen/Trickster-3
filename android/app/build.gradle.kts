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
        versionCode = 1
        versionName = "0.1.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    // Mozilla GeckoView stable release. Keep this explicit and update deliberately.
    implementation("org.mozilla.geckoview:geckoview:162.0.20261204170453")
}

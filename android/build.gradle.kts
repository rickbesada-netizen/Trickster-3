buildscript {
    dependencies {
        // The Firefox engine is built with this Kotlin version, which is newer than the one bundled below.
        classpath("org.jetbrains.kotlin:kotlin-gradle-plugin:2.4.21")
    }
}

plugins {
    // Kotlin support is built in from version 9.
    id("com.android.application") version "9.1.0" apply false
}

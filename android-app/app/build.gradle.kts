plugins {
    id("com.android.application")
}

android {
    namespace = "com.apdasetu.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.apdasetu.app"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        // Hosted production HTTPS URL (backend + frontend unified on Vercel)
        buildConfigField("String", "APP_URL", "\"https://aapda-setu-one.vercel.app/\"")
    }

    buildFeatures {
        buildConfig = true
    }

    signingConfigs {
        create("release") {
            val keystoreFile = rootProject.file("apdasetu-release.jks")
            if (keystoreFile.exists()) {
                storeFile = keystoreFile
                storePassword = System.getenv("APDASETU_KEYSTORE_PASS") ?: "ApdaSetu2026!"
                keyAlias = System.getenv("APDASETU_KEY_ALIAS") ?: "apdasetu"
                keyPassword = System.getenv("APDASETU_KEY_PASS") ?: "ApdaSetu2026!"
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
            val keystoreFile = rootProject.file("apdasetu-release.jks")
            if (keystoreFile.exists()) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        debug {
            applicationIdSuffix = ".debug"
            isDebuggable = true
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.core:core:1.15.0")
    implementation("androidx.core:core-splashscreen:1.0.1")
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.1.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("androidx.browser:browser:1.8.0")
}

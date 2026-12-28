import java.util.Properties

plugins { id("com.android.application") }

val keyProps = Properties().apply {
    val f = rootProject.file("keystore/keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
val soldinoUrl: String = providers.gradleProperty("soldino.url").get()

android {
    namespace = "it.inoo.soldino"
    compileSdk = 35
    buildToolsVersion = "35.0.0"
    defaultConfig {
        applicationId = "it.inoo.soldino"
        minSdk = 26 // Android 8
        targetSdk = 35
        versionCode = 1 // da aumentare a ogni nuova versione
        versionName = "1.0"
        buildConfigField("String", "BASE_URL", "\"$soldinoUrl\"")
        manifestPlaceholders["baseUrl"] = soldinoUrl
    }
    buildFeatures { buildConfig = true }
    signingConfigs {
        if (!keyProps.isEmpty) create("release") {
            storeFile = rootProject.file("keystore/soldino.jks")
            storePassword = keyProps.getProperty("password")
            keyAlias = "soldino"
            keyPassword = keyProps.getProperty("password")
        }
    }
    buildTypes {
        release {
            // Niente R8: quello che si installa e' quello che si e' provato.
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("com.google.androidbrowserhelper:androidbrowserhelper:2.5.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}

plugins { id("com.android.application") version "8.7.3" }
android {
    namespace = "com.aura.qa.notification"
    compileSdk = 35
    defaultConfig {
        // Never install this synthetic package on a physical device or replace
        // an existing Zalo installation. The verification script refuses both.
        applicationId = "com.zing.zalo"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "aura-qa-fixture"
    }
}

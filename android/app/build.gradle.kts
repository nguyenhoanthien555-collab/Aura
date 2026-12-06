import java.util.Properties
import org.gradle.api.file.DirectoryProperty
import org.gradle.api.file.RegularFileProperty
import org.gradle.api.provider.Property

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}

val keystoreProperties = Properties().apply {
    val file = rootProject.file("keystore.properties")
    if (file.isFile) {
        file.inputStream().use { load(it) }
    }
}

fun signingProp(name: String): String? =
    keystoreProperties.getProperty(name)?.takeIf { it.isNotBlank() }
        ?: (project.findProperty(name) as String?)?.takeIf { it.isNotBlank() }
        ?: System.getenv(name)?.takeIf { it.isNotBlank() }

val registeredPackage = providers.gradleProperty("aura.registeredPackage")
    .map { it.toBooleanStrict() }
    .getOrElse(false)
val appPackage = if (registeredPackage) "com.hoanthien.yuna.companion" else "com.aura.companion"
val appVersionCode = providers.gradleProperty("aura.versionCode")
    .map { value ->
        value.toIntOrNull()?.takeIf { it in 1..2_100_000_000 }
            ?: error("aura.versionCode must be an integer between 1 and 2100000000")
    }
    .getOrElse(2)

android {
    namespace = "com.aura.companion"
    compileSdk = 36

    ndkVersion = "26.3.11579264"

    defaultConfig {
        applicationId = appPackage
        minSdk = 26
        targetSdk = 36
        versionCode = appVersionCode
        versionName = "0.1.1"

        testInstrumentationRunner = "com.aura.companion.GateAAndroidJUnitRunner"

        ndk {
            abiFilters += listOf("x86_64", "arm64-v8a")
        }

        externalNativeBuild {
            cmake {
                arguments += "-DCMAKE_BUILD_TYPE=Release"
                arguments += "-DBUILD_SHARED_LIBS=ON"
                arguments += "-DLLAMA_BUILD_APP=OFF"
                arguments += "-DLLAMA_BUILD_COMMON=ON"
                arguments += "-DLLAMA_OPENSSL=OFF"
                arguments += "-DGGML_NATIVE=OFF"
                arguments += "-DGGML_BACKEND_DL=ON"
                arguments += "-DGGML_CPU_ALL_VARIANTS=ON"
                arguments += "-DGGML_LLAMAFILE=OFF"
                arguments += "-DGGML_CPU_KLEIDIAI=OFF"
                arguments += "-DGGML_OPENMP=OFF"
            }
        }
    }

    externalNativeBuild {
        cmake {
            path("src/main/cpp/CMakeLists.txt")
            version = "3.31.6"
        }
    }

    signingConfigs {
        val storePath = signingProp("AURA_KEYSTORE_PATH")
        val storePassword = signingProp("AURA_KEYSTORE_PASSWORD")
        val keyAlias = signingProp("AURA_KEY_ALIAS")
        val keyPassword = signingProp("AURA_KEY_PASSWORD")
        val storeFileObj = storePath?.let { rootProject.file(it) }
        if (storeFileObj != null && storeFileObj.isFile &&
            storePassword != null && keyAlias != null && keyPassword != null
        ) {
            create("release") {
                this.storeFile = storeFileObj
                this.storePassword = storePassword
                this.keyAlias = keyAlias
                this.keyPassword = keyPassword
                enableV1Signing = true
                enableV2Signing = true
                enableV3Signing = true
            }
        }
    }

    flavorDimensions += "distribution"
    productFlavors {
        create("standard") {
            dimension = "distribution"
            buildConfigField("boolean", "ENABLE_ACCESSIBILITY_AUTOMATION", "false")
            buildConfigField("String", "DISTRIBUTION_TIER", "\"standard\"")
        }
        create("automation") {
            dimension = "distribution"
            versionNameSuffix = "-automation"
            buildConfigField("boolean", "ENABLE_ACCESSIBILITY_AUTOMATION", "true")
            buildConfigField("String", "DISTRIBUTION_TIER", "\"automation\"")
        }
    }

    buildTypes {
        debug {
            // Cleartext is permitted in debug only, so a phone can reach
            // `http://192.168.x.x:8000` on a home network during
            // development. Release requires HTTPS - see
            // src/main/res/xml/network_security_config.xml.
            isMinifyEnabled = false
        }

        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
            signingConfigs.findByName("release")?.let { signingConfig = it }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
        jniLibs {
            // GGML discovers its CPU backends under applicationInfo.nativeLibraryDir.
            useLegacyPackaging = true
        }
    }

    testOptions {
        unitTests {
            isReturnDefaultValues = true
        }
    }
}

@CacheableTask
abstract class GenerateLauncherShortcuts : DefaultTask() {
    @get:InputFile
    @get:PathSensitive(PathSensitivity.RELATIVE)
    abstract val template: RegularFileProperty

    @get:Input
    abstract val targetPackage: Property<String>

    @get:OutputDirectory
    abstract val resources: DirectoryProperty

    @TaskAction
    fun generate() {
        // Android's shortcut parser requires a literal package in the compiled XML.
        val file = resources.file("xml/shortcuts.xml").get().asFile
        file.parentFile.mkdirs()
        file.writeText(template.get().asFile.readText().replace("__APPLICATION_ID__", targetPackage.get()))
    }
}

androidComponents.onVariants { variant ->
    val name = variant.name.replaceFirstChar { it.uppercaseChar() }
    val launcherShortcuts = tasks.register<GenerateLauncherShortcuts>("generate${name}LauncherShortcuts") {
        template.set(layout.projectDirectory.file("src/main/shortcuts.xml"))
        targetPackage.set(variant.applicationId)
        resources.set(layout.buildDirectory.dir("generated/launcher-shortcuts/${variant.name}"))
    }
    variant.sources.res?.addGeneratedSourceDirectory(launcherShortcuts, GenerateLauncherShortcuts::resources)
}

/*
 * The manifest is an input to the unit tests, not just to the APK.
 *
 * OpenAppLaunchabilityTest asserts a property of AndroidManifest.xml -
 * that it declares the MAIN/LAUNCHER <queries> block `open_app` needs to
 * resolve a launch intent on Android 11+. It reads the file at runtime,
 * which Gradle cannot see, so without this the test task stays
 * up-to-date when the manifest changes and the assertion is skipped
 * rather than run. That was observed: deleting the <queries> block and
 * re-running reported BUILD SUCCESSFUL from cache.
 *
 * A regression test that silently does not run when the file it guards
 * is edited is worse than no test, because the green build is read as
 * evidence.
 */
tasks.withType<Test>().configureEach {
    inputs.file(layout.projectDirectory.file("src/main/AndroidManifest.xml"))
        .withPropertyName("androidManifest")
        .withPathSensitivity(PathSensitivity.RELATIVE)
}

dependencies {
    // Offline Vietnamese recognition. Versions match the upstream Android demo.
    implementation("com.alphacephei:vosk-android:0.3.75@aar")
    implementation("net.java.dev.jna:jna:5.18.1@aar")
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.activity.compose)

    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.graphics)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.navigation.compose)

    implementation(libs.androidx.security.crypto)
    implementation(libs.androidx.work.runtime.ktx)

    // No logging-interceptor, in any configuration. It would print the
    // Authorization header, and "debug only" is how a bearer token ends up
    // pasted into a bug report.
    implementation(libs.okhttp)
    implementation(libs.retrofit)
    implementation(libs.retrofit.serialization)
    implementation(libs.kotlinx.serialization.json)

    debugImplementation(libs.androidx.compose.ui.tooling)
    debugImplementation(libs.androidx.compose.ui.test.manifest)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)

    androidTestImplementation(libs.androidx.junit)
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(platform(libs.androidx.compose.bom))
    androidTestImplementation(libs.androidx.compose.ui.test.junit4)
    androidTestImplementation(libs.okhttp.mockwebserver)
}

allprojects {
    repositories {
        google()
        mavenCentral()
    }
}

val newBuildDir: Directory =
    rootProject.layout.buildDirectory
        .dir("../../build")
        .get()
rootProject.layout.buildDirectory.value(newBuildDir)

subprojects {
    val newSubprojectBuildDir: Directory = newBuildDir.dir(project.name)
    project.layout.buildDirectory.value(newSubprojectBuildDir)
}
// whisper_ggml asks for NDK 29.0.13113456 exactly; build it with the NDK 29.0 release installed with Android Studio
// (29.0.14206865) instead of downloading another 1 GB. Delete this when the plugin's version is installed.
subprojects {
    val pinNdk: Project.() -> Unit = {
        if (name == "whisper_ggml") {
            extensions.findByType(com.android.build.gradle.LibraryExtension::class.java)?.ndkVersion = "29.0.14206865"
        }
    }
    if (state.executed) pinNdk() else afterEvaluate { pinNdk() }
}
subprojects {
    project.evaluationDependsOn(":app")
}

tasks.register<Delete>("clean") {
    delete(rootProject.layout.buildDirectory)
}
